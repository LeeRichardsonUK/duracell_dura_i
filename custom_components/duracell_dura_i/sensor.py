"""Sensor platform for Duracell Dura-i."""
from __future__ import annotations

import math
from collections.abc import Callable
from datetime import datetime
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import DuracellEnergyCoordinator
from .const import DOMAIN
from .energy import ENERGY_PAIRS, EnergyPair


def _reading(value: Any) -> Any:
    """A usable sensor value, or None when the inverter isn't providing one.

    While the inverter has nothing to report (for example right around midnight) the
    service sends "-" for the live readings. Home Assistant raises an error if a
    numeric sensor is given text like that, so such values are reported as unknown
    instead. Real numbers, including numeric strings such as "52.0", pass through
    unchanged.
    """
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(number) else None


def _int_or_none(value: Any) -> int | None:
    """A whole number from a reading, or None if there isn't one."""
    reading = _reading(value)
    return None if reading is None else int(round(float(reading)))


def _battery_output(data: dict) -> int | None:
    """Net battery output in W: discharge minus charge, unknown if either is missing."""
    discharge, charge = _int_or_none(data.get("fromPbat")), _int_or_none(data.get("toPbat"))
    return None if discharge is None or charge is None else discharge - charge


def _wifi_dbm(data: dict) -> int | None:
    """The portal reports signal strength without its minus sign."""
    strength = _int_or_none(data.get("WifiStrength"))
    return None if strength is None else -strength


def _get(path: str) -> Callable[[dict], Any]:
    """Build a getter for a dotted/indexed path, e.g. 'data.Vdc[0]'."""

    def getter(data: dict) -> Any:
        current: Any = data
        for part in path.replace("]", "").split("."):
            if "[" in part:
                key, idx = part.split("[")
                current = current.get(key, [])
                current = current[int(idx)]
            else:
                current = current.get(part)
        return current

    return getter


@dataclass(frozen=True, kw_only=True)
class DuracellSensorEntityDescription(SensorEntityDescription):
    """Describes a Duracell sensor and how to pull its value from the API payload."""

    value_fn: Callable[[dict], Any]


