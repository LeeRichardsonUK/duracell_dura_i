"""Precise (3 decimal place) energy totals and daily meters.

The inverter reports its energy totals as whole kWh and its power as whole W.
Between two whole-kWh ticks the total is therefore unknown to within 1 kWh. This
module recovers a much smoother, more precise total from the two readings:

* the power reading is integrated with the TRAPEZOIDAL rule (average of the
  previous and the current sample, times the time between them);
* every time the device's own whole-kWh total CHANGES, the running total is
  calibrated (snapped) to that value, so it can never drift away from the
  device's figure by more than the integer resolution;
* a second, daily meter is derived from each total and restarts at local
  midnight (the interval that straddles midnight is split there, so each day
  gets exactly its own energy).

The integral is internal: it is not an entity. Only the totals and the daily
meters are exposed (as sensors, see sensor.py). The running totals are kept in
Home Assistant's storage so they survive restarts.

An interval longer than MAX_SUB_INTERVAL (5 minutes: an outage, or Home
Assistant being down) is not integrated - inventing energy for a gap we cannot
see would risk overshooting - and the next calibration puts the total right.
"""
from __future__ import annotations

import logging
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN, ENERGY_SAVE_DELAY, MAX_SUB_INTERVAL

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1


def _num(value: Any) -> float | None:
    """A finite float from a number or numeric string, else None."""
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _first(value: Any) -> Any:
    """The telemetry reports some readings as one-element lists."""
    if isinstance(value, (list, tuple)):
        return value[0] if value else None
    return value


def _power(field: str, *, sign: float = 1.0) -> Callable[[Mapping[str, Any]], float | None]:
    """Reader for a power field in W, never negative (``sign=-1`` flips direction first)."""

    def read(data: Mapping[str, Any]) -> float | None:
        power = _num(_first(data.get(field)))
        return None if power is None else max(power * sign, 0.0)

    return read


@dataclass(frozen=True)
class EnergyPair:
    """One integer-kWh total together with the power reading that feeds it."""

    key: str
    name: str  # e.g. "Solar Energy"
    energy_key: str  # telemetry field holding the whole-kWh total
    power: Callable[[Mapping[str, Any]], float | None]  # W flowing, >= 0

    @property
    def total_name(self) -> str:
        return f"{self.name} Total Precise"

    @property
    def daily_name(self) -> str:
        return f"{self.name} Today Precise"


# gridCurrpac is signed: positive = importing, negative = exporting (confirmed by
# the energy balance in a real reply: PV 1297 W = load 401 W + grid -896 W).
ENERGY_PAIRS: tuple[EnergyPair, ...] = (
    EnergyPair("solar", "Solar Energy", "ETotal", _power("TotalDCpower")),
    EnergyPair("load", "Load Energy", "ELTotal", _power("loadCurrpac")),
    EnergyPair("import", "Import Energy", "EFTotal", _power("gridCurrpac")),
    EnergyPair("export", "Export Energy", "ETTotal", _power("gridCurrpac", sign=-1.0)),
    EnergyPair("battery_charge", "Battery Charge", "Etotal_batChrg", _power("toPbat")),
    EnergyPair("battery_discharge", "Battery Discharge", "Etotal_batDischrg", _power("fromPbat")),
)


def _trapezoid(p0: float, p1: float, seconds: float) -> float:
    """kWh from power rising/falling linearly from p0 to p1 (W) over ``seconds``."""
    return (p0 + p1) / 2.0 * seconds / 3600.0 / 1000.0


@dataclass
class _State:
    value: float | None = None  # precise running total, kWh
    last_integer: float | None = None  # last whole-kWh reading seen (calibration trigger)
    baseline: float | None = None  # the total at the start of the current day
    day: str | None = None  # local date (ISO) the baseline belongs to
    # Not persisted: after a restart the first interval has no previous sample.
    prev_time: datetime | None = None
    prev_power: float | None = None


