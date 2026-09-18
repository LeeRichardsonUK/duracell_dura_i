"""Constants for the Duracell Energy integration."""
from __future__ import annotations

from dataclasses import dataclass

DOMAIN = "duracell_dura_i"

CONF_AUTHORIZATION = "authorization"
CONF_SIGN = "sign"
CONF_GOODS_ID = "goods_id"
CONF_MEMBER_ID = "member_id"
CONF_SCAN_INTERVAL = "scan_interval"

DEFAULT_SCAN_INTERVAL = 60  # seconds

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
