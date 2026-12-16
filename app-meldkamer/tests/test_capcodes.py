"""Capcodes are 7 digits everywhere, whether they come from the decoder (9 digits), a list or the user."""

import json
import sqlite3
from types import SimpleNamespace

import pytest

from src import capcode_import, default_data
from src.database import Database
from src.message_fields import normalize_capcode
from src.parser import Parser
from src.processor import MessageProcessor
from src.sensor_manager import SensorManager, load_sensors_from_config

LINE = "FLEX|2026-12-16 10:00:00|1600/2/K/A|10|000100001 002029568|ALN|P 1 Woningbrand"


@pytest.fixture
def db(tmp_path):
    database = Database(str(tmp_path / "meldkamer.sqlite3"))
    yield database
    database.close()


@pytest.mark.parametrize(
    ("given", "expected"),
    [("000100001", "0100001"), ("0100001", "0100001"), ("100001", "0100001"), (" 002029568 ", "2029568"), ("x1", "x1")],
)
def test_normalize(given, expected):
    assert normalize_capcode(given) == expected


def test_message_has_seven_digits_and_keeps_the_raw_line(db):
    db.add_capcode("0100001", "Brandweer", "Haaglanden", description="Korpsalarm")
    msg = Parser(db).parse(LINE)
    assert msg.capcodes == ["0100001", "2029568"]
    assert msg.receivers == "Korpsalarm (0100001)" and msg.discipline == "Brandweer"
    assert msg.raw_message == LINE


@pytest.mark.parametrize("written", ["0100001", "000100001"])
def test_either_notation_is_stored_and_found(db, written):
    db.import_capcodes_csv(f"capcode,discipline\n{written},Brandweer\n")
    assert not db.add_capcode(written)  # the same one
    assert [c["capcode"] for c in db.list_capcodes(search=written)["items"]] == ["0100001"]
    db.add_ignore_capcode(written)
    assert db.get_all_ignore_capcodes() == ["0100001"]
    db.update_ignore_capcode(db.list_ignore_capcodes(search=written)["items"][0]["id"], "002029568")
    assert db.get_all_ignore_capcodes() == ["2029568"]


def test_ignored_capcodes_drop_the_message(db):
    msg = Parser(db).parse(LINE)
    processor = SimpleNamespace(_ignore_text=[], _ignore_capcodes=["0100001"])
    assert not MessageProcessor._should_ignore(processor, msg)
    processor._ignore_capcodes.append("2029568")
    assert MessageProcessor._should_ignore(processor, msg)


def test_bommel_import(db, monkeypatch):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b'"0100001";"Brandweer";"Amsterdam-Amstelland";"Aalsmeer";"Bevelvoerders";""\n'

    monkeypatch.setattr(capcode_import.urllib.request, "urlopen", lambda *a, **k: Response())
    extra = len(default_data.read("capcode_names"))
    assert capcode_import.import_all_capcodes(db)["imported"] == 1 + extra
    assert Parser(db).parse(LINE).receivers == "Bevelvoerders (0100001)"


def row(capcode, description, discipline="Brandweer"):
    return {
        "capcode": capcode,
        "discipline": discipline,
        "region": "Haaglanden",
        "location": "",
        "description": description,
        "remark": "",
    }


def test_corrections_keep_your_own_rows(db):
    listed = [row("1500001", "old name"), row("1500002", "old name"), row("1500003", "same")]
    assert db.import_capcode_list(listed, []) == 3
    db.update_capcode("1500002", "Politie", "Haaglanden", "", "my name", "")
    assert db.import_capcode_list(listed, [row("1500001", "new"), row("1500002", "new"), row("1500009", "extra")]) == 2
    names = {c["capcode"]: c["description"] for c in db.list_capcodes()["items"]}
    assert names == {"1500001": "new", "1500002": "my name", "1500003": "same", "1500009": "extra"}
    assert db.import_capcode_list(listed, [row("1500001", "new"), row("1500009", "extra")]) == 0


def test_capcode_details(db):
    db.add_capcode("0100001", "Brandweer", description="Korpsalarm")
    details = db.capcode_details({"0100001", "0999999"})
    assert list(details) == ["0100001"] and details["0100001"]["discipline"] == "Brandweer"


@pytest.mark.parametrize("written", ["0100001", "000100001", "100001"])
def test_sensor_filter(db, written):
    sensors = load_sensors_from_config([{"name": "Post", "capcodes": written}])
    assert sensors[0].filters.capcodes == [written]
    manager = SensorManager(sensors)
    assert [s.name for s in manager.get_matching_sensors(Parser(db).parse(LINE))] == ["Post"]


@pytest.fixture
def old_database(tmp_path):
    """A database as 1.4.19 left it: capcodes in 9 digits."""
    path = str(tmp_path / "old.sqlite3")
    Database(path).close()
    conn = sqlite3.connect(path)
    conn.executemany(
        "INSERT INTO capcodes (capcode, description) VALUES (?, ?)",
        [("000100001", "Korpsalarm"), ("000100004", "From Bommel"), ("0100004", "By hand")],
    )
    conn.executemany(
        "INSERT INTO ignore_capcodes (capcode, enabled) VALUES (?, ?)",
        [("000100001", 1), ("000200001", 0), ("0300001", 0), ("000300001", 1)],
    )
    conn.execute(
        "INSERT INTO messages (timestamp, body, raw_message, capcodes, receivers) VALUES (?, ?, ?, ?, ?)",
        ("2026-12-01T10:00:00", "P 1 bon 000123456", LINE, json.dumps(["000100001"]), "Alarm (000999999) (000100001)"),
    )
    conn.execute("INSERT INTO messages (timestamp, body) VALUES ('2026-12-01T11:00:00', 'No capcodes')")
    conn.execute("PRAGMA user_version = 0")
    conn.commit()
    conn.close()
    return path


def check_converted(db):
    assert {c["capcode"]: c["description"] for c in db.list_capcodes()["items"]} == {
        "0100001": "Korpsalarm",
        "0100004": "By hand",
    }
    ignored = {c["capcode"]: c["enabled"] for c in db.list_ignore_capcodes()["items"]}
    assert ignored == {"0100001": 1, "0200001": 0, "0300001": 1}
    without, message = db.list_messages()["items"]
    assert message["capcodes"] == ["0100001"] and message["body"] == "P 1 bon 000123456" and without["capcodes"] == []
    row = db.cursor.execute("SELECT raw_message, receivers FROM messages WHERE raw_message IS NOT NULL").fetchone()
    assert row["raw_message"] == LINE and row["receivers"] == "Alarm (000999999) (0100001)"


def test_an_older_database_is_converted_once(old_database):
    db = Database(old_database)
    check_converted(db)
    db.close()
    db = Database(old_database)
    check_converted(db)
    assert db.cursor.execute("PRAGMA user_version").fetchone()[0] == 1
    db.close()


def test_a_restored_older_backup_is_converted(db, old_database):
    db.replace_with(old_database)
    check_converted(db)
