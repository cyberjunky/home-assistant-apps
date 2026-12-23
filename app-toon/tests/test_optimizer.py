"""The Optimizer, on a simulated house of which the answers are known."""

import json
import math
import time
from datetime import date, datetime, timedelta

import pytest
from aiohttp.test_utils import TestClient, TestServer

from src.config import parse_prices
from src.database import Database
from src.monitor import ToonMonitor
from src.optimizer import Optimizer, compare, fit_days, parse_test
from src.stats import Stats
from src.webui import WebUI
from tests.test_wipe import FakeMqtt, config

KWH = 9.77 * 0.926
LOSS, EXCHANGE, ROOMS, WALLS, FREE = 0.16, 0.6, 2.5, 18.0, 0.35
PER_DEGREE = LOSS * 24 / KWH
HOT_WATER = 0.3
STEP = 300


def usual(at):
    return 21.0 if 7 <= at.hour < 22 else 16.0


def simulate(
    database, days, *, water=66.0, outside=5.0, swing=4.0, changed=None, factor=1.0, night_burns=False, schedule=usual
):
    """A house with rooms, walls and free heat, and a thermostat. Returns the heating gas used. From
    `changed` days ago the gas is multiplied by factor."""
    midnight = datetime.combine(date.today(), datetime.min.time())
    begin = int((midnight - timedelta(days=days)).timestamp())
    now = int(time.time())
    rows, gas, used, room, wall, hours = [], 1000.0, 0.0, 19.0, 18.8, STEP / 3600
    for ts in range(begin, now, STEP):
        at = datetime.fromtimestamp(ts)
        day = (ts - begin) // 86400
        out = outside + swing * math.sin(day * 0.9) + 2 * math.sin((at.hour - 9) / 24 * 2 * math.pi)
        asked = schedule(at)
        warming = asked - room > 0.3
        flow = EXCHANGE * (wall - room)
        without = room + hours / ROOMS * (FREE + flow - LOSS * (room - out))
        heat = min(9.0, max(0.0, (asked - without) * ROOMS / hours))
        room, wall = without + hours / ROOMS * heat, wall - hours / WALLS * flow
        burned = heat * hours / KWH * (factor if changed and ts >= now - changed * 86400 else 1)
        gas += burned + HOT_WATER / 24 * hours
        used += burned
        burning = heat > 0
        supply = (water if warming else 48.0) if burning else 30.0
        rows += [
            ("room_temperature", ts, round(room, 2)),
            ("setpoint", ts, asked),
            ("outside_temperature", ts, round(out, 1)),
            ("gas_total", ts, round(gas, 3)),
            ("boiler_temperature", ts, supply),
            ("boiler_return_temperature", ts, supply - (15 if warming else 10) if burning else 29.0),
            ("modulation", ts, 80 if warming else 0),
            ("burner_code", ts, 1 if burning else 0),
            ("boiler_pressure", ts, 1.5),
        ]
        if night_burns and at.hour in (1, 3) and at.minute == 0:
            rows += [("burner_code", ts + 60, 2), ("burner_code", ts + 85, 0)]
    database.add_samples(rows)
    database.roll_up(begin)
    return used


@pytest.fixture
def database(tmp_path):
    db = Database(tmp_path / "toon.db")
    yield db
    db.close()


def optimizer(database, price=None):
    prices = parse_prices([{"start": "2020-01-01", "gas": price}]) if price else None
    return Optimizer(Stats(database.path, prices=prices))


def by_kind(report):
    return {a["kind"]: a for a in report["advice"]}


def test_without_measurements_there_is_no_advice(database):
    report = optimizer(database).report()
    assert report["ready"] is False and report["outside_sensor"] is False
    assert "advice" not in report


def test_the_house_and_its_advice(database):
    simulate(database, 20)
    report = optimizer(database, price=1.5).report()
    assert report["ready"]
    assert report["per_degree"] == pytest.approx(PER_DEGREE, rel=0.15)
    advice = by_kind(report)
    assert {"sleep", "comfort", "water"} <= set(advice)
    comfort = advice["comfort"]
    assert comfort["from"] == 21.0 and comfort["hours"] == pytest.approx(15, abs=1)
    for item in advice.values():
        assert item["euro_week"] == pytest.approx(item["m3_week"] * 1.5, abs=0.01)
        assert item["m3_year"] is None and item["euro_year"] is None
        assert 0 < item["share"] < 0.1
    assert advice["water"]["to"] == 60.0
    assert set(report["watching"]) == {"night", "left_on", "keep_hot", "mild"}
    checks = {c["kind"]: c for c in report["checks"]}
    assert checks["return"]["ok"] and checks["reached"]["ok"] and checks["pressure"]["ok"]
    assert report["house"]["cold"]["gas_0"] == pytest.approx(PER_DEGREE * (19.8 - FREE / LOSS) + HOT_WATER, rel=0.12)


