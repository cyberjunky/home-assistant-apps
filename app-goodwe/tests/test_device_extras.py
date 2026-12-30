"""Dimmed lights, trackers, chosen power sensors and rooms, on a simulated house with known answers."""

import asyncio
import json
import random
import time
from datetime import date, datetime, timedelta

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from src import ha_client as ha_module
from src.config import Config, Miner
from src.database import Database
from src.devices import DAY, HISTORY_DAYS, NO_ROOM, Devices, brightness, is_on
from src.ha_client import HAClient, HAClientError
from src.learning import dimmed_line

DIM, PLAIN, PC = "light.dim", "light.plain", "device_tracker.pc"
PHONES = ["device_tracker.phone_a", "device_tracker.phone_b"]
MINER = "sensor.bitaxe_power"
FULL, PC_WATTS = 100, 130
NAMES = {DIM: "Dimmed lamp", PLAIN: "Lamp", PC: "PC", PHONES[0]: "Phone A", PHONES[1]: "Phone B"}
AREAS = {DIM: "Living room", PLAIN: "Living room", PC: "Office"}


def simulate(seed=1):
    """(snapshots, history, brightness) of ten days up to now. The trackers report late."""
    rnd = random.Random(seed)
    now = int(time.time())
    start = now - HISTORY_DAYS * DAY
    lines = {e: [(start, "off")] for e in (DIM, PLAIN)} | {e: [(start, "not_home")] for e in (PC, *PHONES)}
    draws, levels = [], []

    def use(entity, at, seconds, watts, lag=(0, 0), on="on", off="off"):
        at, end = int(at), int(at + seconds)
        if at > lines[entity][-1][0] + 60 and end + lag[1] < now:
            lines[entity] += [(at + lag[0], on), (end + lag[1], off)]
            draws.append((at, end, watts))

    for day in range(HISTORY_DAYS):
        base = start + day * DAY
        for hour in (7, 13, 19):
            level = rnd.uniform(0.3, 1.0)
            at = int(base + (hour + rnd.random()) * 3600)
            use(DIM, at, rnd.uniform(1500, 6000), FULL * level)
            levels.append((at, round(level, 3)))
            use(PLAIN, base + (hour + 1.2 + rnd.random()) * 3600, rnd.uniform(1200, 5000), 40)
        for hour in (8, 11.5, 16, 21):
            use(PC, base + (hour + rnd.random()) * 3600, rnd.uniform(2500, 6000), PC_WATTS,
                (rnd.randint(10, 50), rnd.randint(180, 330)), "home", "not_home")  # fmt: skip
        for phone in PHONES:
            for hour in (6, 10, 15, 20):
                use(
                    phone,
                    base + (hour + 2 * rnd.random()) * 3600,
                    rnd.uniform(1500, 6000),
                    0,
                    (20, 200),
                    "home",
                    "Work",
                )
    draws.sort()
    snapshots, fridge, until = [], False, start
    for ts in range(start, now, 20):
        if ts >= until:
            fridge = not fridge
            until = ts + int(rnd.uniform(700, 1500))
        used = sum(w for a, b, w in draws if a <= ts < b) if draws else 0
        snapshots.append((ts, round(180 + (75 if fridge else 0) + rnd.gauss(0, 12) + used)))
    return snapshots, lines, levels


class FakeHA:
    available = True

    def __init__(self, history):
        self.history = history
        self.watched: list[list[str]] = []

    async def render_template(self, template):
        if "'power' and s.attributes" in template:
            return [
                {"id": MINER, "name": "Bitaxe power", "area": "Office", "unit": "W"},
                {"id": "sensor.rig", "name": "Rig", "area": "", "unit": "kW"},
            ]
        if "namespace" in template:
            return [
                {"id": e, "name": name, "area": AREAS.get(e, ""), "device": e, "sensors": [],
                 "modes": ["brightness"] if e == DIM else ["onoff"] if e == PLAIN else []}
                for e, name in NAMES.items()
            ]  # fmt: skip
        return {e: [line[-1][1], 128 if e == DIM else None] for e, line in self.history.items() if f"'{e}'" in template}

    async def get_history(self, entities, start, end):
        out = {}
        for e in entities:
            before = [s for ts, s in self.history.get(e, []) if ts <= start]
            line = [(start, before[-1])] if before else []
            line += [(ts, s) for ts, s in self.history.get(e, []) if start < ts < end]
            if line:
                out[e] = line
        return out

    async def watch(self, entities, changed):
        self.watched.append(entities)
        await asyncio.sleep(3600)


