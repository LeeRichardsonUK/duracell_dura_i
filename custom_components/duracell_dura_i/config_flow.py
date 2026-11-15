"""Config flow for Duracell Dura-i."""
from __future__ import annotations

from collections.abc import Mapping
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

CREDENTIAL_KEYS = (CONF_AUTHORIZATION, CONF_SIGN, CONF_GOODS_ID, CONF_MEMBER_ID)

DATA_SCHEMA = vol.Schema({vol.Required(key): str for key in CREDENTIAL_KEYS})


def _clean(user_input: Mapping[str, Any]) -> dict[str, str]:
    """Credentials from a form, trimmed (values pasted from dev tools often carry whitespace)."""
    return {key: str(user_input[key]).strip() for key in CREDENTIAL_KEYS}


async def _test_credentials(hass: HomeAssistant, data: Mapping[str, Any]) -> None:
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
            credentials = _clean(user_input)
            if not all(credentials.values()):
                errors["base"] = "missing_value"
            else:
                await self.async_set_unique_id(credentials[CONF_GOODS_ID])
                self._abort_if_unique_id_configured()
                try:
                    await _test_credentials(self.hass, credentials)
                except DuracellApiError:
                    errors["base"] = "cannot_connect"
                else:
                    return self.async_create_entry(title="Duracell Dura-i", data=credentials)

        return self.async_show_form(
            step_id="user", data_schema=DATA_SCHEMA, errors=errors
        )

    @staticmethod
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> DuracellEnergyOptionsFlow:
        return DuracellEnergyOptionsFlow()


def _select(options: list[str], key: str) -> SelectSelector:
    return SelectSelector(
        SelectSelectorConfig(
            options=options, translation_key=key, mode=SelectSelectorMode.DROPDOWN
        )
    )


class DuracellEnergyOptionsFlow(config_entries.OptionsFlow):
    """Configure: the connection values plus the logging options, in one dialog.

    self.config_entry is provided by Home Assistant.
    """

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        entry = self.config_entry
        errors: dict[str, str] = {}

        if user_input is not None:
            credentials = _clean(user_input)
            options = {
                CONF_ACTIVITY_LOG_MODE: user_input[CONF_ACTIVITY_LOG_MODE],
                CONF_API_LOG_MODE: user_input[CONF_API_LOG_MODE],
            }
            changed = any(credentials[key] != entry.data.get(key) for key in CREDENTIAL_KEYS)

            if not all(credentials.values()):
                errors["base"] = "missing_value"
            elif changed:
                new_goods_id = credentials[CONF_GOODS_ID]
                taken = any(
                    other.unique_id == new_goods_id
                    for other in self.hass.config_entries.async_entries(DOMAIN)
                    if other.entry_id != entry.entry_id
                )
                if taken:
                    errors["base"] = "already_configured"
                else:
                    try:
                        await _test_credentials(self.hass, credentials)
                    except DuracellApiError:
                        errors["base"] = "cannot_connect"

            if not errors:
                if changed:
                    # One combined update, so the integration reloads exactly once
                    # (it reloads whenever the credentials change) and Home Assistant's
                    # own follow-up save of the options finds nothing left to change.
                    self.hass.config_entries.async_update_entry(
                        entry,
                        data=credentials,
                        options=options,
                        unique_id=credentials[CONF_GOODS_ID],
                    )
                return self.async_create_entry(title="", data=options)

        # First display, or re-display after an error (keep what the user typed).
        values: Mapping[str, Any] = user_input if user_input is not None else {**entry.data, **entry.options}
        schema = vol.Schema(
            {
                vol.Required(CONF_AUTHORIZATION, default=values.get(CONF_AUTHORIZATION, "")): str,
                vol.Required(CONF_SIGN, default=values.get(CONF_SIGN, "")): str,
                vol.Required(CONF_GOODS_ID, default=values.get(CONF_GOODS_ID, "")): str,
                vol.Required(CONF_MEMBER_ID, default=values.get(CONF_MEMBER_ID, "")): str,
                vol.Required(
                    CONF_ACTIVITY_LOG_MODE,
                    default=values.get(CONF_ACTIVITY_LOG_MODE, ACTIVITY_ALL),
                ): _select(ACTIVITY_MODES, CONF_ACTIVITY_LOG_MODE),
                vol.Required(
                    CONF_API_LOG_MODE, default=values.get(CONF_API_LOG_MODE, LOG_OFF)
                ): _select(LOG_MODES, CONF_API_LOG_MODE),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
