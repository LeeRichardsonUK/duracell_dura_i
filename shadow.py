"""Coordinator and write helper for the Duracell 'device shadow' (settings) API.

Reverse-engineered flow (from captured requests):
1. GetDeviceShadow          -> list[{register: value}], flattened here into one dict.
2. User changes a field, presses Upload -> only the *changed* registers are sent.
3. SetDeviceShadow          -> {"status": true} just acknowledges receipt.
4. GetDeviceShadowStatus    -> polled with the SAME body as step 3, repeatedly,
                               until {"status": true}, meaning the inverter has
                               applied the change.
5. GetDeviceShadow again    -> refetch full state to repopulate entities.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import timedelta
from typing import Any


from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_AUTHORIZATION,
    CONF_GOODS_ID,
    CONF_SIGN,
    DOMAIN,
    GET_DEVICE_SHADOW_STATUS_URL,
    GET_DEVICE_SHADOW_URL,
    PAGE_FLAGE,
    POWER_REGISTER_ZERO_PAIR,
    SET_DEVICE_SHADOW_URL,
    SHADOW_SCAN_INTERVAL,
    SHADOW_STATUS_POLL_INTERVAL,
    SHADOW_STATUS_TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)


class DuracellShadowCoordinator(DataUpdateCoordinator[dict[str, str]]):
    """Holds the flattened device-shadow register map and handles writes."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        self.session = async_get_clientsession(hass)
        self._write_lock = asyncio.Lock()
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_shadow",
            update_interval=timedelta(seconds=SHADOW_SCAN_INTERVAL),
        )

    def _base_payload(self) -> dict[str, Any]:
        return {
            "sign": self.entry.data[CONF_SIGN],
            "GoodsID": self.entry.data[CONF_GOODS_ID],
            "pageFlage": PAGE_FLAGE,
        }

    def _headers(self) -> dict[str, str]:
        return {
            "authorization": self.entry.data[CONF_AUTHORIZATION],
            "content-type": "application/json",
            "cookie": "timezone=Europe%2FLondon",
        }

    @staticmethod
    def _flatten(raw: list[dict[str, str]]) -> dict[str, str]:
        flat: dict[str, str] = {}
        for item in raw:
            flat.update(item)
        return flat

    async def _async_update_data(self) -> dict[str, str]:
        return await self._async_get_shadow()

    async def _async_get_shadow(self) -> dict[str, str]:
        payload = self._base_payload()
        try:
            async with asyncio.timeout(20):
                resp = await self.session.post(
                    GET_DEVICE_SHADOW_URL, headers=self._headers(), json=payload
                )
                resp.raise_for_status()
                data = await resp.json(content_type=None)
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed(f"Error fetching device shadow: {err}") from err

        if not isinstance(data, list):
            raise UpdateFailed("Unexpected GetDeviceShadow response format")

        return self._flatten(data)

    async def async_write_registers(self, values: dict[str, str]) -> None:
        """Write one or more registers, wait for the inverter to apply them, then refresh.

        Automatically adds the paired "-1 register = 0" companion values that
        the power registers require (see POWER_REGISTER_ZERO_PAIR).
        """
        payload_values = dict(values)
        for register, zero_register in POWER_REGISTER_ZERO_PAIR.items():
            if register in payload_values:
                payload_values.setdefault(zero_register, "0")

        async with self._write_lock:
            payload = self._base_payload()
            payload["ModbusArr"] = json.dumps(payload_values)

            try:
                async with asyncio.timeout(20):
                    resp = await self.session.post(
                        SET_DEVICE_SHADOW_URL, headers=self._headers(), json=payload
                    )
                    resp.raise_for_status()
                    result = await resp.json(content_type=None)
            except Exception as err:  # noqa: BLE001
                raise UpdateFailed(f"Error sending SetDeviceShadow: {err}") from err

            if not result.get("status"):
                raise UpdateFailed(f"Inverter rejected the write: {result}")

            await self._async_wait_for_status(payload)

            fresh = await self._async_get_shadow()
            self.async_set_updated_data(fresh)

    async def _async_wait_for_status(self, status_payload: dict[str, Any]) -> None:
        """Poll GetDeviceShadowStatus with the same body until status is true."""
        elapsed = 0
        while elapsed < SHADOW_STATUS_TIMEOUT:
            try:
                async with asyncio.timeout(20):
                    resp = await self.session.post(
                        GET_DEVICE_SHADOW_STATUS_URL,
                        headers=self._headers(),
                        json=status_payload,
                    )
                    resp.raise_for_status()
                    result = await resp.json(content_type=None)
            except Exception as err:  # noqa: BLE001
                raise UpdateFailed(
                    f"Error polling GetDeviceShadowStatus: {err}"
                ) from err

            if result.get("status"):
                return

            await asyncio.sleep(SHADOW_STATUS_POLL_INTERVAL)
            elapsed += SHADOW_STATUS_POLL_INTERVAL

        raise UpdateFailed("Timed out waiting for the inverter to apply the change")
