"""Tests for buffered writes + the deferred set_schedule_slot service.

Home Assistant is not installed here, so the handful of HA APIs the integration
touches are replaced with minimal stand-ins; the integration code itself is real.
Run from the repository root:  python3 tests/test_deferred.py
(set INTEGRATION_DIR to point at a different copy of the integration folder)
"""
import asyncio, datetime, importlib, os, sys, time, types

PKG_DIR = os.environ.get("INTEGRATION_DIR") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "duracell_dura_i"
)

# ----------------------------------------------------------------------------- HA stand-ins
def mod(name, **attrs):
    m = types.ModuleType(name); m.__dict__.update(attrs); sys.modules[name] = m; return m

class HomeAssistantError(Exception): ...
class ServiceValidationError(HomeAssistantError): ...
class UpdateFailed(Exception): ...
class Invalid(Exception): ...

class Bus:
    def __init__(s): s.events = []
    def async_fire(s, event_type, data=None, origin=None, context=None): s.events.append((event_type, data, context))

class Services:
    def __init__(s): s.h = {}
    def async_register(s, domain, name, fn, schema=None, supports_response=None): s.h[name] = fn

class FakeHass:
    def __init__(s): s.bus, s.data, s.services = Bus(), {}, Services()
    def async_create_background_task(s, coro, name=None): return asyncio.ensure_future(coro)

class FakeCoordinator:
    def __init__(s, hass, logger, *, config_entry=None, name=None, update_interval=None):
        s.hass, s.config_entry, s.data, s.listener_calls = hass, config_entry, None, 0
    def async_update_listeners(s): s.listener_calls += 1
    def async_set_updated_data(s, d): s.data = d; s.listener_calls += 1
    def __class_getitem__(cls, i): return cls

ANCHOR = "binary_sensor.duracell_dura_i_inverter_on_line"
class Registry:
    anchor = ANCHOR
    def async_get_entity_id(s, domain, platform, uid):
        return s.anchor if (domain, platform, uid) == ("binary_sensor", "duracell_dura_i", "duracell_inverter_online") else None
REGISTRY = Registry()

class _Marker:
    def __init__(s, k, default=None): s.k = k
    def __hash__(s): return hash(s.k)
    def __eq__(s, o): return getattr(o, "k", o) == s.k

mod("homeassistant")
mod("homeassistant.core", CALLBACK_TYPE=object, HomeAssistant=FakeHass, callback=lambda f: f, Context=object,
    ServiceCall=object, SupportsResponse=types.SimpleNamespace(OPTIONAL="optional"))
mod("homeassistant.config_entries", ConfigEntry=object)
mod("homeassistant.exceptions", HomeAssistantError=HomeAssistantError, ServiceValidationError=ServiceValidationError)
helpers = mod("homeassistant.helpers")
helpers.event = mod("homeassistant.helpers.event",
                    async_call_later=lambda hass, delay, action: asyncio.get_running_loop().call_later(delay, action, None).cancel)
helpers.update_coordinator = mod("homeassistant.helpers.update_coordinator", DataUpdateCoordinator=FakeCoordinator, UpdateFailed=UpdateFailed)
helpers.aiohttp_client = mod("homeassistant.helpers.aiohttp_client", async_get_clientsession=lambda hass: None)
helpers.entity_registry = mod("homeassistant.helpers.entity_registry", async_get=lambda hass: REGISTRY)
helpers.config_validation = mod("homeassistant.helpers.config_validation", string=str, boolean=bool,
                                time=lambda v: datetime.time.fromisoformat(v) if isinstance(v, str) else v)
mod("voluptuous", Schema=lambda d: d, Optional=_Marker, Required=_Marker, All=lambda *a: a, Coerce=lambda t: t,
    Range=lambda **k: k, In=lambda l: l, Invalid=Invalid)

pkg = types.ModuleType("custom_components"); pkg.__path__ = []; sys.modules["custom_components"] = pkg
sub = types.ModuleType("custom_components.duracell_dura_i"); sub.__path__ = [PKG_DIR]; sys.modules[sub.__name__] = sub
shadow = importlib.import_module("custom_components.duracell_dura_i.shadow")
services = importlib.import_module("custom_components.duracell_dura_i.services")
DuracellApiError = importlib.import_module("custom_components.duracell_dura_i.api").DuracellApiError

# fast timing
shadow.WRITE_BUFFER_SECONDS = 0.10
shadow.WRITE_BUFFER_MAX_SECONDS = 0.40
shadow.SHADOW_STATUS_POLL_INTERVAL = 0.01
shadow.SHADOW_STATUS_TIMEOUT = 1.0

