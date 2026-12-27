"""Tests for the precise energy totals (energy.py) and their sensors.

Home Assistant is not installed here, so the few HA APIs the integration touches are
replaced with minimal stand-ins; the integration code itself is real.
Run from the repository root:  python3 tests/test_energy.py
"""
import asyncio, datetime, enum, importlib, importlib.util, json, os, sys, types
from zoneinfo import ZoneInfo

PKG_DIR = os.environ.get("INTEGRATION_DIR") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "duracell_dura_i")
UTC, LOCAL = datetime.timezone.utc, ZoneInfo("Europe/London")

def mod(name, **attrs):
    m = types.ModuleType(name); m.__dict__.update(attrs); sys.modules[name] = m; return m

class HomeAssistantError(Exception): ...
class ServiceValidationError(HomeAssistantError): ...
class ConfigEntryNotReady(Exception): ...
class UpdateFailed(Exception): ...

NOW = {"t": datetime.datetime(2026, 12, 10, 12, 0, 0, tzinfo=UTC)}

class FakeHass:
    def __init__(s):
        s.data, s.session = {}, None
        s.bus = types.SimpleNamespace(async_fire=lambda *a, **k: None)
        s.services = types.SimpleNamespace(async_register=lambda *a, **k: None)
        s.states = types.SimpleNamespace(get=lambda eid: None)
        s.config_entries = types.SimpleNamespace(
            async_forward_entry_setups=_noop, async_unload_platforms=_true, async_reload=_noop, async_entries=lambda d: [])
    def async_create_background_task(s, coro, name=None): return asyncio.ensure_future(coro)
async def _noop(*a, **k): return None
async def _true(*a, **k): return True

class FakeCoordinator:
    last_exception = None
    def __init__(s, hass, logger, *, config_entry=None, name=None, update_interval=None):
        s.hass, s.config_entry, s.data, s.last_update_success = hass, config_entry, None, True
    def async_update_listeners(s): ...
    def async_set_updated_data(s, d): s.data = d
    async def async_refresh(s):
        try: s.data = await s._async_update_data(); s.last_update_success = True
        except UpdateFailed as e: s.last_update_success, s.last_exception = False, e
    async def async_config_entry_first_refresh(s):
        await s.async_refresh()
        if not s.last_update_success: raise ConfigEntryNotReady
    def __class_getitem__(cls, i): return cls
class CoordinatorEntity:
    def __init__(s, coordinator): s.coordinator = coordinator
    def __class_getitem__(cls, i): return cls
class Entity: last_reset = None

class Store:
    DATA, LAST_DELAY = {}, {}
    def __init__(s, hass, version, key): s.key = key
    async def async_load(s): return json.loads(json.dumps(Store.DATA[s.key])) if s.key in Store.DATA else None
    async def async_save(s, data): Store.DATA[s.key] = json.loads(json.dumps(data))   # must be JSON-able, like the real one
    def async_delay_save(s, func, delay=0): json.dumps(func()); Store.LAST_DELAY[s.key] = delay
    async def async_remove(s): Store.DATA.pop(s.key, None)

class Platform(str, enum.Enum):
    SENSOR = "sensor"; BINARY_SENSOR = "binary_sensor"; NUMBER = "number"; TIME = "time"; SELECT = "select"; SWITCH = "switch"
class _Marker:
    def __init__(s, k, default=None): s.k = k
    def __hash__(s): return hash(s.k)
    def __eq__(s, o): return getattr(o, "k", o) == s.k
from dataclasses import dataclass
@dataclass(frozen=True, kw_only=True)
class SensorEntityDescription:
    key: str
    name: str | None = None
    native_unit_of_measurement: str | None = None
    device_class: object = None
    state_class: object = None

mod("homeassistant")
mod("homeassistant.core", CALLBACK_TYPE=object, HomeAssistant=FakeHass, callback=lambda f: f, Context=object,
    ServiceCall=object, SupportsResponse=types.SimpleNamespace(OPTIONAL="optional"))
