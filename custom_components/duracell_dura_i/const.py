"""Constants for the Duracell Energy integration."""
from __future__ import annotations

from dataclasses import dataclass

DOMAIN = "duracell_dura_i"

CONF_AUTHORIZATION = "authorization"
CONF_SIGN = "sign"
CONF_GOODS_ID = "goods_id"
CONF_MEMBER_ID = "member_id"

# Options (Configure dialog)
CONF_API_LOG_MODE = "api_log_mode"
LOG_OFF = "off"
LOG_SUMMARY = "summary"
LOG_DETAILED = "detailed"
LOG_MODES = [LOG_OFF, LOG_SUMMARY, LOG_DETAILED]
LOG_BODY_MAX_CHARS = 6000  # truncate very large request/response bodies in logs

# Activity pane (logbook) entries for service calls
CONF_ACTIVITY_LOG_MODE = "activity_log_mode"
ACTIVITY_ALL = "all"  # every service call, including ones that changed nothing
ACTIVITY_CHANGES = "changes"  # only calls that wrote something, or failed / were rejected
ACTIVITY_OFF = "off"
ACTIVITY_MODES = [ACTIVITY_ALL, ACTIVITY_CHANGES, ACTIVITY_OFF]

# Telemetry poll interval. Deliberately fixed - not exposed in any UI.
TELEMETRY_SCAN_INTERVAL = 60  # seconds

# Precise energy totals (energy.py)
MAX_SUB_INTERVAL = 300  # seconds: longest span integrated in one step; a longer gap is skipped
ENERGY_SAVE_DELAY = 120  # seconds: how soon after a poll the running totals are written to disk

REQUEST_TIMEOUT = 20  # seconds per HTTP call

# InverterDetailInfoNewone lives under the Senergytec controller.
API_BASE = (
    "https://monitoring.duracellenergy.com/dist/server/api/CodeIgniter/"
    "index.php/Senergytec/web/v2/Inverterapi"
)
API_URL = f"{API_BASE}/InverterDetailInfoNewone"

# The device-shadow (settings/schedule) endpoints live under a *different*
# controller (Aliyuniotapi/iot) with lowercase-first action names, confirmed
# via a real network capture.
SHADOW_API_BASE = (
    "https://monitoring.duracellenergy.com/dist/server/api/CodeIgniter/"
    "index.php/Aliyuniotapi/iot"
)
GET_DEVICE_SHADOW_URL = f"{SHADOW_API_BASE}/getDeviceShadow"
SET_DEVICE_SHADOW_URL = f"{SHADOW_API_BASE}/setDeviceShadow"
GET_DEVICE_SHADOW_STATUS_URL = f"{SHADOW_API_BASE}/getDeviceShadowStatus"

# Settings change far less often than telemetry, so poll the shadow gently.
SHADOW_SCAN_INTERVAL = 300  # seconds
SHADOW_STATUS_POLL_INTERVAL = 2  # seconds between GetDeviceShadowStatus polls
SHADOW_STATUS_TIMEOUT = 30  # seconds to wait for the inverter to ack a write

# Write buffering: changes arriving within WRITE_BUFFER_SECONDS of each other
# are merged into ONE setDeviceShadow call. A steady trickle of writes is still
# flushed after WRITE_BUFFER_MAX_SECONDS so nothing is held back indefinitely.
WRITE_BUFFER_SECONDS = 2.0
WRITE_BUFFER_MAX_SECONDS = 10.0

# Limits for the writable number entities / services.
POWER_MAX = 10000  # W - guessed ceiling; the sample data only reached 6000
POWER_STEP = 50

# "pageFlage" was 7 in every captured GetDeviceShadow/SetDeviceShadow/
# GetDeviceShadowStatus request.
PAGE_FLAGE = 7

# Power registers whose preceding register (hex - 1) must be forced to "0"
# whenever that power register is written, e.g. writing 2179 also requires
# 2178 = "0". Confirmed against the sample GetDeviceShadowResponse.
POWER_REGISTER_ZERO_PAIR: dict[str, str] = {
    "2169": "2168",
    "216D": "216C",
    "2171": "2170",
    "2175": "2174",
    "2179": "2178",
    "217D": "217C",
}

CHARGE_BY_GRID_REGISTER = "2115"


@dataclass(frozen=True)
class ScheduleSlot:
    """One of the three charge/discharge schedule slots."""

    index: int
    freq_register: str
    charge_start_register: str
    charge_end_register: str
    discharge_start_register: str
    discharge_end_register: str
    charge_power_register: str
    charge_end_soc_register: str
    discharge_power_register: str
    discharge_end_soc_register: str


SCHEDULE_SLOTS: tuple[ScheduleSlot, ...] = (
    ScheduleSlot(
        index=1,
        freq_register="2101",
        charge_start_register="2102",
        charge_end_register="2103",
        discharge_start_register="2104",
        discharge_end_register="2105",
        charge_power_register="2169",
        charge_end_soc_register="216A",
        discharge_power_register="216D",
        discharge_end_soc_register="216E",
    ),
    ScheduleSlot(
        index=2,
        freq_register="2106",
        charge_start_register="2107",
        charge_end_register="2108",
        discharge_start_register="2109",
        discharge_end_register="210A",
        charge_power_register="2171",
        charge_end_soc_register="2172",
        discharge_power_register="2175",
        discharge_end_soc_register="2176",
    ),
    ScheduleSlot(
        index=3,
        freq_register="210B",
        charge_start_register="210C",
        charge_end_register="210D",
        discharge_start_register="210E",
        discharge_end_register="210F",
        charge_power_register="2179",
        charge_end_soc_register="217A",
        discharge_power_register="217D",
        discharge_end_soc_register="217E",
    ),
)
