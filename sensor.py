"""Sensor platform for Duracell Dura-i."""
from __future__ import annotations

from collections.abc import Callable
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


def _to_int(value: Any, default: int = 0) -> int:
    """Mimic the Jinja `| int(0)` filter used in the original REST sensors."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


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
        name="Duracell Solar Power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: _to_int(d.get("TotalDCpower")),
    ),
    DuracellSensorEntityDescription(
        key="battery_output_power",
        name="Duracell Battery Output",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: _to_int(d.get("fromPbat")) - _to_int(d.get("toPbat")),
    ),
    DuracellSensorEntityDescription(
        key="battery_charge_power",
        name="Duracell Battery Charge Power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: _to_int(d.get("toPbat")),
    ),
    DuracellSensorEntityDescription(
        key="battery_discharge_power",
        name="Duracell Battery Discharge Power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: _to_int(d.get("fromPbat")),
    ),
    DuracellSensorEntityDescription(
        key="battery_charge",
        name="Duracell Battery Charge",
        native_unit_of_measurement=PERCENTAGE,
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.get("SOC"),
    ),
    DuracellSensorEntityDescription(
        key="grid_power",
        name="Duracell Grid Power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_get("gridCurrpac[0]"),
    ),
    DuracellSensorEntityDescription(
        key="load_power",
        name="Duracell Load Power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_get("loadCurrpac[0]"),
    ),
    DuracellSensorEntityDescription(
        key="panel_voltage",
        name="Duracell Panel Voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_get("data.Vdc[0]"),
    ),
    DuracellSensorEntityDescription(
        key="load_voltage",
        name="Duracell Load Voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_get("loadVac[0]"),
    ),
    DuracellSensorEntityDescription(
        key="battery_health",
        name="Duracell Battery Health",
        native_unit_of_measurement=PERCENTAGE,
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.get("SOH"),
    ),
    DuracellSensorEntityDescription(
        key="bms_temperature",
        name="Duracell BMS Temperature",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.get("BMS_temp"),
    ),
    DuracellSensorEntityDescription(
        key="inverter_temperature",
        name="Duracell Inverter Temperature",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.get("Tntc"),
    ),
    DuracellSensorEntityDescription(
        key="total_battery_charge",
        name="Duracell Total Battery Charge",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: d.get("Etotal_batChrg"),
    ),
    DuracellSensorEntityDescription(
        key="total_battery_discharge",
        name="Duracell Total Battery Discharge",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: d.get("Etotal_batDischrg"),
    ),
    DuracellSensorEntityDescription(
        key="total_solar_energy",
        name="Duracell Solar Energy Total",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: d.get("ETotal"),
    ),
    DuracellSensorEntityDescription(
        key="total_load_energy",
        name="Duracell Load Energy Total",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: d.get("ELTotal"),
    ),
    DuracellSensorEntityDescription(
        key="total_import_energy",
        name="Duracell Import Energy Total",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: d.get("EFTotal"),
    ),
    DuracellSensorEntityDescription(
        key="total_export_energy",
        name="Duracell Export Energy Total",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: d.get("ETTotal"),
    ),
    DuracellSensorEntityDescription(
        key="today_solar_energy",
        name="Duracell Solar Energy Today",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: d.get("EToday"),
    ),
    DuracellSensorEntityDescription(
        key="today_load_energy",
        name="Duracell Load Energy Today",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: d.get("ELDay"),
    ),
    DuracellSensorEntityDescription(
        key="today_import_energy",
        name="Duracell Import Energy Today",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: d.get("EFDay"),
    ),
    DuracellSensorEntityDescription(
        key="today_export_energy",
        name="Duracell Export Energy Today",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: d.get("ETDay"),
    ),
    DuracellSensorEntityDescription(
        key="wifi_strength",
        name="Duracell WiFi Strength",
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS,
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: _to_int(d.get("WifiStrength")) * -1,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up Duracell Energy sensors from a config entry."""
    coordinator: DuracellEnergyCoordinator = hass.data[DOMAIN][entry.entry_id]["data"]
    async_add_entities(
        DuracellSensor(coordinator, entry, description) for description in SENSOR_TYPES
    )


class DuracellSensor(CoordinatorEntity[DuracellEnergyCoordinator], SensorEntity):
    """Representation of a single Duracell Energy value."""

    entity_description: DuracellSensorEntityDescription
    _attr_has_entity_name = False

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
            return self.entity_description.value_fn(self.coordinator.data)
        except (KeyError, IndexError, TypeError):
            return None
