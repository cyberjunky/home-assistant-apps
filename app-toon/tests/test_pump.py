"""The flame and the pump, from the boiler's status flags."""

import time

import pytest

from src.config import Config
from src.database import Database
from src.metrics import boiler_flags
from src.monitor import ToonMonitor
from src.mqtt import PUBLISHED, state_payload
from src.stats import Stats, codes_with_flame


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "t.db")
    yield database
    database.close()


def monitor(db):
    return ToonMonitor(Config(ssh_host="x", ssh_password="x"), db, None)


@pytest.mark.parametrize(
    ("flags", "flame", "pump"),
    # 2 and 10 as seen on a real boiler; 14 is hot water while heating is asked for
    [(0, 0, 0), (2, 0, 1), (10, 1, 1), (12, 1, 0), (14, 1, 0), (1, 0, 0)],
)
def test_flags(flags, flame, pump):
    assert boiler_flags(flags) == {"flame": flame, "pump": pump}


def test_pump_is_unknown_until_the_boiler_reports_flags(db):
    m = monitor(db)
    m.values["slave_state"] = 0
    m._derive_flags()
    assert "pump" not in m.values and "flame" not in m.values
    m.set_value("slave_state", "2", 1000)
    m._derive_flags()
    assert (m.values["pump"], m.values["flame"]) == (1, 0)
    m.set_value("slave_state", "0", 2000)
    m._derive_flags(time.time() + 61)
    assert m.values["pump"] == 0
    payload = state_payload(m)
    assert (payload["pump"], payload["flame"]) == ("OFF", "OFF")
    assert {"pump", "flame"} <= {metric.key for metric in PUBLISHED}
    db.flush()
    # After a restart in summer it's still known that this boiler reports them
    assert monitor(db)._has_flags


def test_history_comes_from_the_stored_flags(db):
    now = int(time.time()) // 600 * 600
    for ago, flags in ((400, 0), (300, 2), (200, 10), (100, 12)):
        db.record("slave_state", now - ago, flags)
    data = db.history(["pump", "flame"], now - 500, now)
    assert [v for _, v in data["pump"]] == [0, 1, 1, 0]
    assert [v for _, v in data["flame"]] == [0, 0, 1, 1]
    # Averaged flags mean nothing, so nothing from the hourly values
    assert db.history(["pump"], now - 30 * 86400, now)["pump"] == []


def test_codes_without_a_flame_are_off():
    codes = [(0, 1), (1000, 1), (2000, 0)]
    assert codes_with_flame(codes, []) == codes
    assert codes_with_flame(codes, [(0, 10), (500, 2), (1500, 10)]) == [
        (0, 1),
        (500, 0),
        (1000, 0),
        (1500, 1),
        (2000, 0),
    ]
    # A boiler without flags, and flags too old to go by
    assert codes_with_flame(codes, [(0, 0)]) == codes
    assert codes_with_flame([(0, 1), (5000, 1)], [(0, 2)])[-1] == (5000, 1)


def test_burner_time_leaves_out_the_waiting(tmp_path, db):
    now = int(time.time())
    start = now - 1500
    for ts in range(start, now + 1, 300):
        db.record("burner_code", ts, 1)
    for ts, flags in ((start, 10), (start + 600, 2), (start + 1200, 10)):
        db.record("slave_state", ts, flags)
    db.flush()
    stats = Stats(db.path)
    connection = stats._connect()
    segments, runs, _ = stats._burner(connection, start, now)
    connection.close()
    assert sum(b - a for a, b, _ in segments) == 900
    assert len(runs) == 2


def test_the_pump_runs_on_for_a_minute(db):
    m = monitor(db)
    m.values["slave_state"] = 10
    m._derive_flags(1000)
    m._derive_flags(5000)
    m.values["slave_state"] = 0
    m._derive_flags(5010)
    assert (m.values["pump"], m.values["flame"]) == (1, 0)
    m._derive_flags(5059)
    assert m.values["pump"] == 1
    m._derive_flags(5061)
    assert m.values["pump"] == 0


def test_no_running_on_when_hot_water_takes_over(db):
    m = monitor(db)
    m.values["slave_state"] = 10
    m._derive_flags(1000)
    for now, flags in ((1005, 12), (1010, 0)):
        m.values["slave_state"] = flags
        m._derive_flags(now)
        assert m.values["pump"] == 0
