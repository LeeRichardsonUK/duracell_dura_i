"""Config flow for Duracell Dura-i."""
from __future__ import annotations

from typing import Any

import asyncio
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession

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

DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_AUTHORIZATION): str,
        vol.Required(CONF_SIGN): str,
        vol.Required(CONF_GOODS_ID): str,
        vol.Required(CONF_MEMBER_ID): str,
        vol.Optional(CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL): int,
    }
)


async def _test_credentials(hass: HomeAssistant, data: dict[str, Any]) -> None:
    """Attempt one call against the API to validate the supplied credentials."""
    session = async_get_clientsession(hass)
    headers = {
        "authorization": data[CONF_AUTHORIZATION],
        "content-type": "application/json",
        "cookie": "timezone=Europe%2FLondon",
    }
    payload = {
        "sign": data[CONF_SIGN],
        "GoodsID": data[CONF_GOODS_ID],
        "MemberAutoID": data[CONF_MEMBER_ID],
    }
    async with asyncio.timeout(20):
        resp = await session.post(API_URL, headers=headers, json=payload)
        resp.raise_for_status()


class DuracellEnergyConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Duracell Dura-i."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_GOODS_ID])
            self._abort_if_unique_id_configured()
            try:
                await _test_credentials(self.hass, user_input)
            except Exception:  # noqa: BLE001
                errors["base"] = "cannot_connect"
            else:
                return self.async_create_entry(
                    title="Duracell Dura-i", data=user_input
                )

        return self.async_show_form(
            step_id="user", data_schema=DATA_SCHEMA, errors=errors
        )

    @staticmethod
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> DuracellEnergyOptionsFlow:
        return DuracellEnergyOptionsFlow(config_entry)


class DuracellEnergyOptionsFlow(config_entries.OptionsFlow):
    """Allow changing the scan interval after setup."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self.config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current = self.config_entry.options.get(
            CONF_SCAN_INTERVAL,
            self.config_entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
        )
        schema = vol.Schema(
            {vol.Optional(CONF_SCAN_INTERVAL, default=current): int}
        )
        return self.async_show_form(step_id="init", data_schema=schema)