mod("homeassistant.config_entries", ConfigEntry=object)
mod("homeassistant.const", Platform=Platform, PERCENTAGE="%", SIGNAL_STRENGTH_DECIBELS="dBm",
    UnitOfElectricPotential=types.SimpleNamespace(VOLT="V"), UnitOfEnergy=types.SimpleNamespace(KILO_WATT_HOUR="kWh"),
    UnitOfPower=types.SimpleNamespace(WATT="W"), UnitOfTemperature=types.SimpleNamespace(CELSIUS="°C"))
mod("homeassistant.exceptions", HomeAssistantError=HomeAssistantError, ServiceValidationError=ServiceValidationError)
util = mod("homeassistant.util")
util.dt = mod("homeassistant.util.dt", utcnow=lambda: NOW["t"], as_local=lambda d: d.astimezone(LOCAL),
              start_of_local_day=lambda d: datetime.datetime.combine(d, datetime.time.min, tzinfo=LOCAL))
helpers = mod("homeassistant.helpers")
helpers.event = mod("homeassistant.helpers.event", async_call_later=lambda h, d, a: (lambda: None))
helpers.update_coordinator = mod("homeassistant.helpers.update_coordinator", DataUpdateCoordinator=FakeCoordinator,
                                 UpdateFailed=UpdateFailed, CoordinatorEntity=CoordinatorEntity)
helpers.aiohttp_client = mod("homeassistant.helpers.aiohttp_client", async_get_clientsession=lambda hass: hass.session)
helpers.entity_registry = mod("homeassistant.helpers.entity_registry",
    async_get=lambda hass: types.SimpleNamespace(async_get=lambda e: None, async_get_entity_id=lambda *a: None),
    async_entries_for_config_entry=lambda r, eid: [])
helpers.config_validation = mod("homeassistant.helpers.config_validation", string=str, boolean=bool,
    time=lambda v: v, config_entry_only_config_schema=lambda d: {"schema": d})
helpers.issue_registry = mod("homeassistant.helpers.issue_registry", IssueSeverity=types.SimpleNamespace(ERROR="e", WARNING="w"),
    async_create_issue=lambda *a, **k: None, async_delete_issue=lambda *a, **k: None)
helpers.storage = mod("homeassistant.helpers.storage", Store=Store)
helpers.typing = mod("homeassistant.helpers.typing", ConfigType=dict)
helpers.device_registry = mod("homeassistant.helpers.device_registry", DeviceInfo=dict)
helpers.entity_platform = mod("homeassistant.helpers.entity_platform", AddEntitiesCallback=object)
comps = mod("homeassistant.components"); comps.sensor = mod("homeassistant.components.sensor",
    SensorDeviceClass=types.SimpleNamespace(POWER="power", BATTERY="battery", VOLTAGE="voltage", TEMPERATURE="temperature",
                                            ENERGY="energy", SIGNAL_STRENGTH="signal_strength"),
    SensorStateClass=types.SimpleNamespace(MEASUREMENT="measurement", TOTAL="total"),
    SensorEntity=Entity, SensorEntityDescription=SensorEntityDescription)
mod("voluptuous", Schema=lambda d: d, Optional=_Marker, Required=_Marker, All=lambda *a: a, Coerce=lambda t: t,
    Range=lambda **k: k, In=lambda l: l, Invalid=type("Invalid", (Exception,), {}))

pkg = types.ModuleType("custom_components"); pkg.__path__ = []; sys.modules["custom_components"] = pkg
spec = importlib.util.spec_from_file_location("custom_components.duracell_dura_i", f"{PKG_DIR}/__init__.py",
                                              submodule_search_locations=[PKG_DIR])
integ = importlib.util.module_from_spec(spec); sys.modules[spec.name] = integ; spec.loader.exec_module(integ)
energy = importlib.import_module("custom_components.duracell_dura_i.energy")
sensor = importlib.import_module("custom_components.duracell_dura_i.sensor")

def check(label, cond):
    print(("PASS  " if cond else "FAIL  ") + label)
    if not cond: check.failed = True
