"""Appliances without a switch, marked by the user and recognised in a simulated house."""

import json
import random
import time
from datetime import date, timedelta

import pytest

from src.appliances import PREFIX, Signature, find_runs, learn_marks, share_runs
from src.config import Config
from src.database import Database
from src.devices import DAY, HISTORY_DAYS, Devices
from src.learning import subtract

T0 = 1_790_000_000
KETTLE, FRIDGE = "Kettle", "Fridge"


def house(seed=1, days=HISTORY_DAYS, end=None, washer=False):
    """(times, watts, {name: [(on, off)]}): a kettle, a fridge, lamps nobody knows of and noise."""
    rnd = random.Random(seed)
    end = end or T0
    start = end - days * DAY
    runs = {KETTLE: [], FRIDGE: [], "lamps": []}
    at = start + 600
    while at < end - 3000:
        long = rnd.randint(780, 1100)
        runs[FRIDGE].append((at, at + long))
        at += long + rnd.randint(1500, 2400)
    for day in range(days):
        for hour in (7, 10, 15, 20):
            on = int(start + day * DAY + (hour + rnd.random()) * 3600)
            runs[KETTLE].append((on, on + rnd.randint(150, 260)))
        for hour in (17, 21):
            on = int(start + day * DAY + (hour + rnd.random()) * 3600)
            runs["lamps"].append((on, on + rnd.randint(2000, 9000)))
    draw = {KETTLE: 2050, FRIDGE: 85, "lamps": 45}
    times, watts, at = [], [], {k: 0 for k in runs}
    for ts in range(start, end, 20):
        w = 210 + rnd.gauss(0, 9)
        for name, line in runs.items():
            while at[name] < len(line) and line[at[name]][1] <= ts:
                at[name] += 1
            if at[name] < len(line) and line[at[name]][0] <= ts:
                w += draw[name]
        if washer and (ts - start) % DAY in range(36000, 41000):
            w += rnd.choice([80, 400, 2000, 150])
        times.append(ts)
        watts.append(round(max(w, 0)))
    return times, watts, runs


def matches(found, true):
    hit = sum(any(abs(on - a) <= 60 and abs((off or b) - b) <= 60 for on, off, *_ in found) for a, b in true)
    wrong = sum(not any(on < b and (off or on) > a for a, b in true) for on, off, *_ in found)
    return hit / len(true), wrong / max(len(found), 1)


def rough(runs, rnd, count):
    """Marks as a hand makes them: a bit off."""
    return [(a + rnd.randint(-40, 40), b + rnd.randint(-40, 40)) for a, b in runs[:count]]


@pytest.mark.parametrize("seed", range(1, 6))
def test_a_kettle_and_a_fridge_are_recognised(seed):
    times, watts, runs = house(seed)
    rnd = random.Random(seed)
    for name, power, least in ((KETTLE, 2050, 0.95), (FRIDGE, 85, 0.8)):
        sign = learn_marks(times, watts, rough(runs[name], rnd, 4))
        assert sign.watts == pytest.approx(power, rel=0.12)
        hit, wrong = matches(find_runs(times, watts, sign), runs[name])
        assert hit >= least and wrong <= 0.1, (name, hit, wrong)


def test_what_can_not_be_recognised_is_refused():
    times, watts, runs = house(3, washer=True)
    start = times[0]
    washer = [(start + d * DAY + 36000, start + d * DAY + 41000) for d in range(1, 4)]
    quiet = [(b + 200, b + 700) for _, b in runs[FRIDGE][5:8]]
    for marks, why in (
        (washer, "goes up and down"),
        (quiet, "doesn't rise"),
        (runs[KETTLE][:1], "at least"),
        ([*runs[KETTLE][:3], runs[FRIDGE][9]], "differs too much"),
        ([(start - 9000, start - 8000), runs[KETTLE][0]], "no readings"),
        ([(start, start + 13 * 3600)] * 2, "too long"),
    ):
        with pytest.raises(ValueError, match=why):
            learn_marks(times, watts, marks)


def test_a_run_that_is_going_on():
    times, watts, runs = house(2)
    on = runs[KETTLE][-1][0]
    sign = learn_marks(times, watts, runs[KETTLE][:3])
    until = next(i for i, ts in enumerate(times) if ts > on + 100)
    last = find_runs(times[:until], watts[:until], sign)[-1]
    assert abs(last[0] - on) <= 40 and last[1] is None
    # Not any longer once it is off, or when it would be on for far too long
    assert find_runs(times, watts, sign)[-1][1] is not None
    forever = [2300 if ts > on else w for ts, w in zip(times, watts, strict=True)]
    assert all(a[0] < on - 60 for a in find_runs(times, forever, sign))


def test_no_run_across_a_gap():
    sign = Signature(1000, 1000, 1000, 5, 50, 300, 600)
    times = [*range(0, 200, 20), *range(3000, 3400, 20)]
    watts = [100] * 5 + [1100] * 10 + [100] * 15
    assert find_runs(times, watts, sign) == []


