"""Group codes, and what an unknown capcode's number says (issue #327)."""

import pytest

from src import capcode_ranges, default_data
from src.database import Database
from src.parser import Parser

BOMMEL_GROUP = {
    "capcode": "2029568",
    "discipline": "Brandweer",
    "region": "Landelijk",
    "location": "",
    "description": "Groepscode Group-1",
    "remark": "",
}


@pytest.fixture
def db(tmp_path):
    database = Database(str(tmp_path / "t.sqlite3"))
    yield database
    database.close()


def parse(db, *capcodes):
    codes = " ".join(c.zfill(9) for c in capcodes)
    return Parser(db).parse(f"FLEX|2026-12-21 10:00:00|1600/2/K/A|10.120|{codes}|ALN|A1 test")


def test_group_numbers():
    assert [capcode_ranges.group_number(c) for c in ("2029567", "2029568", "2029583", "2029584", "x")] == [
        None,
        1,
        16,
        None,
        None,
    ]
    listed = [r for r in default_data.read("capcode_names") if capcode_ranges.group_number(r["capcode"])]
    assert [r["description"] for r in listed] == [f"Groepscode {n}" for n in range(1, 17)]
    assert not any(r["discipline"] or r["region"] for r in listed)


def test_a_group_code_gives_no_discipline_or_region_whatever_the_list_says(db):
    db.import_capcode_list([BOMMEL_GROUP], [])
    db.add_capcode("0420060", "Ambulance", "Groningen", description="Ambulance")
    msg = parse(db, "2029568", "0420060")
    assert (msg.discipline, msg.region) == ("Ambulance", "Groningen")


def test_an_unknown_capcode_goes_by_its_number(db):
    msg = parse(db, "2029570", "1520999")
    assert (msg.discipline, msg.region) == ("Ambulance", "Haaglanden")
    assert parse(db, "1735001").discipline == "KNRM"
    assert parse(db, "0999999").discipline == ""


def test_the_table_goes_before_the_number(db):
    db.add_capcode("0106601", "KNRM", "Kennemerland", description="Reddingboot")
    assert parse(db, "0106601").discipline == "KNRM"


def test_existing_databases_are_corrected_once(tmp_path):
    path = str(tmp_path / "old.sqlite3")
    old = Database(path)
    old.import_capcode_list([BOMMEL_GROUP], [])
    old.add_capcode("2029569", "Brandweer", description="my own name")
    old._conn.execute("PRAGMA user_version = 1")
    old.close()
    db = Database(path)
    first, second = db.find_capcode("2029568"), db.find_capcode("2029569")
    assert (first["description"], first["discipline"], first["region"]) == ("Groepscode 1", "", "")
    assert (second["description"], second["discipline"]) == ("my own name", "Brandweer")
    # Whatever the row says, a message to it gets no discipline of it
    assert parse(db, "2029569").discipline == ""
    db.close()


def test_your_own_range(db):
    db.save_lookup("capcode_ranges", {"prefix": "15209", "discipline": "GHOR", "region": ""})
    assert parse(db, "1520999").discipline == "GHOR"
    assert parse(db, "1520888").discipline == "Ambulance"


def test_an_empty_table_stays_empty(db):
    assert db.list_capcodes()["total"] == 0


def test_a_new_import_keeps_the_corrections(db):
    corrections = default_data.read("capcode_names")
    db.import_capcode_list([BOMMEL_GROUP], corrections)
    assert db.find_capcode("2029568")["description"] == "Groepscode 1"
    assert db.import_capcode_list([BOMMEL_GROUP], corrections) == 0


def test_a_restored_older_backup_is_corrected(tmp_path, db):
    path = str(tmp_path / "backup.sqlite3")
    old = Database(path)
    old.import_capcode_list([BOMMEL_GROUP], [])
    old._conn.execute("PRAGMA user_version = 1")
    old.close()
    db.replace_with(path)
    assert db.find_capcode("2029568")["discipline"] == ""
    assert parse(db, "1520999").region == "Haaglanden"


@pytest.mark.parametrize("table", Database.LOOKUP_TABLES)
def test_every_list_can_be_cleared(db, table):
    assert db.clear_table(table) > 0
    assert db.list_lookup(table)["total"] == 0