@pytest.fixture(scope="module")
def simulated():
    return simulate()


def make(tmp_path, simulated, levels=True, config=None):
    snapshots, history, bright = simulated
    db = Database(tmp_path / "goodwe.db")
    db.con.executemany(
        "INSERT INTO snapshots (ts, data) VALUES (?, ?)",
        [(ts, json.dumps({"ppv": 0, "pgrid": w, "load_ptotal": w})) for ts, w in snapshots],
    )
    if levels:
        for ts, level in bright:
            db.add_level(DIM, ts, level)
    app = Devices(config or Config(), FakeHA(dict(history)), db, tmp_path)
    app.set_learning(True)
    return app


@pytest.fixture
async def house(tmp_path, simulated):
    app = make(tmp_path, simulated)
    await app._learn()
    yield app
    app.database.close()


def by_key(app):
    return {d["key"]: d for d in app.database.devices()}


async def test_a_dimmed_light_is_learned_at_full_brightness(house):
    found = by_key(house)
    assert found[DIM]["watts"] == pytest.approx(FULL, abs=10)
    assert found[PLAIN]["watts"] == pytest.approx(40, abs=10)
    assert house.full == {DIM} and house.dimmable == {DIM}


async def test_without_known_brightness_it_stays_the_average(tmp_path, simulated):
    app = make(tmp_path, simulated, levels=False)
    await app._learn()
    known = {u["key"]: u["watts"] for u in app.unsure} | {k: d["watts"] for k, d in by_key(app).items()}
    assert 45 < known[DIM] < 85 and app.full == set()
    app.database.close()


async def test_it_counts_for_how_bright_it_was(house, simulated):
    house.decide(DIM, {"status": "approved"})
    await house._account()
    day = date.today() - timedelta(days=4)
    line, levels = simulated[1][DIM], dict(simulated[2])
    # Only the part of each run that falls on that day: a run can go past midnight
    start = datetime.combine(day, datetime.min.time()).timestamp()
    end = datetime.combine(day + timedelta(days=1), datetime.min.time()).timestamp()
    true = sum(
        FULL * levels[a[0]] * max(min(b[0], end) - max(a[0], start), 0) / 3.6e6
        for a, b in zip(line[1::2], line[2::2], strict=False)
    )
    used = house.day_flow(day.isoformat())["devices"][0]
    assert used["name"] == "Dimmed lamp" and used["kwh"] == pytest.approx(true, rel=0.15)


async def test_now_follows_the_brightness(house):
    house.decide(DIM, {"status": "approved", "watts": 200})
    house.ha_client.history[DIM] = [(0, "on")]
    view = await house.view()
    lamp = next(d for d in view["devices"] if d["key"] == DIM)
    assert lamp["now"] == pytest.approx(200 * 128 / 255) and lamp["full"] and lamp["dimmable"]


async def test_a_tracker_is_home_or_away(house):
    assert [is_on(s, PC) for s in ("home", "not_home", "Work", "unavailable")] == [True, False, False, None]
    assert is_on("home") and not is_on("off")
    pc = by_key(house)[PC]
    assert pc["watts"] == pytest.approx(PC_WATTS, abs=15) and pc["status"] == "suggested"
    assert not set(PHONES) & by_key(house).keys()


@pytest.mark.parametrize("seed", range(2, 8))
async def test_phones_are_not_suggested_and_the_lamps_still_are(tmp_path, seed):
    app = make(tmp_path, simulate(seed))
    await app._learn()
    found = by_key(app)
    assert not any(p in key for p in PHONES for key in found)
    assert found[DIM]["watts"] == pytest.approx(FULL, abs=12) and found[PC]["watts"] == pytest.approx(PC_WATTS, abs=20)
    app.database.close()