# ----------------------------------------------------------------------------- fake inverter
BASE = {"2115": "0",
        # slot 3: charge window currently open all day, 3000 W to 100%
        "210B": "0", "210C": "0", "210D": "5947", "210E": "0", "210F": "0",
        "2178": "0", "2179": "3000", "217A": "60", "217C": "0", "217D": "6000", "217E": "60",
        "2102": "5918", "2103": "1310"}

class Inverter:
    def __init__(s, base=None, set_delay=0.05, polls_before_done=2, fail=False):
        s.regs = dict(base or BASE); s.set_calls, s.get_calls = [], 0
        s.set_delay, s.polls_before_done, s.fail, s._polls = set_delay, polls_before_done, fail, 0
    def log(s, *a): pass
    async def async_get_shadow(s): s.get_calls += 1; await asyncio.sleep(0.005); return dict(s.regs)
    async def async_set_shadow(s, registers):
        await asyncio.sleep(s.set_delay)
        if s.fail: raise DuracellApiError("boom")
        s.set_calls.append(dict(registers)); s._last = dict(registers); s._polls = 0
    async def async_get_shadow_status(s, registers):
        s._polls += 1
        if s._polls > s.polls_before_done: s.regs.update(s._last); return True
        return False

async def make(options=None, base=None, **inv_kw):
    hass = FakeHass(); inv = Inverter(base, **inv_kw)
    entry = types.SimpleNamespace(options=options or {}, entry_id="E1")
    coord = shadow.DuracellShadowCoordinator(hass, entry, inv)
    coord.data = await inv.async_get_shadow(); inv.get_calls = 0
    telemetry = types.SimpleNamespace(data={"SOC": "50"})
    hass.data["duracell_dura_i"] = {"E1": {"data": telemetry, "shadow": coord, "entry": entry}}
    services.async_register_services(hass)
    return hass, inv, coord, entry, telemetry

T = datetime.time
call = lambda data, ctx="CTX": types.SimpleNamespace(data=data, context=ctx)
def start(power=3000, soc=100, **kw):
    d = {"slot": 3, "frequency": "everyday", "charge_start": T(0, 0), "charge_end": T(23, 59),
         "charge_power": power, "charge_end_soc": soc, "charge_by_grid": True, "ignore_hold_charge": True}
    d.update(kw); return d
def stop(**kw):
    d = {"slot": 3, "charge_start": T(0, 0), "charge_end": T(0, 0), "ignore_hold_charge": True}
    d.update(kw); return d

def check(label, cond):
    print(("PASS  " if cond else "FAIL  ") + label)
    if not cond: check.failed = True
check.failed = False
msgs = lambda hass: [e[1]["message"] for e in hass.bus.events]

