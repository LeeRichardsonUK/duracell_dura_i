"""Binary sensor platform for Duracell Dura-i."""
from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import DuracellEnergyCoordinator
from .const import DOMAIN


def _get_status(data: dict) -> Any:
    return (data.get("ESP32Version") or {}).get("Status")


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up the Duracell inverter connectivity binary sensor."""
    coordinator: DuracellEnergyCoordinator = hass.data[DOMAIN][entry.entry_id]["data"]
    async_add_entities([DuracellOnlineBinarySensor(coordinator, entry)])


class DuracellOnlineBinarySensor(
    CoordinatorEntity[DuracellEnergyCoordinator], BinarySensorEntity
):
    """Whether the Duracell inverter is currently reporting as online."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_has_entity_name = True
    _attr_name = "Inverter On-Line"

    def __init__(self, coordinator: DuracellEnergyCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = "duracell_inverter_online"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Duracell Dura-i",
            manufacturer="Duracell Energy",
        )

    @property
    def is_on(self) -> bool | None:
        try:
            return _get_status(self.coordinator.data) != "Offline"
        except (KeyError, TypeError):
            return None