async def test_a_tracker_of_a_listed_device_is_left_out(house):
    template = house.ha_client.render_template

    async def same_device(text):
        out = await template(text)
        return [{**e, "device": "pc" if e["id"] in (PC, DIM) else e["id"]} for e in out] if DIM in str(out) else out

    house.ha_client.render_template = same_device
    house.database.wipe()
    house.forget()
    await house._learn()
    assert PC not in by_key(house) and PC not in {u["key"] for u in house.unsure}


async def test_choose_a_power_sensor(house):
    now = int(time.time())
    house.ha_client.history[MINER] = [(now - 5 * DAY, "15"), (now - 3600, "18"), (now - 60, "17.5")]
    await house.check_sensor(PC, MINER)
    house.decide(PC, {"status": "approved", "sensor": MINER})
    # It stays chosen when the app looks again, and is read from then on
    await house._learn()
    assert by_key(house)[PC]["sensor"] == MINER and house.factors[MINER] == 1.0
    await house._account()
    day = (date.today() - timedelta(days=2)).isoformat()
    used = next(p for p in house.day_flow(day)["devices"] if p["name"] == "PC")
    assert used["kind"] == "measured" and used["kwh"] == pytest.approx(0.36, abs=0.01)
    assert next(d for d in (await house.view())["devices"] if d["key"] == PC)["now"] == 17.5
    # And back to what was learned
    house.decide(PC, {"sensor": ""})
    assert by_key(house)[PC]["sensor"] == "" and house._power(by_key(house)[PC]) == pytest.approx(PC_WATTS, abs=15)


async def test_a_sensor_for_a_device_that_is_not_known_yet(house):
    house.decide(PHONES[0], {"status": "approved", "sensor": MINER})
    assert by_key(house)[PHONES[0]]["sensor"] == MINER
    with pytest.raises(ValueError, match="power, or a sensor"):
        house.decide(PHONES[0], {"sensor": ""})


async def test_add_a_device_with_only_a_sensor(house):
    house.ha_client.history["sensor.rig"] = [(int(time.time()) - 5 * DAY, "0.05")]
    await house.add_measured("sensor.rig", "Test rig")
    await house._learn()
    rig = by_key(house)["sensor.rig"]
    assert rig["name"] == "Test rig" and rig["status"] == "approved" and house.factors["sensor.rig"] == 1000
    await house._account()
    flow = house.day_flow((date.today() - timedelta(days=2)).isoformat())
    assert flow["devices"][0]["kwh"] == pytest.approx(1.2, abs=0.02)
    assert flow["rooms"] == [{"name": NO_ROOM, "kwh": flow["devices"][0]["kwh"], "devices": 1}]
    house.decide("sensor.rig", {"status": "ignored"})
    house.decide("sensor.rig", {"status": "suggested"})
    assert by_key(house)["sensor.rig"]["status"] == "approved"


async def test_wrong_sensors_are_refused(tmp_path, simulated):
    app = make(tmp_path, simulated, config=Config(miners=[Miner(sensor=MINER)]))
    for sensor, why in ((MINER, "miner"), ("sensor.gone", "no power sensor"), ("light.dim", "Choose")):
        with pytest.raises(ValueError, match=why):
            await app.check_sensor(PC, sensor)
    await app.add_measured("sensor.rig", "")
    with pytest.raises(ValueError, match="already uses"):
        await app.check_sensor(PC, "sensor.rig")
    assert [s["id"] for s in await app.power_sensors()] == []
    app.database.close()


async def test_rooms_add_up(house):
    for key in (DIM, PLAIN, PC):
        house.decide(key, {"status": "approved"})
    await house._account()
    flow = house.day_flow((date.today() - timedelta(days=4)).isoformat())
    rooms = {r["name"]: r for r in flow["rooms"]}
    assert rooms.keys() == {"Living room", "Office"} and rooms["Living room"]["devices"] == 2
    named = sum(p["kwh"] for p in flow["devices"] if "area" in p)
    assert sum(r["kwh"] for r in flow["rooms"]) == pytest.approx(named, abs=0.001)


