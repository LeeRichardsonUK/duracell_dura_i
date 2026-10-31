"""Services for the Duracell Dura-i integration.

Both services merge their values with anything already buffered, send the lot
as ONE call to the inverter and only return once the inverter has applied it
(or raise an error if it did not).

* duracell_dura_i.set_schedule_slot - friendly: one charge/discharge slot,
  any combination of fields, with times as HH:MM and the register encoding
  (and the "-1 register must be zero" rule) handled for you. Fields that
  already match the inverter are skipped.
* duracell_dura_i.write_registers   - raw: {register: value} for anything else.
  Always sent, even if the cached value looks identical.
"""
from __future__ import annotations

import re
from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .const import CHARGE_BY_GRID_REGISTER, DOMAIN, POWER_MAX, SCHEDULE_SLOTS
from .shadow import DuracellShadowCoordinator
from .util import encode_register_time

SERVICE_WRITE_REGISTERS = "write_registers"
SERVICE_SET_SCHEDULE_SLOT = "set_schedule_slot"

ATTR_CONFIG_ENTRY_ID = "config_entry_id"
ATTR_REGISTERS = "registers"
ATTR_SLOT = "slot"
ATTR_FREQUENCY = "frequency"
ATTR_CHARGE_START = "charge_start"
ATTR_CHARGE_END = "charge_end"
ATTR_DISCHARGE_START = "discharge_start"
ATTR_DISCHARGE_END = "discharge_end"
ATTR_CHARGE_POWER = "charge_power"
ATTR_CHARGE_END_SOC = "charge_end_soc"
ATTR_DISCHARGE_POWER = "discharge_power"
ATTR_DISCHARGE_END_SOC = "discharge_end_soc"
ATTR_CHARGE_BY_GRID = "charge_by_grid"

FREQUENCY_TO_REGISTER = {"once": "0", "everyday": "1"}

_REGISTER_RE = re.compile(r"^[0-9A-F]{4}$")


def _registers(value: Any) -> dict[str, str]:
    """Validate {register: value} and normalise to upper-case hex keys / str ints."""
    if not isinstance(value, dict) or not value:
        raise vol.Invalid("registers must be a non-empty mapping of register -> value")
    result: dict[str, str] = {}
    for key, raw in value.items():
        register = str(key).strip().upper()
        if not _REGISTER_RE.match(register):
            raise vol.Invalid(f"'{key}' is not a 4-digit hex register address")
        try:
            result[register] = str(int(raw))
        except (TypeError, ValueError) as err:
            raise vol.Invalid(f"value for register {register} must be an integer") from err
    return result


_POWER = vol.All(vol.Coerce(int), vol.Range(min=0, max=POWER_MAX))
_PERCENT = vol.All(vol.Coerce(int), vol.Range(min=0, max=100))

WRITE_REGISTERS_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Required(ATTR_REGISTERS): _registers,
    }
)

SET_SCHEDULE_SLOT_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Required(ATTR_SLOT): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=len(SCHEDULE_SLOTS))
        ),
        vol.Optional(ATTR_FREQUENCY): vol.In(list(FREQUENCY_TO_REGISTER)),
        vol.Optional(ATTR_CHARGE_START): cv.time,
        vol.Optional(ATTR_CHARGE_END): cv.time,
        vol.Optional(ATTR_DISCHARGE_START): cv.time,
        vol.Optional(ATTR_DISCHARGE_END): cv.time,
        vol.Optional(ATTR_CHARGE_POWER): _POWER,
        vol.Optional(ATTR_CHARGE_END_SOC): _PERCENT,
        vol.Optional(ATTR_DISCHARGE_POWER): _POWER,
        vol.Optional(ATTR_DISCHARGE_END_SOC): _PERCENT,
        vol.Optional(ATTR_CHARGE_BY_GRID): cv.boolean,
    }
)


def _get_coordinator(hass: HomeAssistant, call: ServiceCall) -> DuracellShadowCoordinator:
    loaded: dict[str, Any] = hass.data.get(DOMAIN, {})
    entry_id = call.data.get(ATTR_CONFIG_ENTRY_ID)
    if entry_id:
        if entry_id not in loaded:
            raise ServiceValidationError(f"Config entry {entry_id} is not loaded")
        return loaded[entry_id]["shadow"]
    if not loaded:
        raise ServiceValidationError("The Duracell Dura-i integration is not set up")
    if len(loaded) > 1:
        raise ServiceValidationError(
            "More than one Duracell Dura-i entry is set up; specify config_entry_id"
        )
    return next(iter(loaded.values()))["shadow"]


def build_slot_registers(data: dict[str, Any]) -> dict[str, str]:
    """Translate a validated set_schedule_slot call into {register: value}."""
    slot = SCHEDULE_SLOTS[data[ATTR_SLOT] - 1]
    values: dict[str, str] = {}

    if ATTR_FREQUENCY in data:
        values[slot.freq_register] = FREQUENCY_TO_REGISTER[data[ATTR_FREQUENCY]]

    for attr, register in (
        (ATTR_CHARGE_START, slot.charge_start_register),
        (ATTR_CHARGE_END, slot.charge_end_register),
        (ATTR_DISCHARGE_START, slot.discharge_start_register),
        (ATTR_DISCHARGE_END, slot.discharge_end_register),
    ):
        if attr in data:
            values[register] = encode_register_time(data[attr])

    for attr, register in (
        (ATTR_CHARGE_POWER, slot.charge_power_register),
        (ATTR_CHARGE_END_SOC, slot.charge_end_soc_register),
        (ATTR_DISCHARGE_POWER, slot.discharge_power_register),
        (ATTR_DISCHARGE_END_SOC, slot.discharge_end_soc_register),
    ):
        if attr in data:
            values[register] = str(int(data[attr]))

    if ATTR_CHARGE_BY_GRID in data:
        values[CHARGE_BY_GRID_REGISTER] = "1" if data[ATTR_CHARGE_BY_GRID] else "0"

    return values


@callback
def async_register_services(hass: HomeAssistant) -> None:
    """Register the integration's services."""

    async def handle_write_registers(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call)
        registers: dict[str, str] = call.data[ATTR_REGISTERS]

        known = coordinator.data or {}
        if not known:
            raise ServiceValidationError(
                "The inverter settings have not been loaded yet; try again shortly"
            )
        unknown = sorted(register for register in registers if register not in known)
        if unknown:
            raise ServiceValidationError(
                f"Unknown register(s) for this inverter: {', '.join(unknown)}"
            )
        # force=True: an explicit service call is always sent, even if the
        # cached value happens to match.
        await coordinator.async_write_now(registers, force=True)

    async def handle_set_schedule_slot(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call)
        values = build_slot_registers(call.data)
        if not values:
            raise ServiceValidationError("Provide at least one field to change")
        # Desired-state semantics: fields that already match the inverter are
        # skipped, so calling this every cycle with unchanged values does not
        # trigger a needless write.
        await coordinator.async_write_now(values)

    hass.services.async_register(
        DOMAIN, SERVICE_WRITE_REGISTERS, handle_write_registers, schema=WRITE_REGISTERS_SCHEMA
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_SCHEDULE_SLOT,
        handle_set_schedule_slot,
        schema=SET_SCHEDULE_SLOT_SCHEMA,
    )