class PreciseEnergyTracker:
    """Keeps the precise totals and daily meters for every EnergyPair."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._store: Store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.energy_{entry_id}")
        self._state = {pair.key: _State() for pair in ENERGY_PAIRS}

    # ------------------------------------------------------------------ storage

    async def async_load(self) -> None:
        """Restore the running totals saved by a previous run."""
        stored = await self._store.async_load()
        if not isinstance(stored, dict):
            return
        for key, saved in (stored.get("pairs") or {}).items():
            state = self._state.get(key)
            if state is None or not isinstance(saved, dict):
                continue
            state.value = _num(saved.get("value"))
            state.last_integer = _num(saved.get("last_integer"))
            state.baseline = _num(saved.get("baseline"))
            day = saved.get("day")
            state.day = day if isinstance(day, str) else None

    def _data_to_save(self) -> dict[str, Any]:
        return {
            "pairs": {
                key: {
                    "value": state.value,
                    "last_integer": state.last_integer,
                    "baseline": state.baseline,
                    "day": state.day,
                }
                for key, state in self._state.items()
            }
        }

    async def async_save(self) -> None:
        """Write the running totals now (used when the integration unloads)."""
        await self._store.async_save(self._data_to_save())

    async def async_remove(self) -> None:
        """Delete the stored totals (the integration was deleted)."""
        await self._store.async_remove()

    # ------------------------------------------------------------------ reading

    def total(self, key: str) -> float | None:
        """The precise running total in kWh."""
        return self._state[key].value

    def daily(self, key: str) -> float | None:
        """Energy since local midnight in kWh (never negative)."""
        state = self._state[key]
        if state.value is None or state.baseline is None:
            return None
        return max(state.value - state.baseline, 0.0)

    def day_start(self, key: str) -> datetime | None:
        """Start (local midnight) of the day the daily meter is counting."""
        state = self._state[key]
        if state.day is None:
            return None
        return dt_util.start_of_local_day(date.fromisoformat(state.day))

    # ------------------------------------------------------------------ updating

    @callback
    def async_update(self, data: Mapping[str, Any], now: datetime | None = None) -> None:
        """Feed one telemetry reply in. Call once per successful poll."""
        now = (now or dt_util.utcnow()).astimezone(timezone.utc)
        local = dt_util.as_local(now)
        midnight = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        today = local.date().isoformat()

        for pair in ENERGY_PAIRS:
            self._update_pair(self._state[pair.key], pair, data, now, midnight, today)
        self._store.async_delay_save(self._data_to_save, ENERGY_SAVE_DELAY)

    @staticmethod
    def _update_pair(
        state: _State,
        pair: EnergyPair,
        data: Mapping[str, Any],
        now: datetime,
        midnight: datetime,
        today: str,
    ) -> None:
        integer = _num(data.get(pair.energy_key))
        power = pair.power(data)

        # 1. integrate (trapezoid) from the previous sample to this one
        if (
            state.value is not None
            and power is not None
            and state.prev_power is not None
            and state.prev_time is not None
        ):
            seconds = (now - state.prev_time).total_seconds()
            if 0 < seconds <= MAX_SUB_INTERVAL:
                if state.prev_time < midnight <= now:
                    # Crossed local midnight: split there so each day gets its own
                    # share. The power at midnight is interpolated linearly.
                    before = (midnight - state.prev_time).total_seconds()
                    p_mid = state.prev_power + (power - state.prev_power) * (before / seconds)
                    state.value += _trapezoid(state.prev_power, p_mid, before)
                    state.baseline, state.day = state.value, today
                    state.value += _trapezoid(p_mid, power, seconds - before)
                else:
                    state.value += _trapezoid(state.prev_power, power, seconds)
        # No usable power reading: do not bridge the gap on the next sample.
        state.prev_time, state.prev_power = (now, power) if power is not None else (None, None)

        # 2. calibrate: whenever the device's own whole-kWh total changes, snap to it
        if integer is not None:
            if state.value is None or state.last_integer is None or integer != state.last_integer:
                state.value = integer
            state.last_integer = integer

        # 3. a new local day that was not caught in the split above (first run,
        #    restart, or a gap): the daily meter restarts from the current total
        if state.value is not None and (state.baseline is None or state.day != today):
            state.baseline, state.day = state.value, today
