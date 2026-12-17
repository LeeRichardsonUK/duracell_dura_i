"""Write entries to Home Assistant's Activity pane (the logbook).

Entries that are not tied to an entity are only shown in the main Activity
panel: any view filtered by device or entity (a device page, an entity's
history, the Logbook card) matches on the event's ``entity_id`` and so cannot
show them. Each entry is therefore attached to one of this integration's
entities - the "Inverter On-Line" binary sensor - which makes it appear on the
device page and that entity's Activity as well as in the main panel.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .const import (
    ACTIVITY_ALL,
    ACTIVITY_CHANGES,
    ACTIVITY_OFF,
    CONF_ACTIVITY_LOG_MODE,
    DOMAIN,
)

if TYPE_CHECKING:
    from .api import DuracellApiClient

# Same value as homeassistant.const.EVENT_LOGBOOK_ENTRY. Fired directly (rather
# than via the logbook.log action) so the logbook isn't a hard dependency: if it
# isn't loaded the event is simply ignored. The event data is exactly what
# logbook.log produces: name, message, domain and optionally entity_id.
EVENT_LOGBOOK_ENTRY = "logbook_entry"

ACTIVITY_NAME = "Duracell Dura-i"

# The entity the entries are attached to (looked up by unique id, so it still
# works if the user renames the entity).
ANCHOR_PLATFORM = "binary_sensor"
ANCHOR_UNIQUE_ID = "duracell_inverter_online"


@callback
def anchor_entity_id(hass: HomeAssistant) -> str | None:
    """Entity ID of the entity Activity entries are attached to, if registered."""
    return er.async_get(hass).async_get_entity_id(ANCHOR_PLATFORM, DOMAIN, ANCHOR_UNIQUE_ID)


@callback
def async_log_activity(
    hass: HomeAssistant,
    message: str,
    *,
    entity_id: str | None = None,
    context: Context | None = None,
) -> None:
    """Add a line to the Activity pane: "<Duracell Dura-i> <message>".

    Passing the service call's context lets the logbook attribute the entry to
    whoever (user, automation, script, Predbat's API token) made the call.
    """
    data = {"name": ACTIVITY_NAME, "message": message, "domain": DOMAIN}
    if entity_id:
        data["entity_id"] = entity_id
    hass.bus.async_fire(EVENT_LOGBOOK_ENTRY, data, context=context)


@callback
def async_log_for_entry(
    hass: HomeAssistant,
    entry: ConfigEntry | None,
    message: str,
    *,
    changed: bool,
    context: Context | None = None,
    client: DuracellApiClient | None = None,
) -> None:
    """Record a line in the Activity pane, honouring the "Activity" option.

    ``changed`` is True when something was queued or written, or a call failed or
    was rejected; False for calls that needed no change or were an ignored hold
    (those are only recorded when the option is "all service calls").
    """
    options = entry.options if entry is not None else {}
    mode = options.get(CONF_ACTIVITY_LOG_MODE, ACTIVITY_ALL)
    if mode == ACTIVITY_OFF or (mode == ACTIVITY_CHANGES and not changed):
        return
    entity_id = anchor_entity_id(hass)
    if client is not None:
        # Visible in the API call log too (when that is on), to confirm entries are
        # being created even if the Activity pane is filtered or not showing them.
        client.log("Activity pane entry (attached to %s): %s", entity_id or "no entity", message)
    async_log_activity(hass, message, entity_id=entity_id, context=context)
