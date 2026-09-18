"""Time entities for the writable charge/discharge schedule start/end times."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import time as dt_time

from homeassistant.components.time import TimeEntity, TimeEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, SCHEDULE_SLOTS
from .shadow import DuracellShadowCoordinator
from .util import decode_register_time, encode_register_time


@dataclass(frozen=True, kw_only=True)
class DuracellTimeEntityDescription(TimeEntityDescription):
    """Describes a writable time register (encoded as H*256+M)."""

    register: str


def _build_descriptions() -> tuple[DuracellTimeEntityDescription, ...]:
    descriptions: list[DuracellTimeEntityDescription] = []
    for slot in SCHEDULE_SLOTS:
        descriptions.extend(
            [
                DuracellTimeEntityDescription(
                    key=f"slot{slot.index}_charge_start",
                    name=f"Duracell Schedule {slot.index} Charge Start",
                    register=slot.charge_start_register,
                ),
                DuracellTimeEntityDescription(
                    key=f"slot{slot.index}_charge_end",
                    name=f"Duracell Schedule {slot.index} Charge End",
                    register=slot.charge_end_register,
                ),
                DuracellTimeEntityDescription(
                    key=f"slot{slot.index}_discharge_start",
                    name=f"Duracell Schedule {slot.index} Discharge Start",
                    register=slot.discharge_start_register,
                ),
                DuracellTimeEntityDescription(
                    key=f"slot{slot.index}_discharge_end",
                    name=f"Duracell Schedule {slot.index} Discharge End",
                    register=slot.discharge_end_register,
                ),
            ]
        )
    return tuple(descriptions)


TIME_TYPES = _build_descriptions()


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up the Duracell schedule time entities."""
    shadow: DuracellShadowCoordinator = hass.data[DOMAIN][entry.entry_id]["shadow"]
    async_add_entities(
        DuracellTime(shadow, entry, description) for description in TIME_TYPES
    )


class DuracellTime(CoordinatorEntity[DuracellShadowCoordinator], TimeEntity):
    """A single writable time-of-day register."""

    entity_description: DuracellTimeEntityDescription

    def __init__(
        self,
        coordinator: DuracellShadowCoordinator,
        entry: ConfigEntry,
        description: DuracellTimeEntityDescription,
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
    def native_value(self) -> dt_time | None:
        if not self.coordinator.data:
            return None
        raw = self.coordinator.data.get(self.entity_description.register)
        return decode_register_time(raw)

    async def async_set_value(self, value: dt_time) -> None:
        await self.coordinator.async_write_registers(
            {self.entity_description.register: encode_register_time(value)}
        )
