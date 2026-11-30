"""Parking loss, charging cost by type, DC speed, consumption factors, the checks and the battery report."""

import pytest

from src import stats

T0 = 1_700_000_000
HOUR = 3600
DAY = 86400
LAT, LON = 52.0844, 5.1109


@pytest.fixture
def car(database):
    return database.upsert_car(1, 2, "5YJ3E7EA0NF000001", "car")


def _drive(db, car, start, end, range_from, range_to, distance=10.0, energy=1.5, **extra):
    columns = {
        "car_id": car,
        "start_ts": start,
        "end_ts": end,
        "start_range_km": range_from,
        "end_range_km": range_to,
        "distance_km": distance,
        "duration_s": end - start,
        "energy_kwh": energy,
        "end_place": "Somewhere",
        **extra,
    }
    names = ", ".join(columns)
    db.execute(f"INSERT INTO drives ({names}) VALUES ({', '.join('?' * len(columns))})", tuple(columns.values()))


def _charge(db, car, start, kind="AC", lat=LAT, lon=LON, cost=None, used=None, added=10.0, **extra):
    columns = {
        "car_id": car,
        "start_ts": start,
        "end_ts": start + HOUR,
        "kind": kind,
        "lat": lat,
        "lon": lon,
        "cost": cost,
        "energy_used_kwh": used,
        "energy_added_kwh": added,
        "start_range_km": 100.0,
        "end_range_km": 150.0,
        **extra,
    }
    names = ", ".join(columns)
    return db.execute(
        f"INSERT INTO charges ({names}) VALUES ({', '.join('?' * len(columns))})", tuple(columns.values())
    )


def _state(db, car, state, start, end):
    db.execute("INSERT INTO states (car_id, state, start_ts, end_ts) VALUES (?, ?, ?, ?)", (car, state, start, end))


def test_parks_from_one_hour_to_thirty_days(database, car):
    # Stops of 30 minutes (too short), 2 hours, and 40 days (too long)
    _drive(database, car, T0, T0 + HOUR, 300, 290)
    _drive(database, car, T0 + HOUR + 1800, T0 + 2 * HOUR + 1800, 289, 280)
    _drive(database, car, T0 + 4 * HOUR + 1800, T0 + 5 * HOUR, 276, 270)
    _drive(database, car, T0 + 5 * HOUR + 40 * DAY, T0 + 6 * HOUR + 40 * DAY, 200, 190)
    rows = stats.parks(database, car, T0, T0 + 60 * DAY)
    assert [(r["end_ts"] - r["start_ts"], r["lost_km"]) for r in rows] == [(2 * HOUR, 4.0)]


def test_parking_by_sleep_and_per_day(database, car):
    # Two 10-hour parks: one asleep all night losing 1 km, one awake losing 9 km
    _drive(database, car, T0, T0 + HOUR, 300, 290)
    _drive(database, car, T0 + 11 * HOUR, T0 + 12 * HOUR, 289, 280)
    _drive(database, car, T0 + 22 * HOUR, T0 + 23 * HOUR, 271, 260)
    _state(database, car, "asleep", T0 + HOUR, T0 + 11 * HOUR)
    _state(database, car, "online", T0 + 12 * HOUR, T0 + 22 * HOUR)
    _charge(database, car, T0 - 10 * DAY, cost=3.0, used=10.0)
    result = stats.parking(database, car, T0, T0 + DAY, T0 + DAY, 150.0, 75.0)
    assert result["parks"] == 2
    assert result["lost_km"] == pytest.approx(10.0)
    assert result["km_per_day"] == pytest.approx(10.0 / 20 * 24)
    assert result["asleep_share"] == pytest.approx(0.5)
    groups = {g["group"]: g for g in result["by_sleep"]}
    assert groups["asleep"]["km_per_day"] == pytest.approx(1.0 / 10 * 24)
    assert groups["awake"]["km_per_day"] == pytest.approx(9.0 / 10 * 24)
    assert groups["partly"]["parks"] == 0
    # 10 km at 150 Wh/km is 1.5 kWh, at the 0.30 a kWh paid
    assert result["cost"] == pytest.approx(0.45)
    assert sum(d["lost_km"] for d in result["days"]) == pytest.approx(10.0)
    assert result["worst"][0]["lost_km"] == pytest.approx(9.0)


