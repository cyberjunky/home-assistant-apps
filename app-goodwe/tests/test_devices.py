"""The devices: learned from a simulated house of which the answers are known."""

import json
import random
import time
from datetime import date, timedelta

import pytest

from src.config import Config, Miner
from src.database import Database
from src.devices import DAY, HISTORY_DAYS, Devices, is_on
from src.learning import Moment, add_lines, learn, share_out, switched

# What each device really draws; None: something with its own power sensor
HOUSE = {
    "light.kitchen": ("Kitchen", "Kitchen", 60),
    "light.tv_left": ("TV left", "Living room", 25),
    "light.tv_right": ("TV right", "Living room", 35),
    "switch.pump": ("Pond pump", "Garden", 140),
    "switch.heater": ("Bathroom heater", "Bathroom", 900),
    "switch.nothing": ("Child lock", "Kitchen", 0),
    "switch.tiny": ("Night light", "Hallway", 2),
    "switch.rare": ("Drill charger", "Shed", 80),
    "switch.never": ("Attic", "Attic", 50),
    "switch.plug": ("Dishwasher", "Kitchen", None),
}
ALWAYS = 180


def simulate(days: int = HISTORY_DAYS, seed: int = 1, step: int = 20):
    """(snapshots, history, true kWh per device and day) of a house up to now."""
    rnd = random.Random(seed)
    now = int(time.time())
    start = now - days * DAY
    lines: dict[str, list[tuple[int, bool]]] = {e: [(start, False)] for e in HOUSE}

    def use(entity: str, at: int, seconds: float) -> None:
        if at > lines[entity][-1][0] + 60 and at + seconds < now:
            lines[entity] += [(at, True), (int(at + seconds), False)]

    for day in range(days):
        base = start + day * DAY
        for hour in (7, 12, 18):
            use("light.kitchen", int(base + (hour + rnd.random()) * 3600), rnd.uniform(1200, 5000))
        # Two lights that always go together, by one automation
        at, long = int(base + (19 + rnd.random()) * 3600), rnd.uniform(5000, 12000)
        use("light.tv_left", at, long)
        use("light.tv_right", at + 2, long)
        for hour in (3, 9, 15, 21):
            use("switch.pump", int(base + (hour + rnd.random()) * 3600), rnd.uniform(1500, 3000))
        use("switch.heater", int(base + (7 + rnd.random()) * 3600), rnd.uniform(600, 1500))
        for hour in (6, 10, 14, 20):
            use("switch.nothing", int(base + (hour + rnd.random()) * 3600), rnd.uniform(900, 2500))
            use("switch.tiny", int(base + (hour + rnd.random()) * 3600), rnd.uniform(900, 2500))
        if day == 3:
            use("switch.rare", base + 40000, 4000)
        use("switch.plug", int(base + (13 + rnd.random()) * 3600), 5400)

    sensor = [(start, "0")]
    for ts, on in lines["switch.plug"][1:]:
        sensor.append((ts, "0"))
        if on:
            sensor += [(ts + i, str(rnd.choice([80, 1900, 60]))) for i in range(30, 5400, 300)]
    snapshots, true = [], {e: {} for e in HOUSE}
    at = dict.fromkeys(HOUSE, 0)
    plug = 0
    fridge, until = False, start
    for ts in range(start, now, step):
        if ts >= until:
            fridge = not fridge
            until = ts + int(rnd.uniform(700, 1500))
        watts = ALWAYS + (75 if fridge else 0) + rnd.gauss(0, 12)
        day = date.fromtimestamp(ts).isoformat()
        for entity, (_, _, draw) in HOUSE.items():
            line = lines[entity]
            while at[entity] + 1 < len(line) and line[at[entity] + 1][0] <= ts:
                at[entity] += 1
            if draw is None:
                while plug + 1 < len(sensor) and sensor[plug + 1][0] <= ts:
                    plug += 1
                draw = float(sensor[plug][1])
            elif not line[at[entity]][1]:
                draw = 0
            watts += draw
            true[entity][day] = true[entity].get(day, 0) + draw * step / 3.6e6
        snapshots.append((ts, round(max(watts, 0))))
    history = {e: [(ts, "on" if on else "off") for ts, on in line] for e, line in lines.items()}
    history["sensor.plug_power"] = sensor
    return snapshots, history, true


