"""Coordinator for the Duracell 'device shadow' (settings) with buffered writes.

Reverse-engineered flow (from captured requests):
1. getDeviceShadow          -> list[{register: value}], flattened into one dict.
2. User changes field(s), presses Upload -> only the *changed* registers are sent.
3. setDeviceShadow          -> {"status": true} just acknowledges receipt.
4. getDeviceShadowStatus    -> polled with the SAME body as step 3 until
                               {"status": true}, meaning the inverter applied it.
5. getDeviceShadow again    -> refetch everything to repopulate the page.

Write buffering
---------------
Callers such as Predbat change entities one at a time. Doing steps 2-5 for each
one would be slow, and because the old setters only returned once the inverter
had applied the change, a caller's *next* write could not even start until the
previous cycle finished.

Instead ``async_queue_write`` returns immediately: the new value is shown
optimistically (so a caller that reads the entity back sees it straight away)
and everything that arrives within WRITE_BUFFER_SECONDS of each other is sent
as ONE setDeviceShadow call followed by ONE status-poll loop and ONE refetch.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .activity import async_log_for_entry
from .api import DuracellApiClient, DuracellApiError
from .const import (
    DOMAIN,
    POWER_REGISTER_ZERO_PAIR,
    SHADOW_SCAN_INTERVAL,
    SHADOW_STATUS_POLL_INTERVAL,
    SHADOW_STATUS_TIMEOUT,
    WRITE_BUFFER_MAX_SECONDS,
    WRITE_BUFFER_SECONDS,
)

_LOGGER = logging.getLogger(__name__)


class DuracellShadowCoordinator(DataUpdateCoordinator[dict[str, str]]):
    """Holds the device-shadow register map and a buffer of unsent changes."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, client: DuracellApiClient
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_shadow",
            update_interval=timedelta(seconds=SHADOW_SCAN_INTERVAL),
        )
        self.client = client
        self._write_lock = asyncio.Lock()
        self._pending: dict[str, str] = {}  # buffered, not sent yet
        self._inflight: dict[str, str] = {}  # sent, waiting for the inverter
        self._first_pending_at: float | None = None
        self._flush_unsub: CALLBACK_TYPE | None = None
        self.last_failed_batch: dict[str, str] = {}  # for error reporting

    # ----------------------------------------------------------------- reading

    async def _async_update_data(self) -> dict[str, str]:
        try:
            return await self.client.async_get_shadow()
        except DuracellApiError as err:
            raise UpdateFailed(str(err)) from err

    def get_value(self, register: str) -> str | None:
        """Current value of a register, including changes that are still in flight.

        Buffered and in-flight values win over the last fetched data, so an
        entity shows what was just requested instead of flickering back to the
        old value until the inverter has confirmed.
        """
        if register in self._pending:
            return self._pending[register]
        if register in self._inflight:
            return self._inflight[register]
        return (self.data or {}).get(register)

    # ---------------------------------------------------------------- buffering

    @callback
    def async_queue_write(
        self, values: dict[str, str], *, force: bool = False
    ) -> dict[str, str]:
        """Buffer register changes; they are sent together after a short quiet period.

        Returns immediately. Values that already match what the inverter has
        (or is about to have) are dropped, like the web page which only sends
        changed fields - unless ``force`` is set.

        Returns the registers from ``values`` that are now waiting to be sent
        ({} if every one of them was already set), so callers can report what
        will happen.
        """
        changed = False
        known = self.data or {}
        for register, value in values.items():
            baseline = self._inflight.get(register, known.get(register))
            if not force and baseline == value:
                # No-op now; also cancels an earlier buffered change that this reverts.
                if self._pending.pop(register, None) is not None:
                    changed = True
                continue
            if self._pending.get(register) != value:
                self._pending[register] = value
                changed = True

        if not self._pending:
            self._cancel_flush_timer()
            self._first_pending_at = None
        elif changed or force:
            self._schedule_flush()

        if changed:
            self.client.log(
                "Buffered inverter write %s (%d change(s) waiting to be sent)",
                values,
                len(self._pending),
            )
            self.async_update_listeners()  # publish the optimistic values

        return {r: v for r, v in values.items() if self._pending.get(r) == v}

    def _schedule_flush(self) -> None:
        now = time.monotonic()
        if self._first_pending_at is None:
            self._first_pending_at = now
        remaining = self._first_pending_at + WRITE_BUFFER_MAX_SECONDS - now
        delay = max(0.0, min(WRITE_BUFFER_SECONDS, remaining))
        self._cancel_flush_timer()
        self._flush_unsub = async_call_later(self.hass, delay, self._handle_flush_timer)

    def _cancel_flush_timer(self) -> None:
        if self._flush_unsub is not None:
            self._flush_unsub()
            self._flush_unsub = None

    @callback
    def _handle_flush_timer(self, _now: object) -> None:
        self._flush_unsub = None
        self.hass.async_create_background_task(
            self._async_flush_background(), name=f"{DOMAIN} buffered write"
        )

    async def _async_flush_background(self) -> None:
        try:
            await self._async_flush()
        except DuracellApiError as err:
            _LOGGER.error(
                "Buffered write to the inverter failed; the change was NOT applied: %s",
                err,
            )
            # The calls that queued these changes have long since returned
            # success, so this is the only place the user can learn it failed.
            changes = ", ".join(f"{r}={v}" for r, v in sorted(self.last_failed_batch.items()))
            async_log_for_entry(
                self.hass,
                self.config_entry,
                f"write to the inverter FAILED, not applied ({changes}): {err}",
                changed=True,
                client=self.client,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Unexpected error writing buffered changes to the inverter")

    @callback
    def async_cancel_buffer(self) -> None:
        """Called on unload: stop the timer and say so if changes are being dropped."""
        self._cancel_flush_timer()
        if self._pending:
            _LOGGER.warning(
                "Discarding %d buffered inverter change(s) because the integration "
                "is unloading: %s",
                len(self._pending),
                self._pending,
            )
            self._pending = {}

    # ------------------------------------------------------------------ writing

    async def async_flush(self) -> dict[str, str]:
        """Send everything buffered right now and wait until the inverter applied it.

        Returns the registers that were actually sent ({} if nothing needed sending).
        """
        self._cancel_flush_timer()
        return await self._async_flush()

    async def async_write_now(
        self, values: dict[str, str], *, force: bool = False
    ) -> dict[str, str]:
        """Merge ``values`` into the buffer, send immediately, and wait for the result.

        Returns the registers actually sent. That can include other buffered
        changes that were waiting, and omits any of ``values`` that already
        matched the inverter (unless ``force``).
        """
        self.async_queue_write(values, force=force)
        return await self.async_flush()

    async def _async_flush(self) -> dict[str, str]:
        async with self._write_lock:
            if not self._pending:
                return {}
            batch, self._pending = self._pending, {}
            self._first_pending_at = None
            self._inflight = batch

            success = False
            fresh: dict[str, str] = {}
            try:
                await self._async_apply(batch)
                try:
                    fresh = await self.client.async_get_shadow()
                except DuracellApiError as err:
                    # The inverter confirmed the write; only the refetch failed.
                    _LOGGER.warning("Write applied but refreshing settings failed: %s", err)
                    fresh = {**(self.data or {}), **batch}
                success = True
            finally:
                self._inflight = {}
                if success:
                    self.async_set_updated_data(fresh)
                else:
                    # Failed: drop the optimistic values so entities show reality.
                    self.last_failed_batch = batch
                    self.async_update_listeners()
            return batch

    async def _async_apply(self, batch: dict[str, str]) -> None:
        payload_values = dict(batch)
        # Every power register needs the register just below it zeroed.
        for register, zero_register in POWER_REGISTER_ZERO_PAIR.items():
            if register in payload_values:
                payload_values.setdefault(zero_register, "0")

        self.client.log(
            "Sending %d register(s) to the inverter in one call: %s",
            len(payload_values),
            payload_values,
        )
        await self.client.async_set_shadow(payload_values)
        await self._async_wait_for_status(payload_values)

    async def _async_wait_for_status(self, registers: dict[str, str]) -> None:
        """Poll getDeviceShadowStatus (same body as the write) until it reports done."""
        deadline = time.monotonic() + SHADOW_STATUS_TIMEOUT
        while True:
            if await self.client.async_get_shadow_status(registers):
                return
            if time.monotonic() >= deadline:
                raise DuracellApiError(
                    "Timed out waiting for the inverter to apply the change"
                )
            await asyncio.sleep(SHADOW_STATUS_POLL_INTERVAL)
