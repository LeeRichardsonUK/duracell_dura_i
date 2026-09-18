"""Switch entity for Charge By Grid (register 2115)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CHARGE_BY_GRID_REGISTER, DOMAIN
from .shadow import DuracellShadowCoordinator


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up the Charge By Grid switch."""
    shadow: DuracellShadowCoordinator = hass.data[DOMAIN][entry.entry_id]["shadow"]
    async_add_entities([DuracellChargeByGridSwitch(shadow, entry)])


class DuracellChargeByGridSwitch(
    CoordinatorEntity[DuracellShadowCoordinator], SwitchEntity
):
    """Whether the battery is allowed to charge from the grid."""

    _attr_name = "Duracell Charge By Grid"

    def __init__(self, coordinator: DuracellShadowCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = "duracell_charge_by_grid"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Duracell Dura-i",
            manufacturer="Duracell Energy",
        )

    @property
    def is_on(self) -> bool | None:
        if not self.coordinator.data:
            return None
        raw = self.coordinator.data.get(CHARGE_BY_GRID_REGISTER)
        if raw is None:
            return None
        return raw == "1"

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_write_registers({CHARGE_BY_GRID_REGISTER: "1"})

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_write_registers({CHARGE_BY_GRID_REGISTER: "0"})
