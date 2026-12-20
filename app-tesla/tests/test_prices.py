"""Prices from a Home Assistant sensor, the monthly report and the CSV of a period."""

import asyncio
import sqlite3
from datetime import UTC, date, datetime

import pytest
from aiohttp.test_utils import TestClient, TestServer

from src import prices as prices_module
from src import stats
from src.config import Config
from src.database import SCHEMA, Database, DatabaseLayoutError
from src.ha_client import HAClientError
from src.places import Places
from src.prices import EnergyPrices, PriceSensorError, unit_factor
from src.webui import WebUI

# A whole hour, so the hours in these tests are Home Assistant's hours
T0 = 1_790_000_000 // 3600 * 3600
HOUR = 3600
SENSOR = "sensor.electricity_price"


def iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat()


class FakeHA:
    """Home Assistant with one price sensor: exact states since `recorded_from`, hourly averages before."""

    available = True

    def __init__(self, price_at, recorded_from=0, unit="EUR/kWh"):
        self.price_at = price_at
        self.recorded_from = recorded_from
        self.unit = unit
        self.now = T0 + 100 * HOUR
        self.statistics_fail = False
        self.recorded = True
        self.statistics_calls = 0

    async def get_state(self, entity_id):
        if entity_id != SENSOR:
            return None
        return {
            "state": str(self.price_at(self.now)),
            "last_changed": iso(self.now - self.now % HOUR),
            "attributes": {"unit_of_measurement": self.unit},
        }

    async def get_history(self, entity_id, start, end):
        start, end = (int(datetime.fromisoformat(value).timestamp()) for value in (start, end))
        first = max(start, self.recorded_from)
        if not self.recorded or first >= end:
            return []
        times = [first, *range(first - first % HOUR + HOUR, end, HOUR)]
        return [{"state": str(self.price_at(ts)), "last_changed": iso(ts)} for ts in times]

    async def get_hourly_statistics(self, entity_id, start, end):
        self.statistics_calls += 1
        if self.statistics_fail:
            raise HAClientError("HTTP 500")
        start, end = (int(datetime.fromisoformat(value).timestamp()) for value in (start, end))
        hours = range(start, end, HOUR)
        return [
            {"start": iso(ts), "end": iso(ts + HOUR), "mean": self.price_at(ts)}
            for ts in hours
            if self.price_at(ts) != "unavailable"
        ]


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        now = T0 + 100 * HOUR

        def time(self):
            return self.now

    fake = Clock()
    monkeypatch.setattr(prices_module, "time", fake)
    return fake


def add_charge(db, start, hours=2.0, power=10.0, place="Home", samples=True, **fields):
    car = db.upsert_car(1, 2, "VIN1", "Testla")
    end = int(start + hours * HOUR)
    charge = db.insert(
        "charges",
        {
            "car_id": car,
            "start_ts": start,
            "end_ts": end,
            "place": place,
            "lat": 52.0,
            "lon": 5.0,
            "kind": "AC",
            "energy_added_kwh": hours * power * 0.9,
            "energy_used_kwh": hours * power,
            "duration_s": end - start,
            **fields,
        },
    )
    if samples:
        rows = [(charge, ts, power) for ts in range(start, end + 1, 60)]
        db.insert_many("charge_samples", ("charge_id", "ts", "power_kw"), rows)
    return charge


def cost_of(db, charge):
    return db.query_one("SELECT cost FROM charges WHERE id = ?", (charge,))["cost"]


