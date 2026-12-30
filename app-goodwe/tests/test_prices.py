"""The contracts and what a day costs and saves with them."""

import json
from datetime import date, datetime

import pytest

from src.config import Config
from src.database import Database
from src.plan import Battery, expect, spare_kwh, sun_at
from src.prices import Prices, clean_contract, parse_prices, rates

FLAT = {"start": "2026-01-01", "electricity_normal": 0.30, "return_normal": 0.08}
TWO = {"start": "2026-01-01", "electricity_normal": 0.30, "electricity_low": 0.20, "low_from": 23, "low_to": 7}
WED, SAT = date(2026, 6, 3), date(2026, 6, 6)


def hours(**at):
    """24 hours of flows, with those given as h12={...}."""
    return [at.get(f"h{h}", {}) for h in range(24)]


def test_two_rates_by_hour_and_weekend():
    c = clean_contract(TWO)
    assert rates(c, WED, 12)[0] == 0.30
    assert rates(c, WED, 23)[0] == rates(c, WED, 6)[0] == 0.20
    assert rates(c, WED, 7)[0] == 0.30
    assert rates(c, SAT, 12)[0] == 0.20
    assert rates({**c, "low_weekend": False}, SAT, 12)[0] == 0.30


def test_no_return_price_is_net_metering_and_the_cost_comes_off():
    c = clean_contract({**TWO, "return_cost": 0.06})
    assert rates(c, WED, 12) == (0.30, pytest.approx(0.24))
    assert rates(c, WED, 2) == (0.20, pytest.approx(0.14))
    assert rates(clean_contract({**FLAT, "return_cost": 0.10}), WED, 12)[1] == pytest.approx(-0.02)


def test_return_price_per_tariff():
    c = clean_contract({**TWO, "return_normal": 0.08, "return_low": 0.05})
    assert (rates(c, WED, 12)[1], rates(c, WED, 2)[1]) == (0.08, 0.05)
    assert rates(clean_contract({**TWO, "return_normal": 0.08}), WED, 2)[1] == 0.08
    assert rates(clean_contract({**TWO, "return_normal": 0}), WED, 12)[1] == 0  # zero is a price, not empty


@pytest.mark.parametrize(
    "bad",
    [
        {"electricity_normal": 0.3},
        {"start": "2026-01-01"},
        {"start": "1-1-2026", "electricity_normal": 0.3},
        {"start": "2026-01-01", "electricity_normal": "x"},
        {"start": "2026-01-01", "electricity_normal": 29.6},
        {"start": "2026-01-01", "electricity_normal": "nan"},
        {"start": "2026-01-01", "electricity_normal": 0.3, "low_from": 24},
    ],
)
def test_an_entry_that_is_not_right_is_refused(bad):
    with pytest.raises(ValueError, match="prices: "):
        parse_prices([bad])


def test_the_contract_of_a_day_is_the_last_one_started():
    p = Prices(parse_prices([{**FLAT, "start": "2027-02-01", "electricity_normal": 0.4}, FLAT]))
    assert p.contract(date(2025, 12, 31)) is None
    assert p.at(datetime(2027, 1, 31, 23))[0] == 0.30
    assert p.at(datetime(2027, 2, 1, 0))[0] == 0.40
    with pytest.raises(ValueError, match="same day"):
        parse_prices([FLAT, FLAT])


def test_the_prices_come_from_the_options(tmp_path):
    options = tmp_path / "options.json"
    options.write_text(json.dumps({"inverter": {"host": "x"}, "prices": [FLAT], "currency": "GBP"}))
    config = Config.from_options_file(options)
    assert config.prices[0]["electricity_normal"] == 0.30 and config.currency == "GBP"
    options.write_text(json.dumps({"inverter": {"host": "x"}}))
    assert Config.from_options_file(options).prices == []


