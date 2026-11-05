"""Config flow for Duracell Dura-i."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .api import DuracellApiClient, DuracellApiError
from .const import (
    ACTIVITY_ALL,
    ACTIVITY_MODES,
    CONF_ACTIVITY_LOG_MODE,
    CONF_API_LOG_MODE,
    CONF_AUTHORIZATION,
    CONF_GOODS_ID,
    CONF_MEMBER_ID,
    CONF_SIGN,
    DOMAIN,
    LOG_MODES,
    LOG_OFF,
)

DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_AUTHORIZATION): str,
        vol.Required(CONF_SIGN): str,
        vol.Required(CONF_GOODS_ID): str,
        vol.Required(CONF_MEMBER_ID): str,
    }
)


async def _test_credentials(hass: HomeAssistant, data: dict[str, Any]) -> None:
    """Make one telemetry call to validate the supplied credentials."""
    client = DuracellApiClient(
        hass,
        authorization=data[CONF_AUTHORIZATION],
        sign=data[CONF_SIGN],
        goods_id=data[CONF_GOODS_ID],
        member_id=data[CONF_MEMBER_ID],
    )
    await client.async_get_telemetry()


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
            except DuracellApiError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_create_entry(title="Duracell Dura-i", data=user_input)

        return self.async_show_form(
            step_id="user", data_schema=DATA_SCHEMA, errors=errors
        )

    @staticmethod
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> DuracellEnergyOptionsFlow:
        return DuracellEnergyOptionsFlow()


class DuracellEnergyOptionsFlow(config_entries.OptionsFlow):
    """Options: Activity-pane entries and web API call logging (self.config_entry is provided by HA)."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        options = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_ACTIVITY_LOG_MODE,
                    default=options.get(CONF_ACTIVITY_LOG_MODE, ACTIVITY_ALL),
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=ACTIVITY_MODES,
                        translation_key=CONF_ACTIVITY_LOG_MODE,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(
                    CONF_API_LOG_MODE,
                    default=options.get(CONF_API_LOG_MODE, LOG_OFF),
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=LOG_MODES,
                        translation_key=CONF_API_LOG_MODE,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