SENSOR_TYPES: tuple[DuracellSensorEntityDescription, ...] = (
    DuracellSensorEntityDescription(
        key="solar_power",
        name="Solar Power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: _int_or_none(d.get("TotalDCpower")),
    ),
    DuracellSensorEntityDescription(
        key="battery_output_power",
        name="Battery Output",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_battery_output,
    ),
    DuracellSensorEntityDescription(
        key="battery_charge_power",
        name="Battery Charge Power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: _int_or_none(d.get("toPbat")),
    ),
    DuracellSensorEntityDescription(
        key="battery_discharge_power",
        name="Battery Discharge Power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: _int_or_none(d.get("fromPbat")),
    ),
    DuracellSensorEntityDescription(
        key="battery_charge",
        name="Battery Charge",
        native_unit_of_measurement=PERCENTAGE,
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.get("SOC"),
    ),
    DuracellSensorEntityDescription(
        key="grid_power",
        name="Grid Power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_get("gridCurrpac[0]"),
    ),
    DuracellSensorEntityDescription(
        key="load_power",
        name="Load Power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_get("loadCurrpac[0]"),
    ),
    DuracellSensorEntityDescription(
        key="panel_voltage",
        name="Panel Voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_get("data.Vdc[0]"),
    ),
    DuracellSensorEntityDescription(
        key="load_voltage",
        name="Load Voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_get("loadVac[0]"),
    ),
    DuracellSensorEntityDescription(
        key="battery_health",
        name="Battery Health",
        native_unit_of_measurement=PERCENTAGE,
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.get("SOH"),
    ),
    DuracellSensorEntityDescription(
        key="bms_temperature",
        name="BMS Temperature",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.get("BMS_temp"),
    ),
    DuracellSensorEntityDescription(
        key="inverter_temperature",
        name="Inverter Temperature",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.get("Tntc"),
    ),
    DuracellSensorEntityDescription(
        key="total_battery_charge",
        name="Total Battery Charge",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: d.get("Etotal_batChrg"),
    ),
    DuracellSensorEntityDescription(
        key="total_battery_discharge",
        name="Total Battery Discharge",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: d.get("Etotal_batDischrg"),
    ),
    DuracellSensorEntityDescription(
        key="total_solar_energy",
        name="Solar Energy Total",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: d.get("ETotal"),
    ),
    DuracellSensorEntityDescription(
        key="total_load_energy",
        name="Load Energy Total",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: d.get("ELTotal"),
    ),
    DuracellSensorEntityDescription(
        key="total_import_energy",
        name="Import Energy Total",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: d.get("EFTotal"),
    ),
    DuracellSensorEntityDescription(
        key="total_export_energy",
        name="Export Energy Total",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: d.get("ETTotal"),
    ),
    DuracellSensorEntityDescription(
        key="today_solar_energy",
        name="Solar Energy Today",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: d.get("EToday"),
    ),
    DuracellSensorEntityDescription(
        key="today_load_energy",
        name="Load Energy Today",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: d.get("ELDay"),
    ),
    DuracellSensorEntityDescription(
        key="today_import_energy",
        name="Import Energy Today",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: d.get("EFDay"),
    ),
    DuracellSensorEntityDescription(
        key="today_export_energy",
        name="Export Energy Today",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: d.get("ETDay"),
    ),
    DuracellSensorEntityDescription(
        key="wifi_strength",
        name="WiFi Strength",
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS,
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_wifi_dbm,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up Duracell Energy sensors from a config entry."""
    coordinator: DuracellEnergyCoordinator = hass.data[DOMAIN][entry.entry_id]["data"]
    entities: list[SensorEntity] = [
        DuracellSensor(coordinator, entry, description) for description in SENSOR_TYPES
    ]
    # The 3 decimal place totals and their daily meters (see energy.py).
    for pair in ENERGY_PAIRS:
        entities.append(PreciseEnergySensor(coordinator, entry, pair, daily=False))
        entities.append(PreciseEnergySensor(coordinator, entry, pair, daily=True))
    async_add_entities(entities)


class DuracellSensor(CoordinatorEntity[DuracellEnergyCoordinator], SensorEntity):
    """Representation of a single Duracell Energy value."""

    entity_description: DuracellSensorEntityDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: DuracellEnergyCoordinator,
        entry: ConfigEntry,
        description: DuracellSensorEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"duracell_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Duracell Dura-i",
            manufacturer="Duracell Energy",
        )

    @property
    def native_value(self) -> Any:
        try:
            return _reading(self.entity_description.value_fn(self.coordinator.data))
        except (KeyError, IndexError, TypeError, AttributeError):
            return None


class PreciseEnergySensor(CoordinatorEntity[DuracellEnergyCoordinator], SensorEntity):
    """A 3 decimal place energy total, or the meter that restarts daily from it.

    Built by integrating the power reading and calibrating to the device's own
    whole-kWh total; the maths lives in energy.py.
    """

    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = 3

    def __init__(
        self,
        coordinator: DuracellEnergyCoordinator,
        entry: ConfigEntry,
        pair: EnergyPair,
        *,
        daily: bool,
    ) -> None:
        super().__init__(coordinator)
        self._pair = pair
        self._daily = daily
        self._attr_name = pair.daily_name if daily else pair.total_name
        self._attr_unique_id = f"duracell_precise_{pair.key}_{'daily' if daily else 'total'}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Duracell Dura-i",
            manufacturer="Duracell Energy",
        )

    @property
    def native_value(self) -> float | None:
        energy = self.coordinator.energy
        value = energy.daily(self._pair.key) if self._daily else energy.total(self._pair.key)
        return None if value is None else round(value, 3)

    @property
    def last_reset(self) -> datetime | None:
        """The daily meters restart at local midnight; the running totals never do."""
        return self.coordinator.energy.day_start(self._pair.key) if self._daily else None
