"""Services for the Duracell Dura-i integration.

Both services merge their values with anything already buffered, send the lot
as ONE call to the inverter and only return once the inverter has applied it
(or raise an error if it did not).

* duracell_dura_i.set_schedule_slot - friendly: one charge/discharge slot,
  any combination of fields, with times as HH:MM and the register encoding
  (and the "-1 register must be zero" rule) handled for you. Fields that
  already match the inverter are skipped. A "hold charge" (charge end SOC
  below the battery's current SOC) is ignored - see is_hold_charge().
* duracell_dura_i.write_registers   - raw: {register: value} for anything else.
  Always sent, even if the cached value looks identical.

Every call is also recorded in Home Assistant's Activity pane (logbook) with
its outcome - applied, already set, ignored hold charge, rejected or failed.
How much is recorded is set by the "Activity" option (all / changes only / off).
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .activity import anchor_entity_id, async_log_activity
from .const import (
    ACTIVITY_ALL,
    ACTIVITY_CHANGES,
    ACTIVITY_OFF,
    CHARGE_BY_GRID_REGISTER,
    CONF_ACTIVITY_LOG_MODE,
    DOMAIN,
    POWER_MAX,
    SCHEDULE_SLOTS,
)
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
ATTR_IGNORE_HOLD_CHARGE = "ignore_hold_charge"

# Everything that makes up "a charge" in a slot. Dropped together, because a
# half-applied charge (new window but old end SOC, say) would grid-charge to a
# stale target.
CHARGE_FIELDS = (ATTR_CHARGE_START, ATTR_CHARGE_END, ATTR_CHARGE_POWER, ATTR_CHARGE_END_SOC)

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


def _to_int(value: Any) -> int:
    """Accept 40, 40.0 and "40"/"40.0" (templated values often arrive as floats)."""
    try:
        return int(round(float(value)))
    except (TypeError, ValueError) as err:
        raise vol.Invalid("must be a number") from err


_POWER = vol.All(_to_int, vol.Range(min=0, max=POWER_MAX))
_PERCENT = vol.All(_to_int, vol.Range(min=0, max=100))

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
            _to_int, vol.Range(min=1, max=len(SCHEDULE_SLOTS))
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
        vol.Optional(ATTR_IGNORE_HOLD_CHARGE, default=True): cv.boolean,
    }
)


def _get_entry_data(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    """Return the {"data": telemetry coordinator, "shadow": shadow coordinator} pair."""
    loaded: dict[str, Any] = hass.data.get(DOMAIN, {})
    entry_id = call.data.get(ATTR_CONFIG_ENTRY_ID)
    if entry_id:
        if entry_id not in loaded:
            raise ServiceValidationError(f"Config entry {entry_id} is not loaded")
        return loaded[entry_id]
    if not loaded:
        raise ServiceValidationError("The Duracell Dura-i integration is not set up")
    if len(loaded) > 1:
        raise ServiceValidationError(
            "More than one Duracell Dura-i entry is set up; specify config_entry_id"
        )
    return next(iter(loaded.values()))


def _get_coordinator(hass: HomeAssistant, call: ServiceCall) -> DuracellShadowCoordinator:
    return _get_entry_data(hass, call)["shadow"]


def _current_soc(telemetry: Any) -> float | None:
    """Battery state of charge (%) from the latest telemetry poll, if known."""
    try:
        return float((getattr(telemetry, "data", None) or {}).get("SOC"))
    except (TypeError, ValueError):
        return None


def is_hold_charge(data: dict[str, Any], current_soc: float | None) -> bool:
    """True if this call asks for a charge whose end SOC is below the battery's SOC.

    Predbat calls that a "hold charge": it expects the inverter to discharge
    down to the target and then import from the grid to stay there. Duracell
    inverters instead stop using the battery and hold the CURRENT level, so
    such a request is ignored; once the battery has fallen to the target the
    same request is no longer "below" and gets applied (the inverter then holds
    at that level, which is what Predbat wanted).

    An explicit charge_power of 0 is a request to stop charging, never a hold,
    so it is always passed through. Unknown SOC also passes through.
    """
    if current_soc is None:
        return False
    target = data.get(ATTR_CHARGE_END_SOC)
    if target is None or data.get(ATTR_CHARGE_POWER) == 0:
        return False
    return target < current_soc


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


def _hhmm(value: Any) -> str:
    return value.strftime("%H:%M")


def _window(kind: str, start: Any, end: Any) -> list[str]:
    if start is not None and end is not None:
        return [f"{kind} {_hhmm(start)}-{_hhmm(end)}"]
    if start is not None:
        return [f"{kind} start {_hhmm(start)}"]
    if end is not None:
        return [f"{kind} end {_hhmm(end)}"]
    return []


def describe_slot_request(data: Mapping[str, Any]) -> str:
    """Human-readable summary of a set_schedule_slot call, for the Activity pane."""
    parts: list[str] = []
    if ATTR_FREQUENCY in data:
        parts.append(f"frequency {data[ATTR_FREQUENCY]}")
    parts += _window("charge", data.get(ATTR_CHARGE_START), data.get(ATTR_CHARGE_END))
    if ATTR_CHARGE_POWER in data:
        parts.append(f"charge power {data[ATTR_CHARGE_POWER]} W")
    if ATTR_CHARGE_END_SOC in data:
        parts.append(f"charge end SOC {data[ATTR_CHARGE_END_SOC]}%")
    parts += _window("discharge", data.get(ATTR_DISCHARGE_START), data.get(ATTR_DISCHARGE_END))
    if ATTR_DISCHARGE_POWER in data:
        parts.append(f"discharge power {data[ATTR_DISCHARGE_POWER]} W")
    if ATTR_DISCHARGE_END_SOC in data:
        parts.append(f"discharge end SOC {data[ATTR_DISCHARGE_END_SOC]}%")
    if ATTR_CHARGE_BY_GRID in data:
        parts.append(f"charge by grid {'on' if data[ATTR_CHARGE_BY_GRID] else 'off'}")
    return f"slot {data[ATTR_SLOT]}: " + (", ".join(parts) or "no fields")


def _log_activity(
    hass: HomeAssistant,
    entry_data: dict[str, Any],
    call: ServiceCall,
    message: str,
    *,
    changed: bool,
) -> None:
    """Record a service call in the Activity pane, honouring the Activity option.

    ``changed`` is True when something was written, or the call failed or was
    rejected; False for calls that needed no change or were an ignored hold.
    """
    entry = entry_data.get("entry")
    mode = entry.options.get(CONF_ACTIVITY_LOG_MODE, ACTIVITY_ALL) if entry else ACTIVITY_ALL
    if mode == ACTIVITY_OFF or (mode == ACTIVITY_CHANGES and not changed):
        return
    entity_id = anchor_entity_id(hass)
    # Visible in the API call log too (when that is on), to confirm entries are
    # being created even if the Activity pane is filtered or not showing them.
    entry_data["shadow"].client.log(
        "Activity pane entry (attached to %s): %s", entity_id or "no entity", message
    )
    async_log_activity(hass, message, entity_id=entity_id, context=call.context)


@callback
def async_register_services(hass: HomeAssistant) -> None:
    """Register the integration's services."""

    async def handle_write_registers(call: ServiceCall) -> None:
        entry_data = _get_entry_data(hass, call)
        coordinator: DuracellShadowCoordinator = entry_data["shadow"]
        registers: dict[str, str] = call.data[ATTR_REGISTERS]
        description = "write_registers registers " + ", ".join(
            f"{register}={value}" for register, value in sorted(registers.items())
        )

        try:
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
            sent = await coordinator.async_write_now(registers, force=True)
        except ServiceValidationError as err:
            _log_activity(hass, entry_data, call, f"{description} - rejected: {err}", changed=True)
            raise
        except HomeAssistantError as err:
            _log_activity(hass, entry_data, call, f"{description} - FAILED: {err}", changed=True)
            raise

        changed = any(register in sent for register in registers)
        outcome = "applied" if changed else "no change needed (already set)"
        _log_activity(hass, entry_data, call, f"{description} - {outcome}", changed=changed)

    async def handle_set_schedule_slot(call: ServiceCall) -> dict[str, Any]:
        entry_data = _get_entry_data(hass, call)
        coordinator: DuracellShadowCoordinator = entry_data["shadow"]
        description = f"set_schedule_slot {describe_slot_request(call.data)}"

        ignored: list[str] = []
        soc: float | None = None
        try:
            data = dict(call.data)
            ignore_hold = data.pop(ATTR_IGNORE_HOLD_CHARGE, True)
            if not build_slot_registers(data):
                raise ServiceValidationError("Provide at least one field to change")

            soc = _current_soc(entry_data["data"])
            if ignore_hold and is_hold_charge(data, soc):
                ignored = [attr for attr in CHARGE_FIELDS if attr in data]
                for attr in ignored:
                    del data[attr]
                # Switching grid charging ON belongs to the ignored charge; switching
                # it OFF is always safe, so that is still passed through.
                if data.get(ATTR_CHARGE_BY_GRID):
                    del data[ATTR_CHARGE_BY_GRID]
                    ignored.append(ATTR_CHARGE_BY_GRID)
                coordinator.client.log(
                    "Ignoring hold charge for slot %s: end SOC %s%% is below the battery's "
                    "current %s%%; not writing %s",
                    data[ATTR_SLOT],
                    call.data[ATTR_CHARGE_END_SOC],
                    soc,
                    ignored,
                )

            values = build_slot_registers(data)
            # Desired-state semantics: fields that already match the inverter are
            # skipped, so calling this every cycle with unchanged values does not
            # trigger a needless write.
            sent = await coordinator.async_write_now(values) if values else {}
        except ServiceValidationError as err:
            _log_activity(hass, entry_data, call, f"{description} - rejected: {err}", changed=True)
            raise
        except HomeAssistantError as err:
            _log_activity(hass, entry_data, call, f"{description} - FAILED: {err}", changed=True)
            raise

        changed = any(register in sent for register in values)
        if ignored:
            outcome = (
                f"hold charge ignored (end SOC {call.data[ATTR_CHARGE_END_SOC]}% is "
                f"below the battery's {soc:g}%)"
            )
            if values:
                outcome += "; other fields " + ("applied" if changed else "already set")
        else:
            outcome = "applied" if changed else "no change needed (already set)"
        _log_activity(hass, entry_data, call, f"{description} - {outcome}", changed=changed)

        return {
            "written_registers": values,
            "ignored_fields": ignored,
            "battery_soc": soc,
            "changed": changed,
        }

    hass.services.async_register(
        DOMAIN, SERVICE_WRITE_REGISTERS, handle_write_registers, schema=WRITE_REGISTERS_SCHEMA
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_SCHEDULE_SLOT,
        handle_set_schedule_slot,
        schema=SET_SCHEDULE_SLOT_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