def test_charging_cost_by_type_and_dc_speed(database, car):
    _charge(database, car, T0, cost=2.5, used=11.0, added=10.0)
    _charge(database, car, T0 + DAY, lat=52.2, lon=5.3, cost=5.0, used=10.0, added=10.0)
    for n, power in enumerate((100.0, 140.0)):
        charge_id = _charge(
            database,
            car,
            T0 + (2 + n) * DAY,
            kind="DC",
            lat=52.3,
            lon=5.4,
            cost=6.0,
            added=20.0,
            place="Supercharger",
            charger_brand="Tesla",
        )
        for i, soc in enumerate(range(5, 90, 5)):
            database.execute(
                "INSERT INTO charge_samples (charge_id, ts, soc, power_kw) VALUES (?, ?, ?, ?)",
                (charge_id, T0 + i * 60, soc, power),
            )
    result = stats.charging(database, car, T0, T0 + 10 * DAY)
    types = {t["type"]: t for t in result["types"]}
    assert types.keys() == {"ac", "dc"}
    assert types["ac"]["cost"] == 7.5
    assert types["dc"]["cost"] == 12.0
    assert result["lost_kwh"] == pytest.approx(1.0)
    assert result["lost_cost"] == pytest.approx(2.5 / 11.0)
    assert result["dc_speed"] == [
        pytest.approx({"place": "Supercharger", "lat": 52.3, "lon": 5.4, "charges": 2, "kw": 120.0})
    ]
    assert {p["soc"]: p["tesla"] for p in result["dc_curve"]}[50] == pytest.approx(120.0)
    periods = stats.periods(database, car, "month", T0, T0 + 10 * DAY)
    assert sum(p["cost_ac"] or 0 for p in periods) == 7.5
    assert sum(p["cost_dc"] or 0 for p in periods) == 12.0


def test_consumption_factors(database, car):
    for n in range(3):
        # Short city trips at 25 km/h, 250 Wh/km; long motorway trips at 100 km/h, 180 Wh/km
        _drive(
            database,
            car,
            T0 + n * DAY,
            T0 + n * DAY + 720,
            0,
            0,
            distance=5.0,
            energy=1.25,
            speed_avg_kmh=25,
            ascent_m=10,
            descent_m=10,
        )
        _drive(
            database,
            car,
            T0 + n * DAY + 3600,
            T0 + n * DAY + 7200,
            0,
            0,
            distance=100.0,
            energy=18.0,
            speed_avg_kmh=100,
            ascent_m=2000,
            descent_m=100,
        )
    result = stats.consumption_factors(database, car, T0, T0 + 5 * DAY)
    speed = {b["lo"]: b["consumption_wh_km"] for b in result["speed"]}
    assert speed[None] == pytest.approx(250.0)
    assert speed[90] == pytest.approx(180.0)
    hills = {b["band"]: b for b in result["hills"]}
    assert hills["flat"]["drives"] == 3
    assert hills["steep"]["drives"] == 3
    assert result["average"]["consumption_wh_km"] == pytest.approx(57.75 / 315 * 1000)


def test_checks(database, car):
    now = T0 + 100 * DAY
    _charge(database, car, now - DAY, cost=None, used=10.0, added=8.0)
    checks = stats.checks(database, car, now)
    assert checks["unpriced"] == {"value": 1, "flag": True}
    assert checks["efficiency"]["flag"] is True
    assert checks["estimate"]["flag"] is True  # never measured
    assert checks["parking"]["value"] is None
    assert checks["flagged"] == 3


def test_battery_report_has_no_places_or_costs(database, car):
    for n in range(6):
        _charge(database, car, T0 + n * DAY, cost=4.0, capacity_kwh=75.0, start_soc=30, end_soc=80, place="Home")
    _drive(database, car, T0, T0 + HOUR, 300, 290, end_odometer_km=12345.0)
    result = stats.report(database, car, T0 + 10 * DAY, 150.0)
    assert result["battery"]["capacity_kwh"] == pytest.approx(75.0)
    assert result["battery"]["reliability"]["level"] == "high"
    assert result["usage"]["full_cycles"] == pytest.approx(60 / 75)
    assert result["car"]["odometer_km"] == 12345.0
    text = repr(result)
    assert "'Home'" not in text and "'cost'" not in text and "'lat'" not in text
