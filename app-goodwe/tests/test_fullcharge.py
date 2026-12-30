"""The full charge from the grid, zero export going off, and the control by price, on the simulated
inverter: also when a write gets lost, and when the app is restarted halfway."""

import asyncio
import json
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from goodwe import InverterError
from goodwe.protocol import ProtocolResponse
from goodwe.sensor import EcoModeV1, EcoModeV2

from src import controller as controller_module
from src import fullcharge, inverter
from src.controller import BatteryController
from src.inverter import InverterLink, eco_charge_bytes
from src.prices import Prices, parse_prices
from tools.mock_inverter import ES

NOON = datetime(2026, 12, 30, 12, 0)  # a Wednesday


class Clock:
    """time.time and datetime.now of the code under test, moved by hand."""

    def __init__(self):
        self.offset = NOON.timestamp() - time.time()

    def time(self):
        return REAL() + self.offset

    def move(self, seconds):
        self.offset += seconds


REAL = time.time


@pytest.fixture
def clock(monkeypatch):
    c = Clock()

    class Moved(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(c.time(), tz)

    class Today(fullcharge.date):
        @classmethod
        def today(cls):
            return datetime.fromtimestamp(c.time()).date()

    monkeypatch.setattr(time, "time", c.time)
    for module in (fullcharge, controller_module):
        monkeypatch.setattr(module, "datetime", Moved)
        monkeypatch.setattr(module, "date", Today)
    monkeypatch.setattr(inverter, "WRITE_SETTLE", 0)
    monkeypatch.setattr(inverter, "REQUEST_SPACING", 0)

    async def no_wait(self, factory, settle=0):
        async with self.lock:
            return await factory()

    monkeypatch.setattr(InverterLink, "_request", no_wait)
    return c


class Events:
    def __init__(self):
        self.items, self.listeners = [], []

    def emit(self, kind, message, level="info", **data):
        self.items.append((kind, message))

    def kinds(self):
        return [k for k, _ in self.items]


class NoForecast:
    configured = False

    def hourly(self, day=None):
        return []

    def hour_kwh(self):
        return 0.0

    def summary(self):
        return {}

    async def fetch(self):
        return None


async def build(tmp_path, es=None, **control):
    if control:
        (tmp_path / "control.json").write_text(json.dumps({"defaults_version": 1, **control}))
    events = Events()
    config = SimpleNamespace(inverter_host="x", poll_seconds=20, miners=[])
    link = InverterLink(config, events)
    link.inverter = es or ES()
    link.inverter.settings["capacity"] = 100
    c = BatteryController(link, NoForecast(), events, tmp_path)
    await c._settings_check()
    c.settings.battery_capacity_kwh = 5.0
    feed(c)
    return c, link.inverter, events


def feed(c, **data):
    """One reading of the inverter."""
    base = {
        "battery_soc": 20,
        "pbattery1": 0,
        "pgrid": 300,
        "ppv": 0,
        "load_ptotal": 300,
        "battery_temperature": 20,
        "error_codes": 0,
    }
    c.link.data = {**base, **data}
    c.link.data_at = time.monotonic()
    c.link.online = True
    for listener in c.link.listeners:
        listener(c.link.data)


@pytest.mark.parametrize("v2", [True, False])
def test_the_schedule_is_for_today_only_and_ends(v2):
    raw = eco_charge_bytes(v2, NOON.replace(hour=17, minute=30), 28, 100)
    slot = (EcoModeV2 if v2 else EcoModeV1)("e", 0, "").read_value(ProtocolResponse(raw, None))
    assert (slot.start_h, slot.start_m, slot.end_h, slot.end_m) == (0, 0, 17, 30)
    assert slot.power == -28 and slot.soc == 100 and str(slot).endswith("On")
    assert slot.days == "Wed"
    sunday = eco_charge_bytes(v2, NOON + timedelta(days=4), 28, 100)
    assert (EcoModeV2 if v2 else EcoModeV1)("e", 0, "").read_value(ProtocolResponse(sunday, None)).days == "Sun"


async def test_a_charge_to_full_and_back_to_general(tmp_path, clock):
    c, es, events = await build(tmp_path)
    await c.full.start("hand")
    assert es.settings["work_mode"] == 3 and c.full.running["percent"] == 28
    assert c.link.settings["eco_mode_1"].endswith("on")
    clock.move(3600)
    feed(c, battery_soc=40, pbattery1=1000, pgrid=1300)
    await c.full.step()
    await c.tick()  # the controller leaves the mode and the DoD alone meanwhile
    assert es.settings["work_mode"] == 3 and "work_mode_not_general" not in events.kinds()
    clock.move(3 * 3600)
    feed(c, battery_soc=100, pbattery1=20)
    await c.full.step()
    assert c.full.running
    clock.move(1801)
    feed(c, battery_soc=100, pbattery1=0)
    await c.full.step()
    assert c.full.running is None and es.settings["work_mode"] == 0
    assert c.full.last_full == "2026-12-30" and events.kinds()[-1] == "full_charge_done"
    assert c.full._why_not_now().startswith("not needed until 2027-01-13")


async def test_a_lost_write_is_sent_again_and_a_dead_one_gives_up(tmp_path, clock):
    es = ES()
    real, lost = es._read_from_socket, [2]

    async def flaky(command):
        if isinstance(command, tuple) and lost[0]:
            lost[0] -= 1
            return None  # answered, and not kept
        return await real(command)

    es._read_from_socket = flaky
    c, _, events = await build(tmp_path, es)
    await c.full.start("hand")
    assert c.full.running and es.settings["work_mode"] == 3
    await c.full.stop()
    lost[0] = 99
    with pytest.raises(InverterError):
        await c.full.start("hand")
    assert c.full.running is None and es.settings["work_mode"] == 0
    assert c.full.failures == 1 and events.kinds()[-1] == "full_charge_stopped"


async def test_it_keeps_trying_to_get_back_to_general(tmp_path, clock):
    c, es, events = await build(tmp_path)
    await c.full.start("hand")
    real = es.set_operation_mode

    async def refuse(mode, *a):
        raise InverterError("no answer")

    es.set_operation_mode = refuse
    await c.full.stop()
    await c.full.step()
    assert c.full.running and c.full.view()["ending"] and es.settings["work_mode"] == 3
    assert events.kinds().count("inverter_write_failed") == 1
    es.set_operation_mode = real
    await c.full.step()
    assert c.full.running is None and es.settings["work_mode"] == 0


async def test_stop_and_the_background_check_do_not_both_end_it(tmp_path, clock):
    c, es, events = await build(tmp_path)
    await c.full.start("hand")
    real, modes = es.set_operation_mode, []

    async def slow(mode, *a):
        modes.append(int(mode))
        await asyncio.sleep(0.05)
        await real(mode)

    es.set_operation_mode = slow
    await asyncio.gather(c.full.stop(), c.full.step(), c.full.step())
    assert modes == [0] and events.kinds().count("full_charge_stopped") == 1
    assert "stopped by hand" in c.full.result


async def test_after_a_restart_it_goes_on_watching(tmp_path, clock):
    c, es, _ = await build(tmp_path)
    await c.full.start("hand")
    c2, _, _ = await build(tmp_path, es)
    assert c2.full.running
    clock.move(9 * 3600)
    feed(c2, battery_soc=80, pbattery1=900)
    await c2.full.step()
    assert c2.full.running is None and es.settings["work_mode"] == 0


@pytest.mark.parametrize(
    ("data", "wait", "why"),
    [
        ({"pgrid": 6000, "pbattery1": 900}, 181, "too much from the grid"),
        ({"battery_temperature": 47, "pbattery1": 900}, 0, "47 °C"),
        ({"error_codes": 64, "pbattery1": 900}, 0, "fault"),
        ({"pbattery1": 0}, 181, "isn't charging"),
    ],
)
async def test_what_ends_it_early(tmp_path, clock, data, wait, why):
    c, es, _ = await build(tmp_path)
    await c.full.start("hand")
    clock.move(1000)
    feed(c, **data)
    await c.full.step()
    if wait:
        assert c.full.running
        clock.move(wait)
        feed(c, **data)
        await c.full.step()
    assert c.full.running is None and es.settings["work_mode"] == 0 and why in c.full.result


async def test_it_does_not_start_when_it_should_not(tmp_path, clock):
    c, es, _ = await build(tmp_path)
    for data, why in (
        ({"pgrid": 4500}, "too much"),
        ({"battery_temperature": 2}, "2 °C"),
        ({"battery_soc": 100}, "full"),
        ({"error_codes": 8}, "fault"),
    ):
        feed(c, **data)
        with pytest.raises(ValueError, match=why):
            await c.full.start("hand")
    clock.move(9 * 3600)  # 21:00
    feed(c)
    with pytest.raises(ValueError, match="left of today"):
        await c.full.start("hand")
    assert es.settings["work_mode"] == 0


async def test_another_schedule_of_your_own_is_left_alone(tmp_path, clock):
    c, es, _ = await build(tmp_path)
    es.eco[47553] = eco_charge_bytes(True, NOON.replace(hour=6), 50, 100)
    with pytest.raises(InverterError, match="schedule 2"):
        await c.full.start("hand")


async def test_by_itself_only_when_due_and_the_sun_does_not(tmp_path, clock):
    c, _, _ = await build(tmp_path)
    await c.full.step()
    assert not c.full.running  # off by default
    c.settings.full_charge = True
    c.full.last_full = "2026-12-20"
    await c.full.step()
    assert "2027-01-03" in c.full.waiting and not c.full.running
    c.full.last_full = "2026-12-01"
    c.sun_fills_battery = lambda: True
    await c.full.step()
    assert "sun" in c.full.waiting
    c.sun_fills_battery = lambda: False
    clock.move(-2 * 3600)
    await c.full.step()
    assert "11:00" in c.full.waiting
    clock.move(2 * 3600)
    feed(c)
    await c.full.step()
    assert c.full.running["by"] == "schedule"
    await c.full.stop()
    assert "again after" in c.full._why_not_now()  # stopped by hand: not again today


# ----------------------------------------------------------------------
# Zero export going off, and by price
# ----------------------------------------------------------------------
async def test_switching_zero_export_off_gives_back_the_old_limit(tmp_path, clock):
    c, es, events = await build(tmp_path, zero_export=False, auto_hold=False)
    assert es.settings["grid_export_limit"] == 6000
    c.update({"zero_export": True})
    await c.tick()
    await c.tick()
    assert es.settings["grid_export_limit"] == 0 and c.settings.export_applied
    c.update({"zero_export": False})
    await c.tick()
    assert es.settings["grid_export_limit"] == 6000 and not c.settings.export_applied
    assert "export_released" in events.kinds()


async def test_a_limit_from_an_older_version_is_switched_off(tmp_path, clock):
    es = ES()
    es.settings["grid_export_limit"] = 0
    c, _, _ = await build(tmp_path, es, zero_export=True, auto_hold=False)
    assert c.settings.export_applied
    c.update({"zero_export": False})
    await c.tick()
    assert es.settings["grid_export"] == 0


async def test_a_limit_the_app_did_not_set_is_left_alone(tmp_path, clock):
    es = ES()
    es.settings["grid_export_limit"] = 0
    c, _, _ = await build(tmp_path, es, zero_export=False, auto_hold=False)
    await c.tick()
    assert (es.settings["grid_export_limit"], es.settings["grid_export"]) == (0, 1)


async def test_by_price(tmp_path, clock):
    c, es, _ = await build(tmp_path, zero_export=True, auto_hold=True, by_price=True)
    assert c.zero_export and not c.price_control  # no contract: as it was set
    one = {"start": "2026-01-01", "electricity_normal": 0.30, "return_normal": 0.08, "return_cost": 0.06}
    c.prices = Prices(parse_prices([one]))
    assert c.price_control and not c.zero_export
    await c.tick()
    assert es.settings["dod"] == 80 and "waiting earns nothing" in c.decision["text"]
    c.prices = Prices(parse_prices([{**one, "return_cost": 0.10}]))
    assert c.zero_export  # feeding back costs money
    # Cheap at noon, dear from 17:00: worth waiting for
    c.prices = Prices(parse_prices([{**one, "electricity_low": 0.20, "low_from": 7, "low_to": 17}]))
    await c.tick()
    assert es.settings["dod"] == 0 and c.held
    c.settings.hold_min_gain = 0.15
    await c.tick()
    assert es.settings["dod"] == 80
