"""HTTP client for the Duracell monitoring web API, with redacted call logging.

Every request to the web interface goes through ``DuracellApiClient`` so there
is exactly one place that can log them. Logging is controlled by the
"Web API call logging" option (Settings -> Devices & services -> Duracell
Dura-i -> Configure):

* off      - nothing is logged (default)
* summary  - one line per call: endpoint, HTTP status, duration, registers
* detailed - also the (redacted) headers, request body and response body

Entries are written at INFO level to the ``custom_components.duracell_dura_i.api``
logger, so look in the raw log / home-assistant.log rather than the UI error list.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    API_URL,
    GET_DEVICE_SHADOW_STATUS_URL,
    GET_DEVICE_SHADOW_URL,
    LOG_BODY_MAX_CHARS,
    LOG_DETAILED,
    LOG_OFF,
    PAGE_FLAGE,
    REQUEST_TIMEOUT,
    SET_DEVICE_SHADOW_URL,
)
from .redact import Redactor

# Everything that talks to the web interface logs through this logger.
API_LOGGER = logging.getLogger(__name__)

_saved_level: int | None = None


def configure_api_logging(mode: str) -> None:
    """Make API call logging visible while it is enabled.

    Many installs run the logger at WARNING, which would silently swallow the
    INFO lines, so enabling the option lowers just this logger to INFO.
    Disabling restores whatever level it had before.
    """
    global _saved_level  # noqa: PLW0603
    if mode == LOG_OFF:
        if _saved_level is not None:
            API_LOGGER.setLevel(_saved_level)
            _saved_level = None
        return

    if _saved_level is None:
        _saved_level = API_LOGGER.level
    if not 0 < API_LOGGER.level <= logging.INFO:
        API_LOGGER.setLevel(logging.INFO)


class DuracellApiError(HomeAssistantError):
    """Raised when a call to the Duracell web API fails."""


class DuracellAuthError(DuracellApiError):
    """The service refused the credentials (HTTP 401 / 403)."""


# Fields every real telemetry reply carries. A reply with none of them - for
# example an error payload returned with HTTP 200 after the credentials changed -
# is not inverter data and must not be mistaken for a successful poll.
TELEMETRY_KEYS = ("SOC", "TotalDCpower", "ETotal", "EToday")


def _compact(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False, default=str)


class DuracellApiClient:
    """Talks to the four Duracell web endpoints this integration uses."""

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        authorization: str,
        sign: str,
        goods_id: str,
        member_id: str,
        log_mode: Callable[[], str] | None = None,
    ) -> None:
        self._session = async_get_clientsession(hass)
        self._authorization = authorization
        self._sign = sign
        self._goods_id = goods_id
        self._member_id = member_id
        self._log_mode = log_mode or (lambda: LOG_OFF)
        self._redactor = Redactor([authorization, sign, goods_id, member_id])

    # ------------------------------------------------------------------ logging

    def log(self, msg: str, *args: Any) -> None:
        """Log an integration-level event alongside the API calls (when enabled)."""
        if self._log_mode() != LOG_OFF:
            API_LOGGER.info(msg, *args)

    def _body_for_log(self, data: Any, text: str | None) -> str:
        body = _compact(self._redactor.data(data)) if data is not None else (text or "")
        body = self._redactor.text(body)
        if len(body) > LOG_BODY_MAX_CHARS:
            extra = len(body) - LOG_BODY_MAX_CHARS
            body = f"{body[:LOG_BODY_MAX_CHARS]}... [truncated {extra} chars]"
        return body

    def _log_result(
        self,
        mode: str,
        name: str,
        payload: dict[str, Any],
        status: int | None,
        text: str | None,
        data: Any,
        elapsed: float,
        error: Exception | None,
    ) -> None:
        details = []
        if payload.get("ModbusArr"):
            details.append(f"registers={payload['ModbusArr']}")
        if isinstance(data, list):
            details.append(f"items={len(data)}")
        elif isinstance(data, dict) and "status" in data:
            details.append(f"status={data['status']}")

        outcome = f"HTTP {status}" if status is not None else "no response"
        line = f"API {name} -> {outcome} in {elapsed:.2f}s"
        if details:
            line += " " + " ".join(details)

        if error is not None:
            API_LOGGER.warning(
                "%s FAILED: %s", self._redactor.text(line), self._redactor.text(str(error))
            )
        else:
            API_LOGGER.info("%s", self._redactor.text(line))

        if mode == LOG_DETAILED:
            API_LOGGER.info(
                "API %s response body: %s", name, self._body_for_log(data, text)
            )

    # --------------------------------------------------------------------- HTTP

    async def _async_post(self, name: str, url: str, payload: dict[str, Any]) -> Any:
        headers = {
            "authorization": self._authorization,
            "content-type": "application/json",
            "cookie": "timezone=Europe%2FLondon",
        }
        mode = self._log_mode()
        if mode == LOG_DETAILED:
            API_LOGGER.info(
                "API %s request: POST %s headers=%s body=%s",
                name,
                self._redactor.text(url),
                _compact(self._redactor.headers(headers)),
                _compact(self._redactor.data(payload)),
            )

        started = time.monotonic()
        status: int | None = None
        text: str | None = None
        data: Any = None
        error: Exception | None = None
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                async with self._session.post(
                    url, headers=headers, json=payload
                ) as resp:
                    status = resp.status
                    text = await resp.text(errors="replace")
                    resp.raise_for_status()
            data = json.loads(text)
        except Exception as err:  # noqa: BLE001
            error = err

        if mode != LOG_OFF:
            self._log_result(
                mode, name, payload, status, text, data, time.monotonic() - started, error
            )

        if error is not None:
            error_class = DuracellAuthError if status in (401, 403) else DuracellApiError
            raise error_class(
                f"{name} failed: {str(error) or type(error).__name__}"
            ) from error
        return data

    # ---------------------------------------------------------------- endpoints

    def _shadow_payload(self, registers: dict[str, str] | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "sign": self._sign,
            "GoodsID": self._goods_id,
            "pageFlage": PAGE_FLAGE,
        }
        if registers is not None:
            payload["ModbusArr"] = json.dumps(registers)
        return payload

    async def async_get_telemetry(self) -> dict[str, Any]:
        """Fetch the live inverter readings (InverterDetailInfoNewone)."""
        data = await self._async_post(
            "InverterDetailInfoNewone",
            API_URL,
            {
                "sign": self._sign,
                "GoodsID": self._goods_id,
                "MemberAutoID": self._member_id,
            },
        )
        if not isinstance(data, dict):
            raise DuracellApiError("InverterDetailInfoNewone returned an unexpected format")
        if not any(key in data for key in TELEMETRY_KEYS):
            fields = ", ".join(sorted(str(key) for key in data)[:10]) or "none"
            raise DuracellApiError(
                f"InverterDetailInfoNewone returned no inverter data (response fields: {fields})"
            )
        return data

    async def async_get_shadow(self) -> dict[str, str]:
        """Fetch every settings register as one flat {register: value} dict."""
        data = await self._async_post(
            "getDeviceShadow", GET_DEVICE_SHADOW_URL, self._shadow_payload()
        )
        if not isinstance(data, list):
            raise DuracellApiError("getDeviceShadow returned an unexpected format")
        flat: dict[str, str] = {}
        for item in data:
            if isinstance(item, dict):
                flat.update({str(k): str(v) for k, v in item.items()})
        return flat

    async def async_set_shadow(self, registers: dict[str, str]) -> None:
        """Send register changes. This only acknowledges receipt, not that they applied."""
        data = await self._async_post(
            "setDeviceShadow", SET_DEVICE_SHADOW_URL, self._shadow_payload(registers)
        )
        if not (isinstance(data, dict) and data.get("status")):
            raise DuracellApiError(f"The inverter service rejected the write: {data}")

    async def async_get_shadow_status(self, registers: dict[str, str]) -> bool:
        """Return True once the inverter has applied the given register changes."""
        data = await self._async_post(
            "getDeviceShadowStatus",
            GET_DEVICE_SHADOW_STATUS_URL,
            self._shadow_payload(registers),
        )
        return bool(isinstance(data, dict) and data.get("status"))