class FakeHA:
    available = True

    def __init__(self, history):
        self.history = history
        self.asked: set[str] = set()

    async def render_template(self, template: str):
        if "namespace" in template:
            return [
                {
                    "id": e,
                    "name": name,
                    "area": area,
                    "device": e,
                    "sensors": [["sensor.plug_power", "W"]] if watts is None else [],
                }
                for e, (name, area, watts) in HOUSE.items()
            ]
        return {e: [line[-1][1], None] for e, line in self.history.items() if f"'{e}'" in template}

    async def get_history(self, entities, start, end):
        self.asked |= set(entities)
        out = {}
        for e in entities:
            before = [s for ts, s in self.history.get(e, []) if ts <= start]
            line = [(start, before[-1])] if before else []
            line += [(ts, s) for ts, s in self.history.get(e, []) if start < ts < end]
            if line:
                out[e] = line
        return out


def fill(db: Database, snapshots) -> None:
    db.con.executemany(
        "INSERT INTO snapshots (ts, data) VALUES (?, ?)",
        [(ts, json.dumps({"ppv": 0, "pgrid": w, "load_ptotal": w})) for ts, w in snapshots],
    )
    db.con.commit()


@pytest.fixture(scope="module")
def simulated():
    return simulate()


@pytest.fixture
async def house(tmp_path, simulated):
    """The app after it looked at the simulated house for the first time."""
    snapshots, history, true = simulated
    db = Database(tmp_path / "goodwe.db")
    fill(db, snapshots)
    app = Devices(Config(), FakeHA(history), db, tmp_path)
    app.set_learning(True)
    await app._learn()
    app.true = true
    yield app
    db.close()


def by_key(app: Devices) -> dict[str, dict]:
    return {d["key"]: d for d in app.database.devices()}


async def test_what_the_devices_draw(house):
    found = by_key(house)
    assert set(found) == {
        "light.kitchen", "light.tv_left,light.tv_right", "switch.pump", "switch.heater", "switch.plug",
    }  # fmt: skip
    assert all(d["status"] == "suggested" for d in found.values())
    for key, watts in (
        ("light.kitchen", 60),
        ("light.tv_left,light.tv_right", 60),
        ("switch.pump", 140),
        ("switch.heater", 900),
    ):
        assert found[key]["watts"] == pytest.approx(watts, abs=max(12, watts * 0.05)), key
    assert found["light.tv_left,light.tv_right"]["name"] == "TV left + TV right"
    assert found["switch.plug"]["sensor"] == "sensor.plug_power"
    reasons = {u["key"]: u["reason"] for u in house.unsure}
    assert reasons["switch.rare"] == "few" and reasons["switch.never"] == "few"
    assert reasons["switch.nothing"] in ("small", "varies") and reasons["switch.tiny"] in ("small", "varies")


async def test_the_energy_of_a_day(house):
    for key in by_key(house):
        house.decide(key, {"status": "approved"})
    await house._account()
    day = (date.today() - timedelta(days=4)).isoformat()
    flow = house.day_flow(day)
    kwh = {p["name"]: p["kwh"] for p in flow["devices"]}
    for entity, name in (
        ("switch.pump", "Pond pump"),
        ("switch.heater", "Bathroom heater"),
        ("switch.plug", "Dishwasher"),
    ):
        assert kwh[name] == pytest.approx(house.true[entity][day], rel=0.12), name
    assert sum(kwh.values()) == pytest.approx(flow["destinations"]["load"], abs=0.01)
    assert ALWAYS * 24 / 1000 * 0.85 < kwh["Always on"] < ALWAYS * 24 / 1000 * 1.1
    assert flow["devices"][-1]["name"] == "Not known"


async def test_nothing_counts_before_it_is_approved(house):
    await house._account()
    day = (date.today() - timedelta(days=4)).isoformat()
    assert [p["kind"] for p in house.day_flow(day)["devices"]] == ["other"]


async def test_known_power_given_by_hand(house):
    with pytest.raises(ValueError):
        house.decide("switch.never", {})
    for wrong in ("much", -5, 1e9):
        with pytest.raises(ValueError):
            house.decide("switch.rare", {"watts": wrong})
    house.decide("switch.rare", {"watts": 80})
    house.decide("switch.never", {"watts": "50"})
    house.decide("switch.pump", {"status": "approved", "watts": 150})
    assert not {"switch.rare", "switch.never"} & {u["key"] for u in house.unsure}
    # It stays as given when the app looks again
    house.looked_at = 0
    await house._learn()
    found = by_key(house)
    assert found["switch.rare"]["status"] == "approved" and found["switch.rare"]["manual_w"] == 80
    assert house._power(found["switch.pump"]) == 150
    house.decide("switch.pump", {"watts": None})
    assert house._power(by_key(house)["switch.pump"]) == pytest.approx(140, abs=12)