def test_paid_and_saved_add_up_to_a_house_without_either():
    p = Prices(parse_prices([FLAT]))
    flows = hours(
        h12={"solar_load": 1.0, "solar_batt": 2.0, "solar_grid": 0.5},
        h19={"batt_load": 1.8, "grid_load": 0.2},
    )
    m = p.day_money("2026-06-03", flows)
    assert m["paid"] == pytest.approx(0.2 * 0.30 - 0.5 * 0.08)
    assert m["saved_solar"] == pytest.approx(1.0 * 0.30 + 2.5 * 0.08)
    assert m["saved_battery"] == pytest.approx(1.8 * 0.30 - 2.0 * 0.08)
    assert m["without"] == pytest.approx(3.0 * 0.30)  # the house used 3 kWh


def test_solar_that_could_not_be_fed_back_costs_the_battery_nothing():
    p = Prices(parse_prices([FLAT]))
    m = p.day_money(
        "2026-06-03", hours(h12={"solar_batt": 2.0, "batt_free": 2.0, "curtailed": 1.0}, h19={"batt_load": 1.8})
    )
    assert m["saved_battery"] == pytest.approx(1.8 * 0.30) and m["saved_solar"] == 0
    assert m["missed"] == pytest.approx(0.08)
    assert m["without"] == pytest.approx(1.8 * 0.30)


def test_charging_from_the_grid_counts_against_the_battery():
    p = Prices(parse_prices([FLAT]))
    m = p.day_money("2026-06-03", hours(h11={"grid_batt": 4.0}, h19={"batt_load": 3.4}))
    assert m["paid"] == pytest.approx(1.2) and m["saved_battery"] == pytest.approx((3.4 - 4.0) * 0.30)


def test_days_without_price_or_flows_are_left_out():
    assert Prices().total([{"date": "2026-06-03", "flows_by_hour": hours(h1={"grid_load": 1})}]) is None
    p = Prices(parse_prices([FLAT]))
    rows = [
        {"date": "2025-06-03", "flows_by_hour": hours(h1={"grid_load": 1})},
        {"date": "2026-06-03", "flows_by_hour": None},
        {"date": "2026-06-04", "flows_by_hour": hours(h1={"grid_load": 1})},
    ]
    total = p.total(rows)
    assert total["days"] == 1 and total["paid"] == 0.30


def test_the_database_keeps_the_flows_per_hour_and_fills_old_days(tmp_path):
    db = Database(tmp_path / "g.db")
    noon = int(datetime(2026, 6, 3, 12).timestamp())
    rows = [
        (noon + i, json.dumps({"ppv": 3000, "pgrid": 0, "load_ptotal": 1000, "zero_export": 1}))
        for i in range(0, 3600, 20)
    ]
    db.con.executemany("INSERT INTO snapshots (ts, data) VALUES (?, ?)", rows)
    db.con.execute("INSERT INTO daily_summary (date, e_day, soc_max) VALUES ('2026-06-03', 3.3, 100)")
    db.con.commit()
    assert db.days_without_flows() == ["2026-06-03"] and db.last_full_day() == "2026-06-03"
    db.fill_flows("2026-06-03")
    row = db.day_row("2026-06-03")
    assert row["e_day"] == 3.3 and db.days_without_flows() == []
    flow = row["flows_by_hour"][12]
    assert flow["solar_load"] == pytest.approx(1.0, rel=0.02)
    assert flow["solar_batt"] == flow["batt_free"] == pytest.approx(2.0, rel=0.02)
    assert not row["flows_by_hour"][13]
    db.close()


# ----------------------------------------------------------------------
# The rest of the day
# ----------------------------------------------------------------------
NOW = datetime(2026, 6, 3, 10, 5)


def sun(watts, start=10, end=16):
    return [{"ts": int(NOW.replace(hour=h, minute=0).timestamp()), "watts": watts} for h in range(start, end + 1)]