def comfort_down(at):
    return 20.5 if usual(at) == 21.0 else 16.0


def hour_earlier(at):
    return 21.0 if 7 <= at.hour < 21 else 16.0


@pytest.mark.parametrize(("kind", "changed"), [("comfort", comfort_down), ("sleep", hour_earlier)])
def test_the_saving_is_what_the_change_really_saves(database, tmp_path, kind, changed):
    """The same house in the same weather, once as it was and once with the advice followed."""
    used = simulate(database, 21)
    other = Database(tmp_path / "changed.db")
    saved = (used - simulate(other, 21, schedule=changed)) / 21 * 7
    other.close()
    assert by_kind(optimizer(database).report())[kind]["m3_week"] == pytest.approx(saved, rel=0.25)


def test_nights_left_on(database, tmp_path):
    def some_warm(at):
        return 19.5 if usual(at) == 16.0 and (at - timedelta(hours=7)).toordinal() % 3 == 0 else usual(at)

    other = Database(tmp_path / "changed.db")
    saved = (simulate(database, 21, schedule=some_warm) - simulate(other, 21)) / 21 * 7
    other.close()
    advice = by_kind(optimizer(database).report())["left_on"]
    assert advice["asked"] == 19.5 and advice["usual"] == 16.0
    assert advice["m3_week"] == pytest.approx(saved, rel=0.3)


def test_no_price_gives_gas_only(database):
    simulate(database, 10)
    report = optimizer(database).report()
    assert report["gas_price"] is None
    assert report["advice"] and all(a["euro_week"] is None and a["m3_week"] > 0 for a in report["advice"])


def test_advice_follows_the_measurements(database):
    """Once the water is at 60 °C the next step comes; at 50 there is nothing left to advise."""
    simulate(database, 10, water=60.0)
    assert by_kind(optimizer(database).report())["water"]["to"] == 55.0
    database.wipe()
    simulate(database, 10, water=50.0)
    report = optimizer(database).report()
    assert "water" not in by_kind(report) and "water" in report["watching"]


def test_hot_water_kept_ready_and_mild_weather_are_noticed(database):
    simulate(database, 10, night_burns=True)
    keep = by_kind(optimizer(database).report())["keep_hot"]
    assert keep["per_night"] == pytest.approx(2, abs=0.3) and keep["longest"] == 25
    database.wipe()
    simulate(database, 10, outside=17.0, swing=0.5)
    report = by_kind(optimizer(database).report())
    assert report["mild"]["days"] >= 8


def test_too_few_days_or_no_outside_sensor(database):
    simulate(database, 3)
    report = optimizer(database).report()
    assert report["ready"] and report["per_degree"] is None
    assert set(by_kind(report)) <= {"water"}
    assert report["house"]["line"] is None
    database._db.execute("DELETE FROM samples WHERE metric = 'outside_temperature'")
    database._db.execute("DELETE FROM hourly WHERE metric = 'outside_temperature'")
    database._db.commit()
    assert optimizer(database).report()["outside_sensor"] is False


def day(degrees, gas):
    return {"day": "", "gas": gas, "room": 20.0, "outside": 20.0 - degrees, "degrees": degrees - 2}


def test_fit_needs_weather_to_differ():
    same = [day(12.0, 0.4 * 12 + 0.5) for _ in range(20)]
    assert fit_days(same)["line"] is False
    spread = [day(8.0 + i % 10, 0.4 * (8 + i % 10) + 0.5) for i in range(20)]
    fit = fit_days(spread)
    assert fit["line"] and fit["per_degree"] == pytest.approx(0.4) and fit["base"] == pytest.approx(0.5 + 2 * 0.4)
    assert fit_days(spread[:4]) is None


def test_compare_corrects_for_the_weather():
    wobble = [0.1, -0.1, 0.05, -0.05]
    before = [day(8.0 + i % 8, 0.4 * (8 + i % 8) + wobble[i % 4]) for i in range(21)]
    colder = [day(16.0 + i % 4, 0.4 * (16 + i % 4) + wobble[i % 4]) for i in range(21)]
    same = compare(before, colder)
    assert abs(same["change"]) < 0.02 and not same["certain"]
    less = compare(before, [{**d, "gas": d["gas"] * 0.9} for d in colder])
    assert less["change"] == pytest.approx(-0.1, abs=0.02) and less["certain"]
    assert compare(before, colder[:3])["enough"] is False
    # A cooler room is the saving, not something to correct for
    cooler_room = compare(before, [{**d, "room": 19.0, "gas": d["gas"] * 0.95} for d in colder])
    assert cooler_room["change"] == pytest.approx(-0.05, abs=0.02)
    assert compare([], colder) is None


