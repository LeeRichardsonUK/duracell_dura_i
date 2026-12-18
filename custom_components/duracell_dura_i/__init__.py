"""The Duracell Dura-i integration."""
from __future__ import annotations

import asyncio
import logging
import sys
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.typing import ConfigType
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import DuracellApiClient, DuracellApiError, configure_api_logging
from .const import (
    CONF_API_LOG_MODE,
    CONF_AUTHORIZATION,
    CONF_GOODS_ID,
    CONF_MEMBER_ID,
    CONF_SIGN,
    DOMAIN,
    LOG_OFF,
    SHADOW_STATUS_TIMEOUT,
    TELEMETRY_SCAN_INTERVAL,
)
from .energy import PreciseEnergyTracker
from .issues import async_record_failure, async_record_success, async_remove_issues
from .services import async_register_services
from .shadow import DuracellShadowCoordinator

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.NUMBER,
    Platform.TIME,
    Platform.SELECT,
    Platform.SWITCH,
]


class DuracellEnergyCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetches live telemetry once per scan interval (fixed at 60 seconds)."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: DuracellApiClient,
        energy: PreciseEnergyTracker,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=TELEMETRY_SCAN_INTERVAL),
        )
        self.client = client
        self.energy = energy

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            data = await self.client.async_get_telemetry()
        except DuracellApiError as err:
            # After a few failures in a row this puts a message in Settings ->
            # System -> Repairs (bad credentials get their own, more specific one).
            async_record_failure(self.hass, self.config_entry, err)
            raise UpdateFailed(str(err)) from err
        async_record_success(self.hass, self.config_entry)
        # Feed the precise energy totals. Never let a problem there cost us the
        # telemetry itself.
        try:
            self.energy.async_update(data)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Updating the precise energy totals failed")
        return data


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the integration's services (once, not per config entry)."""
    async_register_services(hass)
    return True


def _async_migrate_entity_ids(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Drop the doubled 'duracell' from entity IDs created by earlier versions.

    Earlier versions produced e.g. sensor.duracell_dura_i_duracell_battery_charge.
    Entity IDs are stored in the entity registry and never change by themselves,
    so rename them once to sensor.duracell_dura_i_battery_charge.
    """
    registry = er.async_get(hass)
    doubled = f"{DOMAIN}_duracell_"
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        platform, _, object_id = entity.entity_id.partition(".")
        if not object_id.startswith(doubled):
            continue
        new_id = f"{platform}.{DOMAIN}_{object_id[len(doubled):]}"
        if registry.async_get(new_id) is not None or hass.states.get(new_id) is not None:
            _LOGGER.warning("Not renaming %s: %s already exists", entity.entity_id, new_id)
            continue
        try:
            registry.async_update_entity(entity.entity_id, new_entity_id=new_id)
        except ValueError as err:
            _LOGGER.warning("Could not rename %s to %s: %s", entity.entity_id, new_id, err)
        else:
            _LOGGER.info("Renamed entity %s -> %s", entity.entity_id, new_id)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Duracell Dura-i from a config entry."""

    def log_mode() -> str:
        return entry.options.get(CONF_API_LOG_MODE, LOG_OFF)

    configure_api_logging(log_mode())
    client = DuracellApiClient(
        hass,
        authorization=entry.data[CONF_AUTHORIZATION],
        sign=entry.data[CONF_SIGN],
        goods_id=entry.data[CONF_GOODS_ID],
        member_id=entry.data[CONF_MEMBER_ID],
        log_mode=log_mode,
    )
    energy = PreciseEnergyTracker(hass, entry.entry_id)
    await energy.async_load()  # before the first refresh, so restored totals carry on
    data_coordinator = DuracellEnergyCoordinator(hass, entry, client, energy)
    shadow_coordinator = DuracellShadowCoordinator(hass, entry, client)

    # Raises ConfigEntryNotReady (and retries) if telemetry can't be fetched.
    await data_coordinator.async_config_entry_first_refresh()

    # The settings endpoints are less certain than telemetry, so a failure here
    # must not take the read-only sensors down with it: the writable entities
    # simply report unavailable until it recovers.
    await shadow_coordinator.async_refresh()
    if not shadow_coordinator.last_update_success:
        _LOGGER.warning(
            "Duracell device-shadow endpoint is not reachable, so the writable "
            "entities (number/time/select/switch) will be unavailable. Read-only "
            "sensors are unaffected. Last error: %s",
            shadow_coordinator.last_exception,
        )

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "data": data_coordinator,
        "shadow": shadow_coordinator,
        "entry": entry,  # services read the live options from it
    }

    _async_migrate_entity_ids(hass, entry)

    data_at_setup = dict(entry.data)

    async def _async_entry_updated(hass: HomeAssistant, updated: ConfigEntry) -> None:
        """Apply option changes live.

        Reloading the entry makes every entity go Unavailable for a second or
        so and throws away buffered writes, so only do that if the credentials
        themselves changed. The logging mode needs no reload: the client reads
        it on every call.
        """
        if dict(updated.data) != data_at_setup:
            _LOGGER.info("Duracell Dura-i credentials changed; reloading the integration")
            await hass.config_entries.async_reload(updated.entry_id)
            return
        mode = log_mode()
        configure_api_logging(mode)
        _LOGGER.info("Duracell Dura-i options updated (API call logging: %s); no reload needed", mode)

    entry.async_on_unload(shadow_coordinator.async_cancel_buffer)
    entry.async_on_unload(entry.add_update_listener(_async_entry_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


def _describe_caller(skip: int = 2) -> str:
    """Name the chain of HA / integration functions that led to this call.

    Walks frames directly (no source-file reads, which would block the event
    loop). Used to record WHO asked for an unload, since HA does not log that.
    """
    names: list[str] = []
    frame = sys._getframe(skip)  # noqa: SLF001
    while frame is not None and len(names) < 12:
        path = frame.f_code.co_filename.replace("\\", "/")
        if "/homeassistant/" in path:
            module = path.rsplit("/homeassistant/", 1)[1]
        elif "/custom_components/" in path:
            module = "custom_components/" + path.rsplit("/custom_components/", 1)[1]
        else:
            module = None
        if module:
            names.append(f"{module.removesuffix('.py')}:{frame.f_code.co_name}")
        frame = frame.f_back
    return " <- ".join(names) or "unknown"


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The user deleted the integration: clear its repair messages and saved totals."""
    async_remove_issues(hass, entry)
    await PreciseEnergyTracker(hass, entry.entry_id).async_remove()


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    # Every unload makes all entities Unavailable until setup completes again,
    # so always record who asked for it.
    _LOGGER.info("Unloading Duracell Dura-i (requested via: %s)", _describe_caller())

    # Don't lose changes that Predbat just made: send anything still buffered
    # (and let an in-flight write finish) before the entities go away.
    entry_data = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if entry_data:
        try:
            async with asyncio.timeout(SHADOW_STATUS_TIMEOUT + 10):
                await entry_data["shadow"].async_flush()
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning(
                "Buffered inverter changes could not be sent before unloading: %s", err
            )

    # Keep the precise energy totals across the reload / shutdown.
    if entry_data:
        try:
            await entry_data["data"].energy.async_save()
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Could not save the precise energy totals: %s", err)

    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id)
        configure_api_logging(LOG_OFF)
    return unload_ok
