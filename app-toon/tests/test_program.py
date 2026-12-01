"""The presets and the week program: read and stored as the Toon's own screen does, with its limits."""

import asyncio
import json
import re

import pytest
from aiohttp.test_utils import TestClient, TestServer

from src import control
from src.boxtalk import BoxTalkClient, ConfigRefused
from src.config import Config
from src.database import Database
from src.monitor import ToonMonitor
from src.webui import WebUI

from .test_toon import FakeWriter

STATES = (
    "<device><states>"
    + "".join(
        f"<state><id>{i}</id><tempValue>{t}</tempValue><dhw>1</dhw></state>"
        for i, t in enumerate((2100, 1950, 1650, 1600, 600))
    )
    + "</states><package>happ_thermstat</package><uuid>u1</uuid><type>states</type><name>thermostatStates</name>"
    "<internalAddress>thermostatStates</internalAddress><visibility>0</visibility><statesSaved>1</statesSaved></device>"
)


def entry(start, end, state):
    (sd, sh, sm), (ed, eh, em) = start, end
    return (
        '<entry type="weekly_recurring"><type>weekly_recurring</type>'
        f"<startMin>{sm}</startMin><startHour>{sh}</startHour><startDayOfWeek>{sd}</startDayOfWeek>"
        f"<targetState>{state}</targetState><endMin>{em}</endMin><endHour>{eh}</endHour><endDayOfWeek>{ed}</endDayOfWeek></entry>"
    )


HOLIDAY_ENTRY = (
    '<entry type="holiday"><type>holiday</type><startTimeT>1</startTimeT><targetState>4</targetState></entry>'
)
# Sunday is day 0 on the Toon: home from Monday 07:00, sleep from Sunday 22:30
PROGRAM = (
    "<device><schedule>"
    + entry((1, 7, 0), (0, 22, 30), 1)
    + entry((0, 22, 30), (1, 7, 0), 2)
    + HOLIDAY_ENTRY
    + "</schedule><package>happ_thermstat</package><uuid>u2</uuid><type>program</type>"
    "<internalAddress>thermostatProgram</internalAddress><visibility>1</visibility></device>"
)
WEEK = [{"day": 0, "minute": 420, "state": 1}, {"day": 6, "minute": 1350, "state": 2}]


def test_presets_are_read_and_written_in_hundredths():
    assert control.read_presets(STATES) == {0: 21.0, 1: 19.5, 2: 16.5, 3: 16.0, 4: 6.0}
    changed = control.write_presets(STATES, {0: 21.5, 3: 15.0})
    assert control.read_presets(changed) == {0: 21.5, 1: 19.5, 2: 16.5, 3: 15.0, 4: 6.0}
    # Everything else stays as the Toon gave it
    assert re.sub(r"<tempValue>\d+</tempValue>", "", changed) == re.sub(r"<tempValue>\d+</tempValue>", "", STATES)


@pytest.mark.parametrize(
    "body",
    [{}, [], {"4": 10}, {"0": "21"}, {"0": True}, {"0": 31}, {"0": 5.5}, {"0": float("nan")}, {"x": 20}],
)
def test_preset_requests_are_checked(body):
    with pytest.raises(ValueError):
        control.check_presets(body)


def test_preset_temperatures_go_in_half_degrees():
    assert control.check_presets({"0": 20.3, "2": 16}) == {0: 20.5, 2: 16.0}


def test_program_is_read_monday_first():
    assert control.read_program(PROGRAM) == WEEK


def test_program_round_trip_keeps_the_holiday():
    written = control.write_program(PROGRAM, WEEK)
    assert control.read_program(written) == WEEK
    assert HOLIDAY_ENTRY in written
    # Each entry ends where the next begins, around the week
    assert entry((1, 7, 0), (0, 22, 30), 1) in written
    assert entry((0, 22, 30), (1, 7, 0), 2) in written


def test_a_preset_that_follows_itself_is_merged():
    body = [*WEEK, {"day": 3, "minute": 600, "state": 1}]
    assert control.check_program(body) == WEEK


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ([], "switch times"),
        ([{"day": 0, "minute": 420}], "a day, a minute"),
        ([{"day": 0, "minute": 425, "state": 1}, {"day": 1, "minute": 0, "state": 2}], "steps of 10"),
        ([{"day": 7, "minute": 0, "state": 1}, {"day": 1, "minute": 0, "state": 2}], "out of range"),
        ([{"day": 0, "minute": 0, "state": 4}, {"day": 1, "minute": 0, "state": 2}], "out of range"),
        ([{"day": 0, "minute": True, "state": 1}, {"day": 1, "minute": 0, "state": 2}], "whole numbers"),
        ([{"day": 0, "minute": 420, "state": 1}], "two presets"),
        ([{"day": 0, "minute": 420, "state": 1}, {"day": 0, "minute": 440, "state": 2}], "30 minutes"),
        ([{"day": 0, "minute": m * 60, "state": m % 2} for m in range(8)], "at most 6"),
    ],
)
def test_program_requests_are_checked(body, message):
    with pytest.raises(ValueError, match=message):
        control.check_program(body)


def test_the_gap_around_the_week_counts():
    body = [
        {"day": 6, "minute": 1430, "state": 1},
        {"day": 0, "minute": 10, "state": 2},
        {"day": 3, "minute": 0, "state": 0},
    ]
    with pytest.raises(ValueError, match="30 minutes"):
        control.check_program(body)


# The bus messages