def test_a_test_finds_the_change(database):
    simulate(database, 40, changed=18, factor=0.9)
    changed = (date.today() - timedelta(days=18)).isoformat()
    test = {"id": 1, "kinds": ["water"], "name": "x", "day": changed, "end_day": None, "outcome": None, "result": None}
    result = optimizer(database, price=1.5).test_result(test, [test])
    assert result["gas"]["change"] == pytest.approx(-0.1, abs=0.03) and result["gas"]["certain"]
    assert result["saved"]["m3_week"] > 0
    assert result["saved"]["euro_week"] == pytest.approx(result["saved"]["m3_week"] * 1.5, abs=0.02)
    assert result["before"]["warm_ups"] > 10 and result["after"]["warm_up_minutes"] is not None
    # Days in which an earlier test ran don't count as before
    earlier = {**test, "id": 2, "day": "2020-01-01", "outcome": "reverted"}
    earlier["end_day"] = (date.today() - timedelta(days=22)).isoformat()
    assert optimizer(database).test_result(test, [test, earlier])["gas"] is None


def test_parse_test():
    today = date(2026, 12, 23)
    good = {"kinds": ["other"], "name": " Radiator fan ", "day": "2026-12-20"}
    assert parse_test(good, today) == {"kinds": ["other"], "name": "Radiator fan", "day": "2026-12-20"}
    for change in (
        {"kinds": ["x"]},
        {"kinds": []},
        {"kinds": "sleep"},
        {"kinds": ["water", "water50"]},
        {"name": " "},
        {"name": 3},
        {"day": "tomorrow"},
        {"day": None},
        {"day": "2026-12-24"},
    ):
        with pytest.raises(ValueError):
            parse_test({**good, **change}, today)


@pytest.fixture
async def client(database):
    ui = WebUI(0, database, ToonMonitor(config(), database, None), FakeMqtt())
    async with TestClient(TestServer(ui.app)) as c:
        yield c


async def post(client, **body):
    r = await client.post("/api/tests", json=body)
    return r.status


async def tests_of(client):
    return (await (await client.get("/api/tests")).json())["tests"]


@pytest.mark.asyncio
async def test_a_test_from_start_to_end(client, database):
    simulate(database, 10)
    assert (await client.get("/api/optimizer")).status == 200
    today = date.today().isoformat()
    assert await post(client, action="start", kinds=["comfort", "water", "other"], name="<b>60</b>", day=today) == 200
    assert await post(client, action="start", kinds=["other"], name="b", day=today) == 409
    (test,) = await tests_of(client)
    assert test["result"]["gas"] is None and test["end_day"] is None
    # What each change should save is kept from before it was made; for something else nothing is known
    advice = by_kind(await (await client.get("/api/optimizer")).json())
    assert test["kinds"] == ["comfort", "water", "other"]
    assert test["expected"] == {kind: advice[kind]["share"] for kind in ("comfort", "water")}
    assert await post(client, action="end", id=test["id"], outcome="maybe") == 400
    assert await post(client, action="end", id=99, outcome="kept") == 400
    assert await post(client, action="end", id=test["id"], outcome="kept") == 200
    (test,) = await tests_of(client)
    assert test["outcome"] == "kept" and test["result"]["days"]
    earlier = (date.today() - timedelta(days=1)).isoformat()
    assert await post(client, action="start", kinds=["other"], name="b", day=earlier) == 400
    assert await post(client, action="delete", id=test["id"]) == 200
    assert await post(client, action="delete", id=test["id"]) == 404
    assert await post(client, action="jump") == 400
    assert await tests_of(client) == []


@pytest.mark.asyncio
async def test_only_the_sidebar_changes_tests(client, monkeypatch):
    r = await client.post("/api/tests", data=json.dumps({"action": "start"}), headers={"Content-Type": "text/plain"})
    assert r.status == 415
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    assert await post(client, action="start") == 403


def test_wipe_takes_the_tests_too(database):
    database.add_test(["sleep"], "a", "2026-12-01", {"sleep": 0.01})
    database.wipe()
    assert database.tests() == []
    database.add_test(["sleep"], "b", "2026-12-01", {})
    assert database.tests()[0]["expected"] == {}


def test_a_test_started_in_0_6_keeps_working(database):
    database._db.execute("INSERT INTO tests (kind, name, day) VALUES ('sleep', 'Sleep', '2026-12-23')")
    (test,) = database.tests()
    assert test["kinds"] == ["sleep"] and test["expected"] == {}