def by_hour(*values):
    """Prices per hour from T0 on, the last one holding."""
    return lambda ts: values[max(0, min(len(values) - 1, (ts - T0) // HOUR))]


def service(db, ha, config=None):
    db.set_tag_entity("Home", SENSOR)
    return EnergyPrices(config or Config(), db, ha)


def test_units():
    assert unit_factor("EUR/kWh", "EUR") == 1
    assert unit_factor("€/MWh", "EUR") == pytest.approx(0.001)
    assert unit_factor("ct/kWh", "EUR") == pytest.approx(0.01)
    assert unit_factor("SEK", "SEK") == 1
    assert unit_factor(None, "EUR") == 1
    for wrong in ("kWh", "W", "%", "EUR/m³"):
        with pytest.raises(PriceSensorError):
            unit_factor(wrong, "EUR")


def test_every_part_of_a_session_gets_the_price_of_its_moment(database, clock):
    # Half an hour at 0.10, an hour at 0.30, half an hour at -0.05; 10 kW throughout
    charge = add_charge(database, T0 + HOUR // 2)
    asyncio.run(service(database, FakeHA(by_hour(0.10, 0.30, -0.05))).sync(SENSOR))
    assert cost_of(database, charge) == pytest.approx(5 * 0.10 + 10 * 0.30 - 5 * 0.05, abs=0.011)


def test_energy_follows_the_power_curve(database, clock):
    charge = add_charge(database, T0, hours=2, samples=False, energy_used_kwh=12.0)
    rows = [(charge, ts, 9.0 if ts < T0 + HOUR else 1.0) for ts in range(T0, T0 + 2 * HOUR + 1, 60)]
    database.insert_many("charge_samples", ("charge_id", "ts", "power_kw"), rows)
    asyncio.run(service(database, FakeHA(by_hour(0.10, 0.50))).sync(SENSOR))
    # 10 kWh in the curve, 12 drawn: scaled up, nine tenths of it in the cheap hour
    assert cost_of(database, charge) == pytest.approx(12 * (0.9 * 0.10 + 0.1 * 0.50), abs=0.011)


def test_session_without_a_curve_is_spread_evenly(database, clock):
    charge = add_charge(database, T0, hours=2, samples=False)
    asyncio.run(service(database, FakeHA(by_hour(0.10, 0.30))).sync(SENSOR))
    assert cost_of(database, charge) == pytest.approx(10 * 0.10 + 10 * 0.30)


def test_older_sessions_use_the_hourly_statistics(database, clock):
    old = add_charge(database, T0)
    new = add_charge(database, T0 + 50 * HOUR)
    ha = FakeHA(by_hour(0.10, 0.30, *[0.20] * 60), recorded_from=T0 + 40 * HOUR)
    asyncio.run(service(database, ha).sync(SENSOR))
    assert ha.statistics_calls == 1
    assert cost_of(database, old) == pytest.approx(4.0)
    assert cost_of(database, new) == pytest.approx(4.0)


def test_hours_without_a_price_use_the_fixed_one_or_stay_unknown(database, clock):
    charge = add_charge(database, T0)
    service_ = service(database, FakeHA(by_hour(0.10, "unavailable", 0.30)))
    asyncio.run(service_.sync(SENSOR))
    assert cost_of(database, charge) is None
    database.recompute_charge_costs(0.25)
    assert cost_of(database, charge) == pytest.approx(1.0 + 2.5)
    database.upsert_tag("Home", 0.40)
    database.recompute_charge_costs(0.25)
    assert cost_of(database, charge) == pytest.approx(1.0 + 4.0)


def test_a_failed_statistics_read_is_tried_again(database, clock):
    old = add_charge(database, T0)
    ha = FakeHA(by_hour(0.20), recorded_from=T0 + 40 * HOUR)
    ha.statistics_fail = True
    service_ = service(database, ha)
    asyncio.run(service_.sync(SENSOR))
    assert cost_of(database, old) is None
    ha.statistics_fail = False
    clock.now += 300
    asyncio.run(service_.sync(SENSOR))
    assert cost_of(database, old) == pytest.approx(4.0)


def test_sensor_the_recorder_skips_counts_from_now_on(database, clock):
    add_charge(database, T0)
    ha = FakeHA(by_hour(0.20))
    ha.recorded = False
    ha.statistics_fail = True
    service_ = service(database, ha)
    asyncio.run(service_.sync(SENSOR))
    assert database.prices_at(SENSOR, [clock.now]) == [0.20]


def test_later_syncs_add_only_what_is_new_and_price_new_sessions(database, clock):
    old = add_charge(database, T0)
    ha = FakeHA(by_hour(0.10))
    service_ = service(database, ha)
    asyncio.run(service_.sync(SENSOR))
    database.execute("UPDATE charges SET cost = 99 WHERE id = ?", (old,))
    new = add_charge(database, clock.now)
    ha.price_at = lambda ts: 0.50
    clock.now += 2 * HOUR + 60
    ha.now = clock.now
    asyncio.run(service_.sync(SENSOR))
    assert cost_of(database, new) == pytest.approx(10.0)
    assert cost_of(database, old) == 99  # an old session isn't worked out again every five minutes
    assert database.prices_at(SENSOR, [T0 + 50 * HOUR, clock.now]) == [0.10, 0.50]


def test_the_last_price_does_not_hold_for_ever(database, clock):
    add_charge(database, T0)
    asyncio.run(service(database, FakeHA(by_hour(0.10))).sync(SENSOR))
    assert database.prices_at(SENSOR, [clock.now + 600, clock.now + 2 * HOUR]) == [0.10, None]


def test_set_by_hand_and_billed_stay(database, clock):
    by_hand = add_charge(database, T0, cost=7.0, cost_manual=1)
    billed = add_charge(database, T0 + 10 * HOUR, cost=9.0, billed_amount=9.0, billed_currency="EUR")
    service_ = service(database, FakeHA(by_hour(0.10)))
    asyncio.run(service_.sync(SENSOR))
    database.recompute_charge_costs(0.25)
    assert (cost_of(database, by_hand), cost_of(database, billed)) == (7.0, 9.0)


def test_wrong_sensors_are_refused(database, clock):
    service_ = EnergyPrices(Config(), database, FakeHA(by_hour(0.10), unit="kWh"))
    for entity in (SENSOR, "sensor.gone", "light.lamp", "sensor.x/../y"):
        with pytest.raises(PriceSensorError):
            asyncio.run(service_.sync(entity))
    assert database.price_span(SENSOR) is None


def test_a_session_is_priced_again_once_its_place_is_known(database):
    database.upsert_tag("Home", 0.50)
    charge = add_charge(database, T0, place=None, cost=2.0)
    places = Places(database, None, False, 0.10)
    places.zones = [{"name": "Home", "lat": 52.0, "lon": 5.0, "radius": 100}]
    asyncio.run(places.fill_missing())
    assert cost_of(database, charge) == pytest.approx(10.0)


def layout7(path):
    """A database as 0.8.6 made it."""
    db = sqlite3.connect(path)
    start = SCHEMA.index("CREATE TABLE energy_prices")
    end = SCHEMA.index("INSERT INTO charge_tags")
    db.executescript((SCHEMA[:start] + SCHEMA[end:]).replace(",\n    price_entity TEXT", ""))
    db.execute("INSERT INTO cars (id, tesla_id, vin, added_at) VALUES (1, 1, 'VIN1', 0)")
    db.execute("INSERT INTO charges (car_id, start_ts, end_ts, cost) VALUES (1, 100, 200, 3.5)")
    db.execute("UPDATE charge_tags SET price_per_kwh = 0.31 WHERE name = 'Home'")
    db.execute("PRAGMA user_version = 7")
    db.commit()
    db.close()


def test_the_database_of_0_8_6_is_updated_in_place(tmp_path):
    path = tmp_path / "tesla.db"
    layout7(path)
    for _ in range(2):  # and opens normally after that
        db = Database(path)
        assert db.query_one("SELECT cost FROM charges")["cost"] == 3.5
        tag = db.list_tags()[0]
        assert (tag["name"], tag["price_per_kwh"], tag["price_entity"]) == ("Home", 0.31, None)
        assert db.price_entities() == []
        db.close()
    new, updated = Database(tmp_path / "new.db"), Database(path)
    sql = "SELECT type, name FROM sqlite_master ORDER BY 1, 2"
    assert new.query(sql) == updated.query(sql)
    assert new.query("PRAGMA table_info(charge_tags)") == updated.query("PRAGMA table_info(charge_tags)")
    old = sqlite3.connect(path)
    old.execute("PRAGMA user_version = 6")
    old.close()
    with pytest.raises(DatabaseLayoutError):
        Database(path)


def local(*args) -> int:
    return int(datetime(*args).timestamp())


def add_drive(db, start, km):
    car = db.upsert_car(1, 2, "VIN1", "Testla")
    fields = {"car_id": car, "start_ts": start, "end_ts": start + 1800, "distance_km": km, "duration_s": 1800}
    return db.insert(
        "drives", {**fields, "energy_kwh": km * 0.15, "end_place": "Work", "end_lat": 52.0, "end_lon": 5.1}
    )


def test_month_report(database):
    add_drive(database, local(2026, 10, 10, 12), 50)
    add_drive(database, local(2026, 11, 1, 0, 0), 60)
    add_drive(database, local(2026, 11, 30, 23, 59), 40)
    add_drive(database, local(2026, 12, 1, 0, 0), 999)
    add_charge(database, local(2026, 11, 5, 22), cost=5.0)
    add_charge(database, local(2026, 11, 8, 22))
    report = stats.month_report(database, 1, date(2026, 11, 1), local(2026, 12, 20), 150.0)
    assert report["totals"]["distance_km"] == 100
    assert report["change"]["distance_km"] == pytest.approx(1.0)
    assert len(report["days"]) == 30 and report["active_days"] == 2
    assert report["days"][0]["distance_km"] == 60 and report["days"][-1]["distance_km"] == 40
    assert report["price_per_kwh"] == pytest.approx(0.25) and report["unpriced_charges"] == 1
    assert (report["previous"], report["next"], report["running"]) == ("2026-10", "2026-12", False)


def test_running_month_is_compared_with_the_same_part(database):
    add_drive(database, local(2026, 11, 5, 12), 50)
    add_drive(database, local(2026, 11, 25, 12), 500)
    add_drive(database, local(2026, 12, 5, 12), 100)
    report = stats.month_report(database, 1, date(2026, 12, 1), local(2026, 12, 10), 150.0)
    assert report["running"] and report["next"] is None
    assert report["change"]["distance_km"] == pytest.approx(1.0)


def test_month_report_without_anything(database):
    report = stats.month_report(database, 1, date(2026, 11, 1), local(2026, 12, 10), 150.0)
    assert report["totals"]["drives"] == 0 and report["previous"] is None


def test_web(database, clock):
    charge = add_charge(database, T0)
    add_drive(database, local(2026, 10, 10, 12), 50)
    add_drive(database, local(2026, 11, 10, 12), 60)

    class Garage:
        monitors = {}

    async def run():
        ha = FakeHA(by_hour(0.10, 0.30))
        config = Config(cost_per_kwh=0.25)
        ui = WebUI(0, config, database, None, Garage(), None, ha, None, None, EnergyPrices(config, database, ha))
        ui.app.middlewares.clear()
        async with TestClient(TestServer(ui.app)) as client:
            bad = await client.post("/api/tags", json={"name": "Home", "price": "", "entity": "sensor.gone"})
            assert bad.status == 400 and "no such entity" in (await bad.json())["error"]
            assert database.list_tags()[0]["price_entity"] is None
            good = await client.post("/api/tags", json={"name": "Home", "price": "", "entity": SENSOR})
            assert good.status == 200
            assert cost_of(database, charge) == pytest.approx(4.0)
            detail = await (await client.get(f"/api/charges/{charge}")).json()
            assert detail["charge"]["price_entity"] == SENSOR
            assert detail["prices"][0] == 0.10 and detail["prices"][-1] == 0.30
            # By hand, and back to the calculated cost
            await client.patch(f"/api/charges/{charge}", json={"cost": 1})
            assert cost_of(database, charge) == 1
            await client.patch(f"/api/charges/{charge}", json={"cost": ""})
            assert cost_of(database, charge) == pytest.approx(4.0)
            # Changing only the fixed price keeps the sensor; an empty entity removes it
            await client.post("/api/tags", json={"name": "Home", "price": 0.5})
            assert database.list_tags()[0]["price_entity"] == SENSOR
            await client.post("/api/tags", json={"name": "Home", "price": 0.5, "entity": ""})
            assert cost_of(database, charge) == pytest.approx(10.0)

            everything = await client.get("/api/export/drives.csv?car=1")
            assert len((await everything.text()).splitlines()) == 3
            assert 'filename="tesla-drives.csv"' in everything.headers["Content-Disposition"]
            start, end = local(2026, 11, 1), local(2026, 12, 1)
            november = await client.get(f"/api/export/drives.csv?car=1&from={start}&to={end}")
            assert len((await november.text()).splitlines()) == 2
            assert (await client.get("/api/stats/month?car=1&month=2026-11")).status == 200
            assert (await client.get("/api/stats/month?car=1&month=nonsense")).status == 400
            assert "Monthly report" in await (await client.get("/month?car=1")).text()

    asyncio.run(run())