async def test_ignored_stays_ignored_and_moments_are_kept(house):
    house.decide("switch.heater", {"status": "ignored", "name": "Heater"})
    before = len(house.database.moments())
    house.ha_client.history = {e: [(ts, s) for ts, s in line[-1:]] for e, line in house.ha_client.history.items()}
    await house._learn()
    assert by_key(house)["switch.heater"]["status"] == "ignored"
    assert by_key(house)["switch.heater"]["name"] == "Heater"
    # Home Assistant forgot its history, the app did not
    assert len(house.database.moments()) == before
    assert by_key(house)["switch.pump"]["watts"] == pytest.approx(140, abs=12)


async def test_only_asks_for_what_is_approved(house):
    house.decide("switch.pump", {"status": "approved"})
    house.ha_client.asked.clear()
    await house._account()
    assert house.ha_client.asked == {"switch.pump"}


async def test_what_the_page_gets(house):
    house.decide("switch.pump", {"status": "approved"})
    await house._account()
    view = await house.view()
    pump = next(d for d in view["devices"] if d["key"] == "switch.pump")
    assert pump["now"] == 0 and pump["today"] is not None
    json.dumps(view)


async def test_a_miner_is_not_a_device(tmp_path, simulated):
    db = Database(tmp_path / "goodwe.db")
    app = Devices(Config(miners=[Miner(switch="switch.pump")]), FakeHA(simulated[1]), db, tmp_path)
    await app._learn()
    assert "switch.pump" not in by_key(app) and "switch.pump" not in {u["key"] for u in app.unsure}
    db.close()


async def test_forgets_everything(house):
    house.database.wipe()
    house.forget()
    assert house.database.devices() == [] and house.database.moments() == [] and house.learned_until == 0


def test_a_given_power_helps_the_others():
    """B is only ever switched together with A: with A's power known, B's follows."""
    rnd = random.Random(2)
    moments = [Moment(i, {"a": w, "b": w * o}, w * 100 + w * o * 40 + rnd.gauss(0, 3)) for i in range(40)
               for w, o in [(1 if i % 2 else -1, 1 if i % 4 < 2 else -1)]]  # fmt: skip
    assert {r.reason for r in learn(moments)} == {"few"}
    b = next(r for r in learn(moments, [("a",)], {("a",): 100.0}) if r.entities == ("b",))
    assert b.watts == pytest.approx(40, abs=3) and not b.reason


def test_a_change_after_an_unknown_time_does_not_count():
    line = [(1, is_on(s)) for s in ("off",)] + [(2, is_on("unavailable")), (3, is_on("on")), (9, is_on("off"))]
    assert switched(line) == [(9, -1)]


def test_never_more_than_the_house_uses():
    readings = [(0, 3600, 100.0, 20.0)]
    out = share_out(readings, {"measured": [(0, 50.0)], "learned": [(0, 90.0)]}, {"measured"})
    assert out["measured"][0] == pytest.approx(50) and out["learned"][0] == pytest.approx(30)


def test_lines_add_up():
    assert add_lines([[(0, 1.0), (5, 0.0)], [(5, 2.0)]]) == [(0, 1.0), (5, 2.0)]


async def test_ignore_a_device_that_is_not_known_yet_and_bring_it_back(house):
    def unsure():
        return {u["key"]: u["reason"] for u in house.unsure}

    before = unsure()
    for key in ("switch.nothing", "switch.never"):
        house.decide(key, {"status": "ignored"})
        assert key not in unsure() and by_key(house)[key]["status"] == "ignored"
    await house._learn()
    assert not {"switch.nothing", "switch.never"} & unsure().keys()
    for key in ("switch.nothing", "switch.never"):
        house.decide(key, {"status": "suggested"})
        assert key in unsure() and key not in by_key(house)
    assert house.looked_at == 0
    await house._learn()
    assert unsure() == before


async def test_ignore_an_approved_device_and_bring_it_back(house):
    house.decide("switch.pump", {"status": "approved"})
    await house._account()
    day = date.today().isoformat()
    house.decide("switch.pump", {"status": "ignored"})
    assert "Pond pump" not in {p["name"] for p in house.day_flow(day)["devices"]}
    house.decide("switch.pump", {"status": "suggested"})
    await house._learn()
    pump = by_key(house)["switch.pump"]
    assert pump["status"] == "suggested" and pump["watts"] == pytest.approx(140, abs=12)