async def test_moved_to_another_room(house, monkeypatch):
    house.decide(PLAIN, {"status": "approved"})
    monkeypatch.setitem(AREAS, PLAIN, "Hall")
    await house._learn()
    assert by_key(house)[PLAIN]["area"] == "Hall"


async def test_only_the_dimmable_lights_are_followed(house):
    house._follow_lights()
    await asyncio.sleep(0)
    assert house.ha_client.watched == [[DIM]]
    house._follow_lights()
    await asyncio.sleep(0)
    assert len(house.ha_client.watched) == 1
    house.decide(DIM, {"status": "ignored"})
    house._follow_lights()
    assert house._listener is None


async def test_brightness_is_noted_only_when_it_changes(house):
    house.database.wipe()
    for ts, state, value in ((1, "on", 255), (2, "on", 250), (3, "on", 128), (4, "off", None), (5, "on", 128)):
        house._light_changed(DIM, state, {"brightness": value}, ts)
    assert house.database.levels() == {DIM: [(1, 1.0), (3, 0.502)]}
    assert brightness({}) == brightness({"brightness": None}) == 1.0


async def test_after_the_update_it_looks_again_at_once(house, tmp_path):
    house._save()
    data = json.loads(house.file.read_text())
    assert Devices(Config(), house.ha_client, house.database, tmp_path).looked_at == data["looked_at"]
    del data["dimmable"]
    house.file.write_text(json.dumps(data))
    assert Devices(Config(), house.ha_client, house.database, tmp_path).looked_at == 0


def test_a_dimmed_line():
    changes = [(0, False), (10, True), (30, False)]
    assert dimmed_line(changes, [(10, 0.5), (20, 1.0)], 100) == [(0, 0.0), (10, 50.0), (20, 100.0), (30, 0.0)]
    assert dimmed_line(changes, [], 100) == [(0, 0.0), (10, 100.0), (30, 0.0)]


async def test_following_home_assistant(monkeypatch):
    """The messages as Home Assistant sends them (subscribe_entities)."""
    asked = []

    async def server(request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"type": "auth_required"})
        assert (await ws.receive_json())["access_token"] == "secret"
        await ws.send_json({"type": "auth_ok"})
        asked.append(await ws.receive_json())
        await ws.send_json({"id": 1, "type": "result", "success": True, "result": None})
        for event in (
            {"a": {DIM: {"s": "on", "a": {"brightness": 100}, "c": "x", "lc": 1000.5}}},
            {"c": {DIM: {"+": {"lu": 1010.2, "a": {"brightness": 200}}}}},
            {"c": {DIM: {"+": {"s": "off", "lc": 1020.0}, "-": {"a": ["brightness"]}}}},
        ):
            await ws.send_json({"id": 1, "type": "event", "event": event})
        await ws.close()
        return ws

    app = web.Application()
    app.router.add_get("/ws", server)
    monkeypatch.setenv("SUPERVISOR_TOKEN", "secret")
    async with TestServer(app) as host:
        monkeypatch.setattr(ha_module, "WEBSOCKET_URL", str(host.make_url("/ws")))
        client, seen = HAClient(), []
        await client.watch([DIM], lambda e, s, a, ts: seen.append((e, s, dict(a), ts)))
        await client.close()
    assert asked == [{"id": 1, "type": "subscribe_entities", "entity_ids": [DIM]}]
    assert seen == [
        (DIM, "on", {"brightness": 100}, 1000),
        (DIM, "on", {"brightness": 200}, 1010),
        (DIM, "off", {}, 1020),
    ]
    monkeypatch.setattr(ha_module, "WEBSOCKET_URL", "http://127.0.0.1:1/ws")
    client = HAClient()
    with pytest.raises(HAClientError):
        await client.watch([DIM], print)
    await client.close()