def test_a_run_goes_to_the_appliance_it_looks_like_most():
    out = share_runs({"a": [(100, 400, 30.0), (900, 1200, 5.0)], "b": [(110, 390, 10.0)]})
    assert out == {"a": [(900, 1200)], "b": [(110, 390)]}


def test_a_late_sensor_leaves_no_spike():
    """The plug tells of its 1500 W ten seconds after the inverter, and twenty before it went off."""
    times = list(range(0, 600, 20))
    watts = [200 + (1500 if 100 <= ts < 400 else 0) for ts in times]
    late = [[(0, 0.0), (110, 1500.0), (381, 0.0)]]
    assert subtract(times, watts, late) == [200] * len(times)
    # Something else that is switched at the same time stays visible
    lamp = [w + (60 if ts >= 100 else 0) for ts, w in zip(times, watts, strict=True)]
    rest = subtract(times, lamp, [[(0, 0.0), (99, 1500.0), (399, 0.0)]])
    assert rest == [260 if ts >= 100 else 200 for ts in times]
    assert subtract(times, watts, []) == watts


class NoSwitches:
    available = True

    async def render_template(self, template):
        return []

    async def get_history(self, entities, start, end):
        return {}


@pytest.fixture
def app(tmp_path):
    times, watts, runs = house(4, end=int(time.time()))
    db = Database(tmp_path / "goodwe.db")
    db.con.executemany(
        "INSERT INTO snapshots (ts, data) VALUES (?, ?)",
        [(ts, json.dumps({"ppv": 0, "pgrid": w, "load_ptotal": w})) for ts, w in zip(times, watts, strict=True)],
    )
    db.con.commit()
    devices = Devices(Config(), NoSwitches(), db, tmp_path)
    devices.true = runs
    yield devices
    db.close()


async def test_add_a_marked_appliance(app):
    marks = [list(r) for r in app.true[KETTLE][:3]]
    shown = await app.mark(marks)
    assert shown["marks_found"] == 3 and len(shown["runs"]) == pytest.approx(len(app.true[KETTLE]), abs=2)
    assert app.database.devices() == []  # only looked at so far
    for body in ({"save": True}, {"save": True, "name": " "}):
        with pytest.raises(ValueError, match="name"):
            await app.mark(marks, **body)
    await app.mark(marks, KETTLE, "Kitchen", save=True)
    kettle = app.database.devices()[0]
    assert kettle["key"].startswith(PREFIX) and kettle["status"] == "approved"
    await app._account()
    for back in (0, 3):
        day = date.today() - timedelta(days=back)
        first = int(time.mktime(day.timetuple()))
        true = sum(max(min(b, first + DAY) - max(a, first), 0) for a, b in app.true[KETTLE]) * 2050 / 3.6e6
        parts = {p["name"]: p for p in app.day_flow(day.isoformat())["devices"]}
        assert parts.get(KETTLE, {"kwh": 0})["kwh"] == pytest.approx(true, abs=0.12)
    flow = app.day_flow((date.today() - timedelta(days=3)).isoformat())
    assert flow["rooms"][0]["name"] == "Kitchen" and flow["devices"][-1]["name"] == "Not known"


async def test_it_lives_beside_the_switched_devices(app):
    await app.mark([list(r) for r in app.true[FRIDGE][:4]], FRIDGE, save=True)
    key = app.database.devices()[0]["key"]
    app.set_learning(True)
    await app._learn()  # looks again without tripping over it
    app._follow_lights()
    view = await app.view()
    fridge = view["devices"][0]
    assert fridge["key"] == key and (fridge["now"] == 0 or fridge["now"] == pytest.approx(85, rel=0.12))
    json.dumps(view)
    app.decide(key, {"name": "Freezer", "area": "Shed", "watts": 500, "sensor": "sensor.x"})
    changed = app.database.devices()[0]
    assert (changed["name"], changed["area"], changed["sensor"], changed["manual_w"]) == ("Freezer", "Shed", "", None)
    app.decide(key, {"status": "ignored"})
    app.decide(key, {"status": "suggested"})
    assert app.database.devices()[0]["status"] == "approved"
    app.database.wipe()
    assert app.database.signatures() == {}


async def test_the_graph_to_mark_in(app):
    await app.mark([list(r) for r in app.true[KETTLE][:3]], KETTLE, save=True)
    day = date.today() - timedelta(days=2)
    graph = await app.power_of_day(day.isoformat())
    assert len(graph["points"]) == pytest.approx(DAY / 20, abs=2) and graph["points"][0][0] >= graph["start"]
    assert graph["runs"] and all(r["name"] == KETTLE for r in graph["runs"])


async def test_wrong_marks(app):
    now = int(time.time())
    for marks, why in (
        ([], "at least"),
        (["x"], "Mark the runs"),
        ([[now - 40 * DAY, now - 40 * DAY + 300]] * 2, "last 10"),
    ):
        with pytest.raises(ValueError, match=why):
            await app.mark(marks)
