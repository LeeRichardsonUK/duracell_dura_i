"""The Duracell Dura-i integration."""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

import asyncio

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    API_URL,
    CONF_AUTHORIZATION,
    CONF_GOODS_ID,
    CONF_MEMBER_ID,
    CONF_SCAN_INTERVAL,
    CONF_SIGN,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
from .shadow import DuracellShadowCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.NUMBER,
    Platform.TIME,
    Platform.SELECT,
    Platform.SWITCH,
]


class DuracellEnergyCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetches telemetry from InverterDetailInfoNewone once per scan interval."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        scan_interval = entry.options.get(
            CONF_SCAN_INTERVAL,
            entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
        )
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=scan_interval),
        )
        self.session = async_get_clientsession(hass)

    async def _async_update_data(self) -> dict[str, Any]:
        headers = {
            "authorization": self.entry.data[CONF_AUTHORIZATION],
            "content-type": "application/json",
            "cookie": "timezone=Europe%2FLondon",
        }
        payload = {
            "sign": self.entry.data[CONF_SIGN],
            "GoodsID": self.entry.data[CONF_GOODS_ID],
            "MemberAutoID": self.entry.data[CONF_MEMBER_ID],
        }

        try:
            async with asyncio.timeout(20):
                resp = await self.session.post(API_URL, headers=headers, json=payload)
                resp.raise_for_status()
                data = await resp.json(content_type=None)
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed(f"Error communicating with Duracell API: {err}") from err

        if not isinstance(data, dict):
            raise UpdateFailed("Unexpected response format from Duracell API")

        return data


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Duracell Dura-i from a config entry."""
    data_coordinator = DuracellEnergyCoordinator(hass, entry)
    shadow_coordinator = DuracellShadowCoordinator(hass, entry)

    await data_coordinator.async_config_entry_first_refresh()
    if not data_coordinator.last_update_success:
        raise ConfigEntryNotReady("Telemetry endpoint did not respond")

    # The device-shadow (settings/schedule) endpoints were reverse-engineered
    # from captured request bodies without a confirmed base URL, so treat
    # failures here as non-fatal: the read-only sensors should keep working,
    # and the write-back entities will just report unavailable until the
    # correct URL is confirmed and this is retried.
    await shadow_coordinator.async_refresh()
    if not shadow_coordinator.last_update_success:
        _LOGGER.warning(
            "Duracell device-shadow endpoint is not reachable yet, so "
            "write-back entities (number/time/select/switch) will show as "
            "unavailable. Read-only sensors are unaffected. Last error: %s",
            shadow_coordinator.last_exception,
        )

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "data": data_coordinator,
        "shadow": shadow_coordinator,
    }

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry when options (e.g. scan interval) change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id)
    return unload_ok