async def main():
    # ============================================================ buffer / queue
    hass, inv, c, entry, tel = await make()
    r = c.async_queue_write({"2102": "1000"})
    check("queue reports what it accepted", r == {"2102": "1000"})
    check("optimistic value visible at once", c.get_value("2102") == "1000")
    c.async_queue_write({"2103": "2000"}); c.async_queue_write({"2179": "4000"})
    check("nothing sent while buffering", inv.set_calls == [])
    await asyncio.sleep(0.6)
    check("burst became exactly ONE setDeviceShadow call", len(inv.set_calls) == 1)
    check("all changes in it, power register's zero pair added", {"2102", "2103", "2179"} <= set(inv.set_calls[0]) and inv.set_calls[0].get("2178") == "0")
    check("after confirm: data updated, overlay cleared", c.data["2102"] == "1000" and not c._inflight and not c._pending)

    hass, inv, c, entry, tel = await make()
    check("unchanged value -> {} and nothing queued", c.async_queue_write({"2102": "5918"}) == {} and not c._pending)
    c.async_queue_write({"2102": "1"})
    check("reverting inside the window -> {} (cancels the earlier change)", c.async_queue_write({"2102": "5918"}) == {} and not c._pending)
    c.async_queue_write({"2103": "7"})
    check("same value already queued still counts as queued", c.async_queue_write({"2103": "7"}) == {"2103": "7"})
    await asyncio.sleep(0.5)
    check("only the one real change was sent", inv.set_calls == [{"2103": "7"}])

    hass, inv, c, entry, tel = await make(polls_before_done=8)
    c.async_queue_write({"2102": "1000"}); await asyncio.sleep(0.17)
    check("first batch in flight", c._inflight == {"2102": "1000"})
    c.async_queue_write({"2103": "2222"})
    check("in-flight + new value both visible", c.get_value("2102") == "1000" and c.get_value("2103") == "2222")
    await asyncio.sleep(0.8)
    check("write during in-flight goes out as its own batch", len(inv.set_calls) == 2 and inv.set_calls[1] == {"2103": "2222"})

    hass, inv, c, entry, tel = await make()
    for i in range(8): c.async_queue_write({"2102": str(100 + i)}); await asyncio.sleep(0.06)
    check("a steady trickle is still flushed by the max delay", len(inv.set_calls) >= 1)
    await asyncio.sleep(0.6)

    hass, inv, c, entry, tel = await make()
    res = await c.async_write_now({"2102": "5918"}, force=True)
    check("write_now(force) sends an unchanged value, returns what it sent", res == {"2102": "5918"} and len(inv.set_calls) == 1)
    check("write_now returns {} when nothing needed sending", await c.async_write_now({"2102": "5918"}) == {})

    hass, inv, c, entry, tel = await make(); c.async_queue_write({"2102": "1"}); c.async_cancel_buffer(); await asyncio.sleep(0.3)
    check("unload cancels the timer and drops the buffer", inv.set_calls == [] and not c._pending)

    # ---- failure: values revert and the user is told (the calls that queued it already returned)
    hass, inv, c, entry, tel = await make(fail=True)
    c.async_queue_write({"2102": "1000"})
    check("optimistic before failure", c.get_value("2102") == "1000")
    await asyncio.sleep(0.6)
    check("failed write reverts the displayed value", c.get_value("2102") == "5918" and not c._inflight)
    fails = [m for m in msgs(hass) if "FAILED" in m]
    check("failure is reported to the Activity pane", len(fails) == 1 and "2102=1000" in fails[0] and "boom" in fails[0])
    check("...attached to the inverter entity", hass.bus.events[-1][1].get("entity_id") == ANCHOR)
    hass, inv, c, entry, tel = await make(options={"activity_log_mode": "off"}, fail=True)
    c.async_queue_write({"2102": "1000"}); await asyncio.sleep(0.6)
    check("...but not when the Activity option is off", hass.bus.events == [])

    # ============================================================ set_schedule_slot
    hass, inv, c, entry, tel = await make(set_delay=0.15)
    sched = hass.services.h["set_schedule_slot"]
    t0 = time.monotonic(); r = await sched(call(start(power=4000))); dt = time.monotonic() - t0
    check("service returns at once, before anything is sent", dt < 0.04 and inv.set_calls == [])
    check("response lists what was queued", r["changed"] is True and r["queued_registers"] == {"210B": "1", "2179": "4000", "217A": "100", "2115": "1"})
    check("queued values already visible on the entities", c.get_value("2179") == "4000")
    await asyncio.sleep(0.9)
    check("then sent exactly once, after the delay", len(inv.set_calls) == 1 and inv.set_calls[0]["2179"] == "4000" and inv.set_calls[0]["2178"] == "0")
    check("window unchanged so not rewritten", "210D" not in inv.set_calls[0] and "210C" not in inv.set_calls[0])

    # --- THE CASE: Predbat switching discharge -> charge = stop then start
    hass, inv, c, entry, tel = await make(set_delay=0.15)
    sched = hass.services.h["set_schedule_slot"]
    t0 = time.monotonic()
    await sched(call(stop())); await sched(call(start(power=4000)))
    dt = time.monotonic() - t0
    check("stop + start both return immediately (no write cycle between them)", dt < 0.05)
    check("nothing sent yet", inv.set_calls == [])
    await asyncio.sleep(1.0)
    check("stop then start became ONE inverter write", len(inv.set_calls) == 1)
    check("the window never flapped: only the real change (power/SOC/frequency) went out",
          "210D" not in inv.set_calls[0] and "210C" not in inv.set_calls[0] and inv.set_calls[0]["2179"] == "4000")

    base_idle = dict(BASE, **{"210D": "0", "2179": "6000"})          # window currently empty
    hass, inv, c, entry, tel = await make(base=base_idle, set_delay=0.15)
    sched = hass.services.h["set_schedule_slot"]
    await sched(call(stop())); await sched(call(start()))
    await asyncio.sleep(1.0)
    check("from an idle slot: stop (no-op) + start -> one write opening the window", len(inv.set_calls) == 1 and inv.set_calls[0]["210D"] == "5947")

    hass, inv, c, entry, tel = await make(set_delay=0.05)
    sched = hass.services.h["set_schedule_slot"]
    await sched(call(stop())); await asyncio.sleep(0.6)
    check("a lone stop is sent after the delay", len(inv.set_calls) == 1 and inv.set_calls[0] == {"210D": "0"})

    # --- idempotent
    hass, inv, c, entry, tel = await make()
    sched = hass.services.h["set_schedule_slot"]
    await sched(call(start())); await asyncio.sleep(0.6); n = len(inv.set_calls); hass.bus.events.clear()
    r = await sched(call(start())); await asyncio.sleep(0.4)
    check("repeating the same call sends nothing", len(inv.set_calls) == n and r["changed"] is False and r["queued_registers"] == {})
    check("...and says so", msgs(hass)[-1].endswith("no change needed (already set)"))

    # --- hold charge
    hass, inv, c, entry, tel = await make()
    sched = hass.services.h["set_schedule_slot"]
    r = await sched(call({"slot": 3, "charge_power": 3000, "charge_end_soc": 40, "ignore_hold_charge": True}))
    check("hold charge (40 < SOC 50): nothing queued", r["queued_registers"] == {} and r["changed"] is False and c._pending == {})
    check("...recorded as ignored with the SOC comparison", msgs(hass)[-1].endswith("hold charge ignored (end SOC 40% is below the battery's 50%)"))
    hass.bus.events.clear()
    r = await sched(call(start(soc=40)))
    check("hold + other fields: the rest is still queued", set(r["queued_registers"]) == {"210B"} and set(r["ignored_fields"]) >= {"charge_end_soc", "charge_by_grid"})
    check("...and says so", msgs(hass)[-1].endswith("other fields queued"))
    tel.data["SOC"] = "40"; hass.bus.events.clear()
    r = await sched(call(start(soc=40)))
    check("once the battery has fallen to the target the same call is queued", "217A" in r["queued_registers"] and r["ignored_fields"] == [])

    # --- Activity messages
    hass, inv, c, entry, tel = await make()
    sched = hass.services.h["set_schedule_slot"]
    await sched(call(start(), "CTX9"))
    ev_type, ev, ctx = hass.bus.events[-1]
    check("Activity entry for the call, attached to the inverter entity, with the caller's context",
          ev_type == "logbook_entry" and ev["entity_id"] == ANCHOR and ev["domain"] == "duracell_dura_i" and ctx == "CTX9")
    check("message describes the request and says queued",
          ev["message"] == "set_schedule_slot slot 3: frequency everyday, charge 00:00-23:59, charge power 3000 W, charge end SOC 100%, charge by grid on - queued")
    hass.bus.events.clear()
    try: await sched(call({"slot": 3, "ignore_hold_charge": True})); rej = False
    except ServiceValidationError: rej = True
    check("rejected call is logged and still raises", rej and "rejected: Provide at least one field" in msgs(hass)[-1])

    # --- Activity modes
    hass, inv, c, entry, tel = await make(options={"activity_log_mode": "changes"})
    sched = hass.services.h["set_schedule_slot"]
    await sched(call(start())); n = len(hass.bus.events)
    await asyncio.sleep(0.6); hass.bus.events.clear()
    await sched(call(start()))
    await sched(call({"slot": 3, "charge_power": 3000, "charge_end_soc": 10, "ignore_hold_charge": True}))
    check("'changes' mode: no-ops and ignored holds are not logged", hass.bus.events == [] and n == 1)
    hass, inv, c, entry, tel = await make(options={"activity_log_mode": "off"})
    await hass.services.h["set_schedule_slot"](call(start()))
    check("'off' mode: nothing logged, the call still queues", hass.bus.events == [] and c._pending != {})

    # --- write_registers is still immediate
    hass, inv, c, entry, tel = await make(set_delay=0.05)
    await hass.services.h["set_schedule_slot"](call(start(power=4000)))
    await hass.services.h["write_registers"](call({"registers": {"217E": "70"}}))
    check("write_registers waits for the inverter and carries the queued changes too",
          len(inv.set_calls) == 1 and {"2179", "217E"} <= set(inv.set_calls[0]) and inv.regs["217E"] == "70")
    check("...and is logged as applied", msgs(hass)[-1].endswith("- applied"))
    hass, inv, c, entry, tel = await make(fail=True)
    try: await hass.services.h["write_registers"](call({"registers": {"217E": "70"}})); err = False
    except HomeAssistantError: err = True
    check("write_registers still raises when the write fails", err and " - FAILED: " in msgs(hass)[-1])

    print("\nRESULT:", "FAILURES" if check.failed else "all deferred-write tests passed")
    return 1 if check.failed else 0
sys.exit(asyncio.run(main()))
