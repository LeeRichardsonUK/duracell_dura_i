"""Select entities for the schedule frequency registers (Once / Everyday)."""
from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, SCHEDULE_SLOTS
from .shadow import DuracellShadowCoordinator

FREQUENCY_OPTIONS = {"0": "Once", "1": "Everyday"}
FREQUENCY_OPTIONS_REVERSE = {v: k for k, v in FREQUENCY_OPTIONS.items()}


@dataclass(frozen=True, kw_only=True)
class DuracellSelectEntityDescription(SelectEntityDescription):
    """Describes a writable frequency register."""

    register: str


def _build_descriptions() -> tuple[DuracellSelectEntityDescription, ...]:
    return tuple(
        DuracellSelectEntityDescription(
            key=f"slot{slot.index}_frequency",
            name=f"Duracell Schedule {slot.index} Frequency",
            register=slot.freq_register,
            options=list(FREQUENCY_OPTIONS.values()),
        )
        for slot in SCHEDULE_SLOTS
    )


SELECT_TYPES = _build_descriptions()


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up the Duracell schedule frequency select entities."""
    shadow: DuracellShadowCoordinator = hass.data[DOMAIN][entry.entry_id]["shadow"]
    async_add_entities(
        DuracellSelect(shadow, entry, description) for description in SELECT_TYPES
    )


class DuracellSelect(CoordinatorEntity[DuracellShadowCoordinator], SelectEntity):
    """A single writable frequency register."""

    entity_description: DuracellSelectEntityDescription

    def __init__(
        self,
        coordinator: DuracellShadowCoordinator,
        entry: ConfigEntry,
        description: DuracellSelectEntityDescription,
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
    def current_option(self) -> str | None:
        if not self.coordinator.data:
            return None
        raw = self.coordinator.data.get(self.entity_description.register)
        return FREQUENCY_OPTIONS.get(raw)

    async def async_select_option(self, option: str) -> None:
        raw = FREQUENCY_OPTIONS_REVERSE[option]
        await self.coordinator.async_write_registers(
            {self.entity_description.register: raw}
        )
