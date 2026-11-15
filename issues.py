"""Repair issues (Settings -> System -> Repairs) for this integration.

When the integration cannot get data for several polls in a row it raises a
repair issue that tells the user what to do, and removes it again by itself as
soon as data flows. Two flavours:

* credentials_invalid - the service answered HTTP 401/403: the Authorization /
  Sign values are no longer accepted. Points the user at Configure.
* connection_lost     - anything else (network down, service error, a reply with
  no inverter data ...). Usually temporary, but the text also mentions Configure
  in case the credentials are the real cause, since the service may not report
  that as a clean 401/403.

The failure count lives in hass.data, not on the coordinator, because Home
Assistant builds a NEW coordinator for every setup retry; a count kept on the
coordinator would never get past 1 while the entry is stuck retrying.

(Named issues.py rather than repairs.py: Home Assistant treats a repairs.py as
the repair-flow platform, which this integration does not need.)
"""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir

from .api import DuracellApiError, DuracellAuthError
from .const import DOMAIN

ISSUE_CREDENTIALS = "credentials_invalid"
ISSUE_CONNECTION = "connection_lost"

# Consecutive failed telemetry polls (one per minute) before an issue is shown,
# so a brief blip doesn't put a scary message in the Repairs list.
FAILURES_BEFORE_ISSUE = 3

_FAILURES_KEY = f"{DOMAIN}_poll_failures"


def _issue_id(kind: str, entry: ConfigEntry) -> str:
    return f"{kind}_{entry.entry_id}"


@callback
def _delete_issues(hass: HomeAssistant, entry: ConfigEntry) -> None:
    for kind in (ISSUE_CREDENTIALS, ISSUE_CONNECTION):
        ir.async_delete_issue(hass, DOMAIN, _issue_id(kind, entry))


@callback
def async_record_failure(
    hass: HomeAssistant, entry: ConfigEntry, err: DuracellApiError
) -> None:
    """Count a failed poll and, after enough in a row, raise the matching issue."""
    failures: dict[str, int] = hass.data.setdefault(_FAILURES_KEY, {})
    failures[entry.entry_id] = count = failures.get(entry.entry_id, 0) + 1
    if count < FAILURES_BEFORE_ISSUE:
        return

    if isinstance(err, DuracellAuthError):
        kind, other, severity = ISSUE_CREDENTIALS, ISSUE_CONNECTION, ir.IssueSeverity.ERROR
    else:
        kind, other, severity = ISSUE_CONNECTION, ISSUE_CREDENTIALS, ir.IssueSeverity.WARNING

    # Only one of the two at a time, following whatever the latest failure was.
    ir.async_delete_issue(hass, DOMAIN, _issue_id(other, entry))
    ir.async_create_issue(
        hass,
        DOMAIN,
        _issue_id(kind, entry),
        is_fixable=False,
        severity=severity,
        translation_key=kind,
        translation_placeholders={"error": str(err)},
    )


@callback
def async_record_success(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """A poll worked: forget the failures and clear any issue."""
    failures: dict[str, int] = hass.data.get(_FAILURES_KEY, {})
    if failures.pop(entry.entry_id, None) is not None:
        _delete_issues(hass, entry)


@callback
def async_remove_issues(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The entry is being deleted: leave nothing behind in the Repairs list."""
    hass.data.get(_FAILURES_KEY, {}).pop(entry.entry_id, None)
    _delete_issues(hass, entry)