def config_response(name, inner):
    return (
        f'<action class="response" uuid="toon:hcb_config" destuuid="x" serviceid="s">'
        f'<u:{name}Response xmlns:u="u">{inner}</u:{name}Response></action>\0'
    ).encode()


async def test_object_config_is_read_and_written_on_the_bus():
    reader, writer = asyncio.StreamReader(), FakeWriter()
    client = BoxTalkClient(reader, writer)
    task = asyncio.create_task(client.read_forever())
    pending = asyncio.create_task(client.get_object_config("toon:hcb_config", "happ_thermstat", "thermostatStates"))
    await asyncio.sleep(0)
    assert b"<u:GetObjectConfig" in writer.sent[-1]
    assert b"<internalAddress>thermostatStates</internalAddress>" in writer.sent[-1]
    reader.feed_data(config_response("GetObjectConfig", f"<Config>{STATES}</Config>"))
    assert await pending == STATES

    pending = asyncio.create_task(client.set_object_config("toon:hcb_config", STATES))
    await asyncio.sleep(0)
    assert f"<Config>{STATES}</Config>".encode() in writer.sent[-1]
    reader.feed_data(config_response("SetObjectConfig", "<Success>true</Success>"))
    await pending

    pending = asyncio.create_task(client.set_object_config("toon:hcb_config", STATES))
    await asyncio.sleep(0)
    reader.feed_data(config_response("SetObjectConfig", "<Success>false</Success>"))
    with pytest.raises(ConfigRefused):
        await pending
    task.cancel()


async def test_only_presets_and_program_may_be_written():
    client = BoxTalkClient(asyncio.StreamReader(), FakeWriter())
    other = STATES.replace(
        "<internalAddress>thermostatStates</internalAddress>", "<internalAddress>boilerDev</internalAddress>"
    )
    with pytest.raises(ValueError):
        await client.set_object_config("toon:hcb_config", other)


# Through the app


class FakeConfigBus:
    def __init__(self, keep=False):
        self.objects = {"thermostatStates": STATES, "thermostatProgram": PROGRAM}
        self.keep = keep
        self.written = []

    async def get_object_config(self, destination, package, address):
        assert destination == "toon:hcb_config"
        assert package == "happ_thermstat"
        return self.objects[address]

    async def set_object_config(self, destination, device):
        self.written.append(device)
        if not self.keep:
            address = "thermostatStates" if "thermostatStates" in device else "thermostatProgram"
            self.objects[address] = device


def make(tmp_path, bus, **options):
    config = Config.from_options({"ssh": {"host": "toon", "password": "x"}, **options})
    database = Database(tmp_path / "toon.db")
    monitor = ToonMonitor(config, database, None)
    monitor.connected = True
    monitor.host_name = "toon"
    monitor._bus = bus
    calls = []

    async def refresh(_bus):
        calls.append(True)

    monitor._read_after_change = refresh
    monitor._read_presets = refresh

    class Mqtt:
        connected = False
        broker = None

    return WebUI(0, database, monitor, Mqtt()), database, calls


async def request(ui, method, path, body=None):
    async with TestClient(TestServer(ui.app)) as client:
        if method == "get":
            response = await client.get(path)
        else:
            response = await client.post(path, data=json.dumps(body), headers={"Content-Type": "application/json"})
        return response.status, await response.json()


async def test_the_page_gets_presets_and_program(tmp_path):
    ui, database, _ = make(tmp_path, FakeConfigBus())
    status, answer = await request(ui, "get", "/api/program")
    assert status == 200
    assert answer == {"presets": {"0": 21.0, "1": 19.5, "2": 16.5, "3": 16.0}, "holiday": 6.0, "program": WEEK}
    database.close()


async def test_saving_stores_and_checks_what_the_toon_kept(tmp_path):
    bus = FakeConfigBus()
    ui, database, calls = make(tmp_path, bus)
    assert (await request(ui, "post", "/api/presets", {"0": 22}))[0] == 200
    assert control.read_presets(bus.objects["thermostatStates"])[0] == 22.0
    week = [{"day": 0, "minute": 360, "state": 0}, {"day": 4, "minute": 1320, "state": 3}]
    assert (await request(ui, "post", "/api/program", week))[0] == 200
    assert control.read_program(bus.objects["thermostatProgram"]) == week
    await asyncio.sleep(0)
    assert len(calls) == 2
    database.close()


async def test_a_change_the_toon_did_not_keep_is_an_error(tmp_path):
    ui, database, _ = make(tmp_path, FakeConfigBus(keep=True))
    status, answer = await request(ui, "post", "/api/presets", {"0": 22})
    assert status == 502
    assert "old temperatures" in answer["error"]
    database.close()


async def test_refusals(tmp_path):
    bus = FakeConfigBus()
    ui, database, _ = make(tmp_path, bus, read_only=True)
    assert (await request(ui, "post", "/api/presets", {"0": 22}))[0] == 403
    assert (await request(ui, "post", "/api/program", WEEK))[0] == 403
    # Reading is fine when read-only
    assert (await request(ui, "get", "/api/program"))[0] == 200
    assert bus.written == []
    database.close()

    ui, database, _ = make(tmp_path, bus)
    assert (await request(ui, "post", "/api/program", [{"day": 0, "minute": 1, "state": 1}]))[0] == 400
    ui.monitor.connected = False
    assert (await request(ui, "post", "/api/presets", {"0": 22}))[0] == 503
    assert (await request(ui, "get", "/api/program"))[0] == 503
    assert bus.written == []
    database.close()