def test_the_sun_fills_the_battery_and_the_rest_is_left():
    rows = expect(NOW, 20, Battery(5.0, 20), [500.0] * 96, sun(2500), lambda when, soc: False)
    assert rows[0]["ts"] == int(NOW.replace(minute=15).timestamp())
    assert datetime.fromtimestamp(rows[-1]["ts"]).strftime("%H:%M") == "23:45"
    assert max(r["soc"] for r in rows) == 100
    # 5.75 h x 2 kW, less the 4 kWh that fits
    assert spare_kwh(rows) == pytest.approx(5.75 * 2 - 4 / 0.92, abs=0.6)
    assert any(r["state"] == "discharge" for r in rows) and rows[-1]["soc"] == pytest.approx(20, abs=0.1)


def test_a_held_battery_stays_and_an_empty_one_stops_at_its_floor():
    held = expect(NOW, 60, Battery(5.0, 20), [500.0] * 96, [], lambda when, soc: True)
    assert {r["state"] for r in held} == {"hold"} and held[-1]["soc"] == 60
    empty = expect(NOW, 20, Battery(5.0, 20), [500.0] * 96, [], lambda when, soc: True)
    assert {r["state"] for r in empty} == {"idle"}
    free = expect(NOW, 60, Battery(5.0, 20), [500.0] * 96, [], lambda when, soc: False)
    assert free[-1]["soc"] == pytest.approx(20, abs=0.1) and free[-1]["state"] == "idle"


def test_a_full_charge_in_the_forecast():
    rows = expect(NOW, 20, Battery(5.0, 20, 1000), [300.0] * 96, [], lambda when, soc: False)
    assert rows[0]["state"] == "charge_grid" and max(r["soc"] for r in rows) == 100
    assert rows[-1]["state"] == "discharge"


def test_no_profile_or_capacity_gives_nothing():
    assert expect(NOW, 20, Battery(0, 20), [500.0] * 96, [], lambda *a: False) == []
    assert expect(NOW, 20, Battery(5, 20), [], [], lambda *a: False) == []
    assert sun_at([], 5) == 0


def test_import_and_export_of_today_are_not_swapped(tmp_path):
    db = Database(tmp_path / "g.db")
    db.insert_snapshot({"ppv": 0, "e_day_imp": 5.0, "e_day_exp": 0.4, "battery_soc": 20})
    row = db.day_row(date.today().isoformat())
    assert (row["e_day_imp"], row["e_day_exp"]) == (5.0, 0.4)
    db.close()


def test_charging_from_the_grid_does_not_lower_self_sufficiency(tmp_path):
    db = Database(tmp_path / "g.db")
    day = {"ppv": 0, "battery_soc": 50}
    at = lambda h, m=0: int(datetime(2026, 6, 3, h, m).timestamp())  # noqa: E731
    rows = [(at(10) + i, {**day, "ppv": 1000, "pgrid": 0, "load_ptotal": 1000}) for i in range(0, 3601, 60)]
    rows += [(at(12) + i, {**day, "pgrid": 3000, "load_ptotal": 1000}) for i in range(0, 3601, 60)]
    db.con.executemany("INSERT INTO snapshots (ts, data) VALUES (?, ?)", [(t, json.dumps(d)) for t, d in rows])
    db.update_derived("2026-06-03", True)
    row = db.periods("day", "2026-06-03", "2026-06-04")[0]
    assert row["e_grid_bat_day"] == pytest.approx(2, abs=0.05)
    assert row["self_sufficiency"] == pytest.approx(50, abs=1)  # half the house on solar, half on the grid
    # In the evening the battery runs the house: on energy from the grid, so that is no gain
    more = [(at(20) + i, {**day, "pgrid": 0, "load_ptotal": 1000}) for i in range(0, 3601, 60)]
    db.con.executemany("INSERT INTO snapshots (ts, data) VALUES (?, ?)", [(t, json.dumps(d)) for t, d in more])
    db.update_derived("2026-06-03", True)
    assert db.summary("2026-06-03", "2026-06-04")["self_sufficiency"] == pytest.approx(33.3, abs=1)
    db.close()
