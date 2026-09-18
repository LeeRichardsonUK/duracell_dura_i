"""Number entities for the writable charge/discharge power & end-SOC registers."""
from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, SCHEDULE_SLOTS
from .shadow import DuracellShadowCoordinator

# Guessed limits — the sample data tops out at 6000, but the true device max
# wasn't captured. Adjust native_max_value below if the inverter rejects a
# value or if you know its real ceiling.
POWER_MAX = 10000
POWER_STEP = 50


@dataclass(frozen=True, kw_only=True)
class DuracellNumberEntityDescription(NumberEntityDescription):
    """Describes a writable numeric register."""

    register: str


def _build_descriptions() -> tuple[DuracellNumberEntityDescription, ...]:
    descriptions: list[DuracellNumberEntityDescription] = []
    for slot in SCHEDULE_SLOTS:
        descriptions.append(
            DuracellNumberEntityDescription(
                key=f"slot{slot.index}_charge_power",
                name=f"Duracell Schedule {slot.index} Charge Power",
                register=slot.charge_power_register,
                native_unit_of_measurement=UnitOfPower.WATT,
                device_class=NumberDeviceClass.POWER,
                native_min_value=0,
                native_max_value=POWER_MAX,
                native_step=POWER_STEP,
                mode=NumberMode.BOX,
            )
        )
        descriptions.append(
            DuracellNumberEntityDescription(
                key=f"slot{slot.index}_charge_end_soc",
                name=f"Duracell Schedule {slot.index} Charge End SOC",
                register=slot.charge_end_soc_register,
                native_unit_of_measurement=PERCENTAGE,
                native_min_value=0,
                native_max_value=100,
                native_step=1,
                mode=NumberMode.BOX,
            )
        )
        descriptions.append(
            DuracellNumberEntityDescription(
                key=f"slot{slot.index}_discharge_power",
                name=f"Duracell Schedule {slot.index} Discharge Power",
                register=slot.discharge_power_register,
                native_unit_of_measurement=UnitOfPower.WATT,
                device_class=NumberDeviceClass.POWER,
                native_min_value=0,
                native_max_value=POWER_MAX,
                native_step=POWER_STEP,
                mode=NumberMode.BOX,
            )
        )
        descriptions.append(
            DuracellNumberEntityDescription(
                key=f"slot{slot.index}_discharge_end_soc",
                name=f"Duracell Schedule {slot.index} Discharge End SOC",
                register=slot.discharge_end_soc_register,
                native_unit_of_measurement=PERCENTAGE,
                native_min_value=0,
                native_max_value=100,
                native_step=1,
                mode=NumberMode.BOX,
            )
        )
    return tuple(descriptions)


NUMBER_TYPES = _build_descriptions()


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up the Duracell schedule number entities."""
    shadow: DuracellShadowCoordinator = hass.data[DOMAIN][entry.entry_id]["shadow"]
    async_add_entities(
        DuracellNumber(shadow, entry, description) for description in NUMBER_TYPES
    )


class DuracellNumber(CoordinatorEntity[DuracellShadowCoordinator], NumberEntity):
    """A single writable numeric register."""

    entity_description: DuracellNumberEntityDescription

    def __init__(
        self,
        coordinator: DuracellShadowCoordinator,
        entry: ConfigEntry,
        description: DuracellNumberEntityDescription,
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
    def native_value(self) -> float | None:
        if not self.coordinator.data:
            return None
        raw = self.coordinator.data.get(self.entity_description.register)
        try:
            return float(raw)
        except (TypeError, ValueError):
            return None

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_write_registers(
            {self.entity_description.register: str(int(value))}
        )