check.failed = False
near = lambda a, b, tol=1e-9: a is not None and abs(a - b) <= tol

def utc(*a): return datetime.datetime(*a, tzinfo=UTC)
def sample(**kw):
    d = {"ETotal": "100", "TotalDCpower": 3000, "ELTotal": "50", "loadCurrpac": ["0.00"], "EFTotal": "10", "ETTotal": "20",
         "gridCurrpac": ["0.00"], "Etotal_batChrg": "5", "Etotal_batDischrg": "6", "toPbat": "0", "fromPbat": "0"}
    d.update(kw); return d
def new(): Store.DATA.clear(); return energy.PreciseEnergyTracker(FakeHass(), "E1")

async def main():
    T0 = utc(2026, 12, 10, 12, 0, 0)

    # ---------------------------------------------------------------- integration maths
    t = new(); t.async_update(sample(), T0)
    check("first sample: total = the device's integer, daily starts at 0", t.total("solar") == 100.0 and t.daily("solar") == 0.0)
    for k in range(1, 11): t.async_update(sample(), T0 + datetime.timedelta(seconds=60 * k))
    check("constant 3000 W for 10 min adds exactly 0.5 kWh", near(t.total("solar"), 100.5) and near(t.daily("solar"), 0.5))

    t = new(); t.async_update(sample(TotalDCpower=0), T0); t.async_update(sample(TotalDCpower=2000), T0 + datetime.timedelta(seconds=60))
    check("trapezoid: a 0 -> 2000 W ramp over 60 s is the AVERAGE (1000 W) = 0.016667 kWh", near(t.total("solar"), 100 + 1000 * 60 / 3.6e6))

    # ---------------------------------------------------------------- calibration
    t = new(); t.async_update(sample(), T0)
    for k in range(1, 6): t.async_update(sample(), T0 + datetime.timedelta(seconds=60 * k))
    mid = t.total("solar")
    check("integer unchanged -> no snapping, keeps the fraction", 100.2 < mid < 100.3)
    t.async_update(sample(ETotal="101"), T0 + datetime.timedelta(seconds=360))
    check("integer ticks up -> total snaps to exactly 101.0", t.total("solar") == 101.0)
    for k in range(7, 60): t.async_update(sample(ETotal="101"), T0 + datetime.timedelta(seconds=60 * k))
    over = t.total("solar")
    check("(integrated past the next whole kWh without the device ticking)", over > 102.0)
    t.async_update(sample(ETotal="102"), T0 + datetime.timedelta(seconds=60 * 60))
    check("device ticks BEHIND the estimate -> snaps down to 102.0 (the device is authoritative)", t.total("solar") == 102.0)

    # ---------------------------------------------------------------- gaps / missing data
    t = new(); t.async_update(sample(), T0); t.async_update(sample(), T0 + datetime.timedelta(seconds=300))
    check("a 300 s interval (the cap) is still integrated", near(t.total("solar"), 100 + 3000 * 300 / 3.6e6))
    t = new(); t.async_update(sample(), T0); t.async_update(sample(), T0 + datetime.timedelta(seconds=301))
    check("301 s is over the cap: NOT integrated", t.total("solar") == 100.0)
    t = new(); t.async_update(sample(), T0); t.async_update(sample(), T0 + datetime.timedelta(minutes=30))
    t.async_update(sample(), T0 + datetime.timedelta(minutes=31))
    check("after an outage integration resumes with the next normal interval", near(t.total("solar"), 100 + 3000 * 60 / 3.6e6))
    t = new(); t.async_update(sample(), T0)
    t.async_update({k: v for k, v in sample().items() if k != "TotalDCpower"}, T0 + datetime.timedelta(seconds=60))
    t.async_update(sample(), T0 + datetime.timedelta(seconds=120))
    check("missing power reading: that interval AND the next are not bridged", t.total("solar") == 100.0)
    t = new(); t.async_update(sample(TotalDCpower=-50), T0); t.async_update(sample(TotalDCpower=-50), T0 + datetime.timedelta(seconds=60))
    check("negative power is clamped to 0", t.total("solar") == 100.0)
    t = new(); t.async_update(sample(ETotal=None), T0)
    check("no integer reading yet -> no total (not a made-up 0)", t.total("solar") is None and t.daily("solar") is None)

    # ---------------------------------------------------------------- the six pairs, with real telemetry values
    real = {"ETotal": "5527", "ELTotal": "10368.00", "EFTotal": "9010.00", "ETTotal": "2579.00", "Etotal_batChrg": "5875",
            "Etotal_batDischrg": "5094", "TotalDCpower": 1297, "loadCurrpac": ["401.00"], "gridCurrpac": ["-896.00"],
            "fromPbat": "0", "toPbat": "0"}
    t = new(); t.async_update(real, T0); t.async_update(real, T0 + datetime.timedelta(seconds=60))
    k = lambda w: w * 60 / 3.6e6
    check("solar from TotalDCpower", near(t.total("solar"), 5527 + k(1297)))
    check("load from the list-valued loadCurrpac string", near(t.total("load"), 10368 + k(401)))
    check("grid -896 W is EXPORT", near(t.total("export"), 2579 + k(896)) and t.total("import") == 9010.0)
    check("battery idle (fromPbat/toPbat 0) adds nothing", t.total("battery_charge") == 5875.0 and t.total("battery_discharge") == 5094.0)
    imp = dict(real, gridCurrpac=["500.00"], toPbat="2000", fromPbat="0")
    t.async_update(imp, T0 + datetime.timedelta(seconds=120))
    check("positive grid is IMPORT", t.total("import") > 9010.0 and near(t.total("export"), 2579 + k(896) + k((896 + 0) / 2)))
    check("toPbat feeds battery charge", t.total("battery_charge") > 5875.0 and t.total("battery_discharge") == 5094.0)

    # ---------------------------------------------------------------- daily meter at LOCAL midnight
    def run_midnight(label, base, tzname):
        t = new(); steps = [base + datetime.timedelta(seconds=60 * i) for i in range(4)]   # 23:58:30, 23:59:30, 00:00:30, 00:01:30 local
        for ts in steps[:2]: t.async_update(sample(TotalDCpower=3600), ts)
        before_day = t.day_start("solar")
        for ts in steps[2:]: t.async_update(sample(TotalDCpower=3600), ts)
        # 3600 W = 0.06 kWh/min; split at midnight: 0.03 kWh before and 0.03 after
        check(f"{label}: total ran continuously across midnight", near(t.total("solar"), 100 + 0.06 * 3))
        check(f"{label}: the straddling minute is SPLIT at midnight (new day gets 0.03 + 0.06 = 0.09)", near(t.daily("solar"), 0.09))
        check(f"{label}: daily meter's last_reset moved to the new local day", t.day_start("solar") > before_day and t.day_start("solar").hour == 0)
        return t
    run_midnight("winter (GMT)", utc(2026, 12, 10, 23, 58, 30), "gmt")
    t = run_midnight("summer (BST, local midnight = 23:00 UTC)", utc(2026, 7, 1, 22, 58, 30), "bst")
    before = t.daily("solar"); ds = t.day_start("solar")
    t.async_update(sample(TotalDCpower=3600, ETotal="100"), utc(2026, 7, 1, 23, 59, 0))
    t.async_update(sample(TotalDCpower=3600, ETotal="100"), utc(2026, 7, 2, 0, 0, 30))        # UTC midnight = 01:00 BST: NOT a reset
    check("summer: UTC midnight does not reset the daily meter (only local midnight does)", t.day_start("solar") == ds and t.daily("solar") > before)

    t = new(); t.async_update(sample(), utc(2026, 12, 10, 23, 50, 0)); t.async_update(sample(), utc(2026, 12, 11, 0, 20, 0))
    check("gap across midnight: daily restarts from the current total", t.daily("solar") == 0.0 and t.day_start("solar").day == 11)
    t = new(); t.async_update(sample(), T0)
    for i in range(1, 4): t.async_update(sample(), T0 + datetime.timedelta(seconds=60 * i))
    t.async_update(sample(ETotal="99"), T0 + datetime.timedelta(seconds=300))
    check("daily meter is never negative (device total drops below the day's start)", t.daily("solar") == 0.0)

    # ---------------------------------------------------------------- persistence
    t = new(); t.async_update(sample(), T0)
    for i in range(1, 6): t.async_update(sample(), T0 + datetime.timedelta(seconds=60 * i))
    check("running totals are queued for saving shortly after each poll", Store.LAST_DELAY["duracell_dura_i.energy_E1"] == 120)
    await t.async_save(); saved = dict(Store.DATA["duracell_dura_i.energy_E1"]["pairs"]["solar"])
    t2 = energy.PreciseEnergyTracker(FakeHass(), "E1"); await t2.async_load()
    check("save/load round-trips the totals, calibration state and daily baseline",
          t2.total("solar") == t.total("solar") and t2.daily("solar") == t.daily("solar") and t2.day_start("solar") == t.day_start("solar"))
    t2.async_update(sample(), T0 + datetime.timedelta(seconds=360))
    check("restart, integer unchanged: keeps the restored fraction; first sample is not integrated (no previous sample)", near(t2.total("solar"), t.total("solar")))
    t2.async_update(sample(), T0 + datetime.timedelta(seconds=420))
    check("...and integration carries on from the next sample", near(t2.total("solar"), t.total("solar") + 3000 * 60 / 3.6e6))
    t3 = energy.PreciseEnergyTracker(FakeHass(), "E1"); await t3.async_load(); t3.async_update(sample(ETotal="101"), T0 + datetime.timedelta(seconds=360))
    check("restart, integer changed meanwhile: snaps to it", t3.total("solar") == 101.0)
    Store.DATA["duracell_dura_i.energy_E1"] = {"pairs": {"solar": {"value": "garbage"}, "nonsense": {}}}
    t4 = energy.PreciseEnergyTracker(FakeHass(), "E1"); await t4.async_load()
    check("corrupt stored data is ignored, not fatal", t4.total("solar") is None)
    await t.async_remove(); check("remove deletes the stored totals", "duracell_dura_i.energy_E1" not in Store.DATA)

    # ---------------------------------------------------------------- sensors + real setup
    class Resp:
        def __init__(s, st, b): s.status, s._b = st, b
        async def text(s, errors="strict"): return s._b
        def raise_for_status(s):
            if s.status >= 400: raise Exception(str(s.status))
        async def __aenter__(s): return s
        async def __aexit__(s, *a): return False
    class Net:
        ok, reply = True, None
        def post(s, url, headers=None, json=None):
            if url.endswith("InverterDetailInfoNewone"):
                return Resp(200, __import__("json").dumps(s.reply if s.reply is not None else real)) if s.ok else Resp(500, "boom")
            if url.endswith("/getDeviceShadow"): return Resp(200, '[{"2102":"5918"}]')
            return Resp(200, '{"status":true}')
    class Entry:
        entry_id, unique_id = "E1", "G"
        data = {"authorization": "AUTHAUTHAUTH", "sign": "SIGNSIGNSIGN", "goods_id": "GOODS123456", "member_id": "MEMBER123456"}
        options = {}
        def async_on_unload(s, cb): return cb
        def add_update_listener(s, cb): return lambda: None

    Store.DATA.clear(); NOW["t"] = utc(2026, 12, 10, 12, 0, 0)
    net = Net(); hass = FakeHass(); hass.session = net; entry = Entry()
    check("setup_entry succeeds with the tracker loaded first", await integ.async_setup_entry(hass, entry) is True)
    coord = hass.data["duracell_dura_i"]["E1"]["data"]
    added = []; await sensor.async_setup_entry(hass, entry, lambda ents: added.extend(list(ents)))
    precise = [e for e in added if isinstance(e, sensor.PreciseEnergySensor)]
    check("12 new sensors (6 totals + 6 daily), existing sensors untouched", len(precise) == 12 and len(added) == len(sensor.SENSOR_TYPES) + 12)
    ids = {e._attr_unique_id for e in precise}
    check("unique ids", ids == {f"duracell_precise_{k}_{d}" for k in ("solar", "load", "import", "export", "battery_charge", "battery_discharge") for d in ("total", "daily")})
    names = sorted(e._attr_name for e in precise)
    check("names follow the existing 'Total' / 'Today' pattern", "Solar Energy Total Precise" in names and "Solar Energy Today Precise" in names and "Battery Charge Today Precise" in names)
    s_total = next(e for e in precise if e._attr_unique_id == "duracell_precise_solar_total")
    s_daily = next(e for e in precise if e._attr_unique_id == "duracell_precise_solar_daily")
    check("kWh / energy / total / 3 decimal places", s_total._attr_native_unit_of_measurement == "kWh" and s_total._attr_device_class == "energy"
          and s_total._attr_state_class == "total" and s_total._attr_suggested_display_precision == 3)
    check("not a separate sensor: no integral entity exists", not any("integral" in str(getattr(e, "_attr_name", None) or e.entity_description.name).lower() for e in added))
    check("first poll: total equals the device value, daily 0", s_total.native_value == 5527.0 and s_daily.native_value == 0.0)

    NOW["t"] += datetime.timedelta(seconds=60); await coord.async_refresh()
    check("second poll (60 s at 1297 W): 5527.022 kWh, rounded to 3 dp", s_total.native_value == 5527.022 and s_daily.native_value == 0.022)
    check("daily meter has last_reset = local midnight; the running total has none",
          s_daily.last_reset == datetime.datetime(2026, 12, 10, 0, 0, tzinfo=LOCAL) and s_total.last_reset is None)

    net.ok = False; NOW["t"] += datetime.timedelta(seconds=60); await coord.async_refresh()
    check("a failed poll leaves the totals alone", coord.last_update_success is False and s_total.native_value == 5527.022)
    net.ok = True

    coord.energy.async_update = lambda data: 1 / 0
    NOW["t"] += datetime.timedelta(seconds=60); await coord.async_refresh()
    check("a bug in the energy maths can never cost us the telemetry", coord.last_update_success is True and coord.data["ETotal"] == "5527")
    del coord.energy.async_update


    # ---------------------------------------------------------------- "-" readings (seen live at 00:00:57)
    dash = {"data": {"Pac": ["-"], "Vac": ["-"], "Iac": ["-"], "Fac": ["-"], "Pdc": ["-", "-"], "Vdc": ["-", "-"], "Idc": ["-", "-"]},
            "type": "4", "Operatingmode": 0, "Operatingstatus": "0", "Tntc": "-", "TotalDCpower": 0, "EToday": "-", "ETotal": "5527",
            "gridCurrpac": ["-"], "ETDay": "-", "EFDay": "-", "ETTotal": "2579.00", "EFTotal": "9010.00", "loadVac": ["-"],
            "loadCurrpac": ["-"], "ELDay": "-", "ELTotal": "10368.00", "volt": "-", "cur": "-", "fromPbat": "-", "toPbat": "-",
            "SOC": "-", "SOH": "99", "BMS_temp": "-", "Etotal_batChrg": "5875", "Etotal_batDischrg": "5094", "WifiStrength": 42,
            "ESP32Version": {"Version": "026200-10_012002", "SN": "x", "Status": "Online"}}

    def ha_accepts(value):
        """What Home Assistant's SensorEntity.state does with a numeric sensor's value."""
        if isinstance(value, str):
            try: int(value)
            except ValueError: float(value)       # raises ValueError for text such as "-", exactly like the traceback
        return True
    try: ha_accepts("-"); strict = False
    except ValueError: strict = True
    check("(the stand-in for HA's numeric check rejects '-', like the real error)", strict and ha_accepts("52.0") and ha_accepts(None))

    net.reply = dash; coord.energy_before = coord.energy.total("load")
    NOW["t"] += datetime.timedelta(seconds=60); await coord.async_refresh()
    check("a reply full of '-' is a successful poll, not a failure", coord.last_update_success is True and coord.data["SOC"] == "-")
    bad = []
    for e in added:
        try: ha_accepts(e.native_value)
        except ValueError: bad.append(e.entity_description.key if hasattr(e, "entity_description") else e._attr_unique_id)
    check("NO sensor hands Home Assistant a non-numeric value (the reported error)", bad == [])
    v = {e.entity_description.key: e.native_value for e in added if hasattr(e, "entity_description")}
    check("unreported readings are unknown: SOC, grid, load, battery power, temperatures, voltages",
          all(v[k] is None for k in ("battery_charge", "grid_power", "load_power", "battery_output_power", "battery_charge_power",
                                     "battery_discharge_power", "bms_temperature", "inverter_temperature", "panel_voltage", "load_voltage")))
    check("readings that ARE present still come through (numeric strings untouched)",
          v["solar_power"] == 0 and v["wifi_strength"] == -42 and v["battery_health"] == "99" and v["total_solar_energy"] == "5527")
    check("daily device counters sent as '-' are unknown too", v["today_solar_energy"] is None and v["today_import_energy"] is None)
    precise_vals = [e.native_value for e in added if isinstance(e, sensor.PreciseEnergySensor)]
    check("precise energy sensors keep giving numbers through it", all(isinstance(x, float) for x in precise_vals))
    check("...and a '-' power reading does not add energy (no bridging)", coord.energy.total("load") == coord.energy_before)

    svc = importlib.import_module("custom_components.duracell_dura_i.services")
    check("hold-charge logic treats a '-' battery level as unknown (fails open)",
          svc._current_soc(types.SimpleNamespace(data=dash)) is None and not svc.is_hold_charge({"charge_end_soc": 10}, None))

    # NaN/inf are not readings either; numbers and numeric strings are
    check("_reading: text, empty, NaN, inf, bool, None -> None",
          all(sensor._reading(x) is None for x in ("-", "", "n/a", "nan", "inf", float("nan"), True, None, [1])))
    check("_reading: numbers and numeric strings pass through unchanged",
          sensor._reading("52.0") == "52.0" and sensor._reading(0) == 0 and sensor._reading("-3.5") == "-3.5" and sensor._reading(7.25) == 7.25)
    normal = dict(real, SOC="71", WifiStrength=31, SOH="99", BMS_temp="14")
    net.reply = normal; NOW["t"] += datetime.timedelta(seconds=60); await coord.async_refresh()
    v2 = {e.entity_description.key: e.native_value for e in added if hasattr(e, "entity_description")}
    check("normal readings return the moment the service sends them again", v2["battery_charge"] == "71" and v2["wifi_strength"] == -31 and v2["bms_temperature"] == "14")
    net.reply = None

    check("unload saves the totals", await integ.async_unload_entry(hass, entry) is True and "duracell_dura_i.energy_E1" in Store.DATA)
    saved_total = Store.DATA["duracell_dura_i.energy_E1"]["pairs"]["solar"]["value"]
    hass2 = FakeHass(); hass2.session = net; NOW["t"] += datetime.timedelta(seconds=60)
    await integ.async_setup_entry(hass2, entry); c2 = hass2.data["duracell_dura_i"]["E1"]["data"]
    added2 = []; await sensor.async_setup_entry(hass2, entry, lambda ents: added2.extend(list(ents)))
    s2 = next(e for e in added2 if getattr(e, "_attr_unique_id", "") == "duracell_precise_solar_total")
    check("after a restart the total carries on from the saved value (not reset to the integer)", s2.native_value == round(saved_total, 3) and saved_total > 5527.0)
    await integ.async_remove_entry(hass2, entry)
    check("deleting the integration removes the saved totals", "duracell_dura_i.energy_E1" not in Store.DATA)

    print("\nRESULT:", "FAILURES" if check.failed else "all precise-energy tests passed")
    return 1 if check.failed else 0
sys.exit(asyncio.run(main()))
