import asyncio
import contextlib
import json
import math
import time

import aiohttp
import pytest
from aiohttp.test_utils import TestClient, TestServer

from src import firmware as firmware_module
from src import mqtt as mqtt_module
from src import odds
from src.config import Config, MinerConfig, parse_miners
from src.database import Database
from src.firmware import REPO_ESP_MINER, REPO_NERDOS, REPO_NERDQAXE, Firmware, repo_for
from src.miner import (
    AXEOS,
    NERDOS,
    NERDQAXE,
    OTHER,
    RESUME_CHECK_SECONDS,
    Miner,
    MinerError,
    chips,
    coinbase_values,
    firmware_kind,
    normalize,
    pause_mode,
)
from src.minerlog import clean_lines
from src.mqtt import MqttPublisher, discovery_messages, miner_payload, totals_payload
from src.network import Network, summarize
from src.stats import miner_odds, totals
from src.webui import WebUI
from tools.mock_miner import Fake, make_app

# --- the odds -----------------------------------------------------------


def test_difficulty_parsing_and_formatting():
    assert odds.parse_difficulty("4.29G") == pytest.approx(4.29e9)
    assert odds.parse_difficulty("12.5k") == pytest.approx(12500)
    assert odds.parse_difficulty(123456) == 123456
    assert odds.parse_difficulty(True) is None
    assert odds.parse_difficulty("nonsense") is None
    assert odds.parse_difficulty(float("nan")) is None
    assert odds.format_difficulty(4.21e9) == "4.21G"
    assert odds.format_difficulty(149.3e12) == "149.3T"
    assert odds.format_difficulty(None) is None


def test_subsidy_halves():
    assert odds.subsidy(0) == 50
    assert odds.subsidy(840_000) == 3.125
    assert odds.subsidy(1_050_000) == 1.5625
    assert odds.subsidy(None) is None


def test_block_chance():
    difficulty = 150e12
    # A miner with the whole network's hash rate finds every block
    network = odds.network_hashrate(difficulty)
    assert odds.block_chance(network, difficulty) == pytest.approx(1)
    hashrate = 6e12
    per_block = odds.block_chance(hashrate, difficulty)
    assert per_block == pytest.approx(hashrate * 600 / (difficulty * 2**32))
    # Small chances add up over the draws
    assert odds.chance_within(per_block, 144) == pytest.approx(144 * per_block, rel=1e-4)
    assert odds.expected_years(hashrate, difficulty) == pytest.approx(1 / (per_block * 52_560))
    assert odds.block_chance(0, difficulty) is None
    assert odds.block_chance(hashrate, None) is None
    assert odds.one_in(0.25) == 4


def test_share_odds_and_luck():
    hashrate = 1e12
    # A share of difficulty 1 takes 2^32 hashes
    assert odds.seconds_to_share(hashrate, 1e9) == pytest.approx(1e9 * 2**32 / hashrate)
    assert odds.share_chance(hashrate, 1e9, 0) == 0
    assert odds.share_chance(hashrate, 1e9, 1e9) == pytest.approx(1 - math.exp(-1e9 * hashrate / (1e9 * 2**32)))
    hashes = 2**32 * 1e9
    assert odds.typical_best(hashes) == pytest.approx(1e9 / math.log(2))
    assert odds.luck(1e9 / math.log(2), hashes) == pytest.approx(1)
    assert odds.luck(None, hashes) is None


# --- the configuration ----------------------------------------------------


def test_miners_from_the_options():
    miners = parse_miners(
        [{"name": "NerdQAxe+", "host": "http://192.168.1.62/"}, {"name": "Lucky LV08", "host": "lv08.local:80"}]
    )
    assert [(m.name, m.slug, m.host) for m in miners] == [
        ("NerdQAxe+", "nerdqaxe", "192.168.1.62"),
        ("Lucky LV08", "lucky_lv08", "lv08.local:80"),
    ]
    assert miners[0].url == "http://192.168.1.62"
    with pytest.raises(ValueError, match="two miners"):
        parse_miners([{"name": "A b", "host": "1.2.3.4"}, {"name": "a-b", "host": "1.2.3.5"}])
    with pytest.raises(ValueError, match="no name"):
        parse_miners([{"name": " ", "host": "1.2.3.4"}])
    with pytest.raises(ValueError, match="not an IP address"):
        parse_miners([{"name": "x", "host": "1.2.3.4 5"}])
    config = Config.from_options({"miners": [], "poll_seconds": 1})
    assert config.poll_seconds == 5 and config.mqtt_base_topic == "lottery"


# --- what a miner reports ---------------------------------------------------


def test_axeos_values():
    info = Fake("lv08").info()
    v = normalize(info)
    assert v["mining"] is True and pause_mode(info) == "pause"
    assert v["pool"] == "solo.ckpool.org:3333" and v["using_fallback"] is False
    assert v["current"] == pytest.approx(info["current"] / 1000, abs=0.01)
    assert v["efficiency"] == pytest.approx(info["power"] / (info["hashRate"] / 1000), abs=0.01)
    assert v["board"] == "LV08" and v["asic_model"] == "BM1366"
    asics = chips(info)
    assert len(asics) == 4 and {"hashrate", "errors", "temp"} <= asics[0].keys()


def test_nerdqaxe_values():
    info = Fake("nerdqaxe").info()
    info["chips"] = [{"hashRate": 600.0, "errorHashRate": 2.5}, {"hashRate": 610.0, "errorHashRate": 0}]
    v = normalize(info)
    assert pause_mode(info) == "shutdown" and v["mining"] is True
    assert v["model"] == "NerdQAxe+" and v["pool_connected"] is True
    assert v["blocks_found"] == 0 and v["reset_reason"] == "POWERON"
    asics = chips(info)
    assert asics[0]["hashrate"] == 602.5 and asics[0]["error_hashrate"] == 2.5
    # Four temperatures, two chips in the dashboard: the temperatures still get a card each
    assert len(asics) == 4 and asics[3] == {"temp": info["asicTemps"][3]}


def test_nerdos_values():
    info = Fake("nerdos").info()
    # Without its dashboard: told apart by its version
    assert firmware_kind(info) == NERDOS
    info["miningState"] = "running"
    v = normalize(info)
    assert pause_mode(info) == "pause" and v["mining"] is True and firmware_kind(info) == NERDOS
    for state, mining in (("pausing", False), ("paused", False), ("resuming", True)):
        assert normalize({**info, "miningState": state})["mining"] is mining
    # Shut down: no mining until a restart, whatever the pause state
    assert normalize({**info, "shutdown": True})["mining"] is False


def test_firmware_kinds():
    assert firmware_kind(Fake("nerdqaxe").info()) == NERDQAXE
    assert firmware_kind({"deviceModel": "NerdQAxe+", "version": "v1.1.2-cj1"}) == NERDQAXE
    assert firmware_kind({"deviceModel": "NerdQAxe+", "version": "v2.0.0"}) == NERDOS
    assert firmware_kind({"deviceModel": "NerdQAxe+"}) == NERDQAXE
    assert firmware_kind({"boardVersion": "601", "miningPaused": False}) == AXEOS
    assert firmware_kind(Fake("lv08").info()) == OTHER
    assert repo_for({"deviceModel": "NerdQAxe+", "version": "v2.0.0-beta.2"}) == REPO_NERDOS


def test_older_firmware_values():
    v = normalize({"bestDiff": "4.29G", "foundBlocks": 1, "recentpingloss": 0.25, "fanCount": 2, "fanrpm2": 3000})
    assert v["best_diff"] == pytest.approx(4.29e9)
    assert v["blocks_found"] == 1 and v["ping_loss"] == 25.0 and v["fan2_rpm"] == 3000
    assert pause_mode({}) is None and "mining" not in v


# --- a miner over its API -----------------------------------------------------


@pytest.fixture
def database(tmp_path):
    db = Database(tmp_path / "lottery.db")
    yield db
    db.close()


async def served(fake: Fake):
    server = TestServer(make_app(fake))
    await server.start_server()
    return server


async def test_polling_counts_and_notices(database):
    fake = Fake("lv08")
    server = await served(fake)
    miner = Miner(MinerConfig("Lucky LV08", "lucky_lv08", f"127.0.0.1:{server.port}"), 15, database)
    try:
        async with aiohttp.ClientSession() as session:
            await miner.poll(session)
            assert miner.connected and miner.values["hashrate"] > 0
            assert database.bests()[0]["diff"] == fake.best_session
            # The next reading: work and energy are counted over the time between
            miner._last_poll -= 15
            fake.best_session *= 10
            await miner.poll(session)
            assert miner.total_hashes == pytest.approx(miner.values["hashrate"] * 1e9 * 15, rel=0.1)
            assert miner.energy_kwh > 0
            assert len(database.bests()) == 2
            # Paused, then restarted
            await miner.set_mining(session, False)
            await miner.poll(session)
            assert miner.values["mining"] is False
            await miner.set_mining(session, True)
            fake.down_until = 0
            fake.started = time.time()
            await miner.poll(session)
            # The new session starts from the last reading
            assert 0 < miner.session_hashes < miner.total_hashes / 2
        kinds = [e["kind"] for e in database.events()]
        assert {"paused", "resumed", "restart"} <= set(kinds)
        day = database.days("2000-01-01")[0]
        assert day["hashes"] > 0 and day["best"] == max(b["diff"] for b in database.bests())
    finally:
        await server.close()


async def test_nerdqaxe_pauses_by_shutting_down(database):
    fake = Fake("nerdqaxe")
    server = await served(fake)
    miner = Miner(MinerConfig("NerdQAxe+", "nerdqaxe", f"127.0.0.1:{server.port}"), 15, database)
    try:
        async with aiohttp.ClientSession() as session:
            await miner.poll(session)
            assert len(miner.info["chips"]) == 4
            await miner.set_mining(session, False)
            assert fake.paused
            # Resuming restarts it
            await miner.set_mining(session, True)
            assert not fake.paused and fake.down_until > 0
            await miner.poll(session)
            assert not miner.connected and "503" in miner.error
    finally:
        await server.close()


async def test_nerdos_pauses_in_place(database):
    fake = Fake("nerdos")
    server = await served(fake)
    miner = Miner(MinerConfig("NerdQAxe+", "nerdos", f"127.0.0.1:{server.port}"), 15, database)
    try:
        async with aiohttp.ClientSession() as session:
            await miner.poll(session)
            assert miner.info["miningState"] == "running" and miner.firmware == NERDOS
            assert miner.pause_mode == "pause" and miner.values["mining"] is True
            await miner.set_mining(session, False)
            assert fake.paused and not fake.shutdown
            await miner.poll(session)
            assert miner.values["mining"] is False
            # Resuming doesn't restart it
            await miner.set_mining(session, True)
            assert not fake.paused and fake.down_until == 0
            await miner.poll(session)
            assert miner.connected and miner.values["mining"] is True
        assert {"paused", "resumed"} <= {e["kind"] for e in database.events()}
        assert miner.summary()["firmware_name"] == "NerdOS (Rust)"
    finally:
        await server.close()


async def test_switching_on_a_miner_that_is_not_paused_and_not_hashing_restarts_it(database):
    fake = Fake("nerdos")
    server = await served(fake)
    miner = Miner(MinerConfig("NerdQAxe+", "nerdos", f"127.0.0.1:{server.port}"), 15, database)
    try:
        async with aiohttp.ClientSession() as session:
            await miner.poll(session)
            # Mining: switching it on again changes nothing
            await miner.set_mining(session, True)
            assert fake.down_until == 0
            miner._resumed_at = None
            miner.values.update(hashrate=0.0, uptime=30)
            await miner.set_mining(session, True)
            assert fake.down_until == 0  # still starting
            miner.values["uptime"] = 5000
            await miner.set_mining(session, True)
            assert fake.down_until > 0
    finally:
        await server.close()


@pytest.mark.parametrize("stuck", [True, False])
async def test_a_resume_that_does_not_mine_gets_one_restart(database, stuck):
    fake = Fake("nerdos")
    server = await served(fake)
    miner = Miner(MinerConfig("NerdQAxe+", "nerdos", f"127.0.0.1:{server.port}"), 15, database)
    try:
        async with aiohttp.ClientSession() as session:
            await miner.poll(session)
            await miner.set_mining(session, False)
            await miner.poll(session)
            await miner.set_mining(session, True)
            assert fake.down_until == 0
            # Stuck: it took the resume, and is still paused
            fake.paused = stuck
            await miner.poll(session)
            assert fake.down_until == 0 and (miner._resumed_at is not None) is stuck
            if stuck:
                miner._resumed_at -= RESUME_CHECK_SECONDS + 1
                await miner.poll(session)
                assert fake.down_until > 0 and miner._resumed_at is None
                assert "restart sent" in database.events()[0]["text"]
    finally:
        await server.close()


async def test_nerdos_restarts_after_a_shutdown(database):
    fake = Fake("nerdos")
    fake.shutdown = fake.paused = True
    server = await served(fake)
    miner = Miner(MinerConfig("NerdQAxe+", "nerdos", f"127.0.0.1:{server.port}"), 15, database)
    try:
        async with aiohttp.ClientSession() as session:
            await miner.poll(session)
            assert miner.values["mining"] is False
            # A resume is refused while shut down: the switch restarts it instead
            await miner.set_mining(session, True)
            assert not fake.shutdown and fake.down_until > 0
    finally:
        await server.close()


async def test_nerdos_stays_paused_when_its_dashboard_fails(database):
    fake = Fake("nerdos")
    fake.paused = True
    server = await served(fake)
    miner = Miner(MinerConfig("NerdQAxe+", "nerdos", f"127.0.0.1:{server.port}"), 15, database)
    try:
        async with aiohttp.ClientSession() as session:
            await miner.poll(session)
            assert miner.values["mining"] is False

            # A weak Wi-Fi link: the dashboard request fails, the system info still comes
            async def no_dashboard(session):
                raise MinerError("timeout")

            miner._get_dashboard = no_dashboard
            await miner.poll(session)
            assert miner.values["mining"] is False and miner.pause_mode == "pause"
    finally:
        await server.close()


def test_nerdos_pauses_without_its_dashboard():
    # A poll whose dashboard request failed has no miningState: still NerdOS, by its version
    info = {"deviceModel": "NerdQAxe+", "version": "v2.0.0-beta.2", "shutdown": False}
    assert pause_mode(info) == "pause"
    assert pause_mode({**info, "version": "v1.1.2"}) == "shutdown"


def test_coinbase_check_values():
    def coinbase(mode, ok=None, blocked=""):
        header = {"pool": 0, "blockHeight": 1}
        if ok is not None:
            header |= {
                "verificationOk": ok,
                "verificationCheckCount": 12,
                "verificationFailCount": 0 if ok else 3,
                "coinbaseValueTotalSatoshis": 312500000,
                "coinbaseValueUserSatoshis": 306250000,
            }
        return {
            "coinbase": {"blockHeaders": [header], "pools": [{"mode": mode, "maxFee": 3, "force": True}, {"mode": 0}]},
            "dashboardPools": [{"verifyBlocked": blocked}, {"verifyBlocked": ""}],
        }

    assert coinbase_values({}, False) == {}
    assert coinbase_values(coinbase(0), False) == {
        "coinbase_mode": "off",
        "coinbase_max_fee": 3,
        "coinbase_enforced": True,
    }
    v = coinbase_values(coinbase(2, True), False)
    assert v["coinbase_mode"] == "extended" and v["coinbase_ok"] is True
    assert (v["coinbase_checks"], v["coinbase_fails"], v["coinbase_share"]) == (12, 0, 98.0)
    v = coinbase_values(coinbase(1, False, "address_not_found"), False)
    assert v["coinbase_ok"] is False and v["coinbase_blocked"] == "address_not_found"
    # On the fallback pool its own setting counts: off here
    assert coinbase_values(coinbase(1, True), True)["coinbase_mode"] == "off"


async def test_coinbase_check_is_followed(database):
    fake = Fake("nerdos")
    server = await served(fake)
    miner = Miner(MinerConfig("NerdQAxe+", "nerdos", f"127.0.0.1:{server.port}"), 15, database)
    try:
        async with aiohttp.ClientSession() as session:
            await miner.poll(session)
            v = miner.values
            assert v["coinbase_mode"] == "basic" and v["coinbase_ok"] is True and v["pool_ping"] == 9.86
            fake.coinbase_fails = True
            await miner.poll(session)
            assert miner.values["coinbase_ok"] is False
            fake.coinbase_fails = False
            await miner.poll(session)
        texts = [e["text"] for e in database.events() if e["kind"] == "coinbase"]
        assert any("failed" in t for t in texts) and any("again" in t for t in texts)
    finally:
        await server.close()


async def test_unreachable_miner(database):
    miner = Miner(MinerConfig("Gone", "gone", "127.0.0.1:9"), 15, database)
    async with aiohttp.ClientSession() as session:
        await miner.poll(session)
        with pytest.raises(MinerError):
            await miner.restart(session)
    assert not miner.connected and miner.error
    assert database.events()[0]["kind"] == "offline"


async def test_counters_survive_a_restart_of_the_app(database):
    miner = Miner(MinerConfig("A", "a", "127.0.0.1:9"), 15, database)
    miner.total_hashes, miner.energy_kwh, miner.snapshot = 1e15, 2.5, {"hashRate": 1000, "miningPaused": False}
    miner.save()
    again = Miner(MinerConfig("A", "a", "127.0.0.1:9"), 15, database)
    assert again.total_hashes == 1e15 and again.energy_kwh == 2.5
    # The sensors can be set up from the last answer while the miner is off
    assert again.values["hashrate"] == 1000 and again.pause_mode == "pause"


# --- the network ----------------------------------------------------------------


def test_mempool_blocks():
    blocks = [
        {
            "height": 900_001,
            "difficulty": 150e12,
            "timestamp": 2,
            "extras": {"totalFees": 2_000_000, "pool": {"name": "Foundry USA"}},
        },
        {
            "height": 900_000,
            "difficulty": 150e12,
            "timestamp": 1,
            "extras": {"totalFees": 4_000_000, "pool": {"name": "Solo CK"}},
        },
    ]
    s = summarize(blocks)
    assert s["height"] == 900_001 and s["fees"] == 0.03 and s["solo_blocks"][0]["height"] == 900_000
    with pytest.raises(ValueError):
        summarize([])


# --- MQTT -----------------------------------------------------------------------------


def make_miner(database, kind):
    fake = Fake(kind)
    slug = "lucky_lv08" if kind == "lv08" else "nerdqaxe"
    miner = Miner(MinerConfig(slug, slug, "127.0.0.1:9"), 15, database)
    miner.info = miner.snapshot = fake.info()
    if kind == "nerdqaxe":
        miner.info["chips"] = [{"hashRate": 620.0, "errorHashRate": 1.0} for _ in range(4)]
    miner.values = normalize(miner.info)
    miner.connected = True
    miner.last_seen = time.time()
    miner.best_ever = miner.values["best_diff"]
    return miner


def test_discovery(database):
    lv08, nerd = make_miner(database, "lv08"), make_miner(database, "nerdqaxe")
    firmware = Firmware(True)
    messages = discovery_messages(nerd, "homeassistant", "lottery", firmware)
    names = {payload["name"] for payload in messages.values()}
    # The Bitaxe integration's names, so the entity ids stay the same
    assert {
        "Hash rate",
        "Best difficulty (all time)",
        "Shares accepted",
        "ASIC temperature",
        "Mining",
        "Restart",
        "Firmware",
        "Energy",
    } <= names
    assert {"ASIC 1 hash rate", "ASIC 4 temperature", "Block chance today", "Luck"} <= names
    assert all("object_id" not in payload for payload in messages.values())
    switch = messages["homeassistant/switch/lottery_nerdqaxe/mining/config"]
    assert switch["command_topic"] == "lottery/nerdqaxe/mining/set"
    assert messages["homeassistant/sensor/lottery_nerdqaxe/hashrate/config"]["device"]["manufacturer"] == "NerdQAxe"
    # Lucky Miner's firmware has its own releases: no firmware entity rather than a wrong one
    lv08_messages = discovery_messages(lv08, "homeassistant", "lottery", firmware)
    assert not any("/update/" in topic for topic in lv08_messages)
    assert (
        repo_for(lv08.info) is None
        and repo_for(nerd.info) == REPO_NERDQAXE
        and repo_for({"boardVersion": "601"}) == REPO_ESP_MINER
    )
    # Without a way to pause there is no Mining switch
    lv08.info = lv08.snapshot = {k: v for k, v in lv08.info.items() if k != "miningPaused"}
    assert not any("/switch/" in topic for topic in discovery_messages(lv08, "homeassistant", "lottery", firmware))


def test_payloads(database):
    miners = [make_miner(database, "lv08"), make_miner(database, "nerdqaxe")]
    network = Network(False, miners)
    payload = miner_payload(miners[1], network.difficulty())
    assert payload["mining"] == "ON" and payload["pool_connected"] == "ON"
    assert payload["best_diff_formatted"] == "4.21G"
    assert "pool_user" not in payload and "mac" not in payload
    assert payload["day_chance"] > 0 and payload["years"] > 0
    total = totals_payload(miners, network)
    assert total["mining"] == 2 and total["best"] == 4.21e9 and total["prize"] == 3.125


async def test_commands_from_home_assistant(database):
    fake = Fake("lv08")
    server = await served(fake)
    miner = Miner(MinerConfig("Lucky LV08", "lucky_lv08", f"127.0.0.1:{server.port}"), 15, database)
    mqtt = MqttPublisher(Config(), None, [miner], Network(False, [miner]))
    try:
        async with aiohttp.ClientSession() as session:
            await miner.poll(session)
            mqtt.session = session
            await mqtt.command("lucky_lv08", "mining", "OFF")
            assert fake.paused
            await mqtt.command("lucky_lv08", "mining", "ON")
            assert not fake.paused
            await mqtt.command("lucky_lv08", "mining", "maybe")
            await mqtt.command("nobody", "mining", "OFF")
            assert not fake.paused
            await mqtt.command("lucky_lv08", "restart", "PRESS")
            assert fake.down_until > 0
    finally:
        await server.close()


# --- the odds over miners -----------------------------------------------------------------


def test_paused_miner_has_no_tickets(database):
    lv08, nerd = make_miner(database, "lv08"), make_miner(database, "nerdqaxe")
    difficulty = 150e12
    nerd.values["mining"] = False
    assert miner_odds(nerd, difficulty)["block_chance"] is None
    t = totals([lv08, nerd], difficulty)
    assert t["mining"] == 1 and t["shares"] == {"lucky_lv08": 1.0, "nerdqaxe": 0}
    assert t["day_chance"] == pytest.approx(miner_odds(lv08, difficulty)["day_chance"])


# --- the web server ---------------------------------------------------------------------------


async def test_web_api(database, monkeypatch, tmp_path):
    monkeypatch.setattr("src.webui.DATA_DIR", tmp_path)
    miners = [make_miner(database, "lv08")]
    network = Network(False, miners)
    web = WebUI(0, Config(), database, miners, network)
    async with TestClient(TestServer(web.app)) as client:
        status = await (await client.get("/api/status")).json()
        assert status["miners"][0]["odds"]["day_chance"] > 0
        assert status["totals"]["miners"] == 1
        assert (await client.get("/api/history?miner=nobody")).status == 404
        assert (await client.get("/api/history?hours=x")).status == 400
        entities = await (await client.get("/api/entities")).json()
        assert any(e["name"] == "Mining" for e in entities["lucky_lv08"])
        refused = await client.post(
            "/api/data/delete", data=json.dumps({"confirm": "no"}), headers={"Content-Type": "application/json"}
        )
        assert refused.status == 400
        database.add_event(1, "lucky_lv08", "best", "ok", "x")
        done = await client.post("/api/data/delete", json={"confirm": "DELETE"})
        assert done.status == 200 and database.events() == []
        page = await (await client.get("/")).text()
        assert "__VERSION__" not in page


# --- the charts up to the last reading ---------------------------------------------------------


def test_short_history_gets_fine_buckets(database):
    now = int(time.time())
    for ts in range(now - 1200, now, 60):
        database.add_sample(ts, "a", {"hashrate": 1000})
    history = database.history(now - 86400, now)
    # 20 minutes of samples: minute buckets, not the 4 minutes a full day gets
    assert history["bucket"] == 60 and len(history["rows"]) >= 19


async def test_history_ends_with_the_latest_readings(database, monkeypatch, tmp_path):
    monkeypatch.setattr("src.webui.DATA_DIR", tmp_path)
    fake = Fake("lv08")
    server = await served(fake)
    miner = Miner(MinerConfig("Lucky LV08", "lucky_lv08", f"127.0.0.1:{server.port}"), 5, database)
    try:
        async with aiohttp.ClientSession() as session:
            for _ in range(3):
                await miner.poll(session)
                miner._last_poll -= 5
        assert len(miner.recent) == 3
        web = WebUI(0, Config(), database, [miner], Network(False, [miner]))
        async with TestClient(TestServer(web.app)) as client:
            history = await (await client.get("/api/history?hours=24")).json()
        # The minute sample in the database, then the readings after it
        assert len(history["rows"]) >= 2
        assert history["rows"][-1]["hashrate"] == miner.values["hashrate"]
    finally:
        await server.close()


# --- the firmware releases ---------------------------------------------------------


async def test_prereleases_count_while_there_is_no_release(monkeypatch):
    app = aiohttp.web.Application()

    async def latest(request):
        if request.match_info["repo"] == "nerd-os-rs":
            raise aiohttp.web.HTTPNotFound()
        return aiohttp.web.json_response({"tag_name": "v1.1.2", "html_url": "u", "body": "notes"})

    async def releases(request):
        return aiohttp.web.json_response(
            [
                {"tag_name": "v2.0.0-beta.3", "draft": True},
                {"tag_name": "v2.0.0-beta.2", "prerelease": True, "html_url": "b2", "body": "beta"},
                {"tag_name": "v2.0.0-beta.1", "prerelease": True},
            ]
        )

    app.router.add_get("/{owner}/{repo}/releases/latest", latest)
    app.router.add_get("/{owner}/{repo}/releases", releases)
    server = TestServer(app)
    await server.start_server()
    monkeypatch.setattr(firmware_module, "API", str(server.make_url("")).rstrip("/"))
    try:
        async with aiohttp.ClientSession() as session:
            fw = Firmware(True)
            assert (await fw.fetch(session, REPO_NERDOS))["version"] == "v2.0.0-beta.2"
            assert (await fw.fetch(session, REPO_NERDQAXE))["version"] == "v1.1.2"
    finally:
        await server.close()


# --- the live log -------------------------------------------------------------------


def test_log_lines_lose_their_colours():
    text = "\x1b[0;32mI (12) power: vin 12.0\x1b[0m\r\n\n\x1b[0;31mE (13) asic: crc\x1b[0m\n"
    assert clean_lines(text) == ["I (12) power: vin 12.0", "E (13) asic: crc"]


async def _messages(ws, count: int) -> list[dict]:
    out = []
    while len(out) < count:
        message = await ws.receive(timeout=5)
        assert message.type == aiohttp.WSMsgType.TEXT, message
        out.append(json.loads(message.data))
    return out


async def test_live_log(database):
    fake = Fake("nerdos")
    server = await served(fake)
    miner = Miner(MinerConfig("NerdQAxe+", "nerdos", f"127.0.0.1:{server.port}"), 15, database)
    web = WebUI(0, Config(), database, [miner], Network(False, [miner]))
    try:
        async with TestClient(TestServer(web.app)) as client:
            page = await client.ws_connect("/api/log?miner=nerdos")
            status = await _messages(page, 2)
            assert [m["state"] for m in status] == ["connecting", "open"]
            lines = (await _messages(page, 1))[0]
            assert lines["type"] == "lines" and lines["lines"][0].startswith("I (")
            assert "\x1b" not in lines["lines"][0]
            assert miner.log_supported is True
            # The miner's own web page opens its log: it serves one listener, so this one closes
            async with aiohttp.ClientSession() as session, session.ws_connect(f"ws://127.0.0.1:{server.port}/api/ws"):
                while (message := (await _messages(page, 1))[0])["type"] != "status":
                    pass
                assert message["state"] == "closed"
            await page.close()
            # Only known miners
            assert (await client.get("/api/log?miner=nope")).status == 404
    finally:
        await server.close()


async def test_live_log_without_support(database):
    app = aiohttp.web.Application()
    server = TestServer(app)
    await server.start_server()
    miner = Miner(MinerConfig("Old", "old", f"127.0.0.1:{server.port}"), 15, database)
    web = WebUI(0, Config(), database, [miner], Network(False, [miner]))
    try:
        async with TestClient(TestServer(web.app)) as client:
            page = await client.ws_connect("/api/log?miner=old")
            status = await _messages(page, 2)
            assert status[1]["state"] == "error" and "no live log" in status[1]["text"]
            assert miner.log_supported is False
            await page.close()
    finally:
        await server.close()


# --- Pool connection ------------------------------------------------------------------


def feed_info(miner, info, now):
    values = normalize(info)
    miner._account(values, now)
    miner.values = values
    return values


def axeos_info(work, paused=False, uptime=3600, **extra):
    info = Fake("lv08").info()
    info.update({"workReceived": work, "miningPaused": paused, "uptimeSeconds": uptime, **extra})
    return info


def test_axeos_pool_is_judged_by_the_jobs_coming_in(database):
    miner = Miner(MinerConfig("LV08", "lv08", "127.0.0.1:9"), 15, database)
    t = 1_000_000.0
    # Jobs coming in: connected
    assert "pool_connected" not in feed_info(miner, axeos_info(10), t)  # not known yet at the first answer
    assert feed_info(miner, axeos_info(12), t + 30)["pool_connected"] is True
    # No new job for 5 minutes while mining: lost, since its last job
    assert feed_info(miner, axeos_info(12), t + 200)["pool_connected"] is True
    lost = feed_info(miner, axeos_info(12), t + 30 + 300)
    assert lost["pool_connected"] is False and lost["pool_lost_at"] == t + 30
    events = [e["text"] for e in database.events(miner="lv08")]
    assert events[0] == "Pool lost"
    # Back: a new job
    back = feed_info(miner, axeos_info(13, uptime=3700), t + 400)
    assert back["pool_connected"] is True and "pool_lost_at" not in back
    assert database.events(miner="lv08")[0]["text"] == "Pool connected"


def test_axeos_no_job_since_start_paused_and_starting(database):
    miner = Miner(MinerConfig("LV08", "lv08", "127.0.0.1:9"), 15, database)
    t = 2_000_000.0
    # Started, and never a job from the pool: that's Ron's LV08 while the node was down
    assert feed_info(miner, axeos_info(0, uptime=600), t)["pool_connected"] is False
    # While paused or just started no judgement
    assert "pool_connected" not in feed_info(miner, axeos_info(0, paused=True), t + 60)
    assert "pool_connected" not in feed_info(miner, axeos_info(0, uptime=20), t + 120)


def test_firmware_that_says_it_keeps_its_word(database):
    miner = Miner(MinerConfig("NerdQAxe+", "nerdqaxe", "127.0.0.1:9"), 15, database)
    info = Fake("nerdqaxe").info()
    info["stratum"] = {"usingFallback": False, "pools": [{"connected": False}]}
    v = feed_info(miner, info, 3_000_000.0)
    assert v["pool_connected"] is False and v["pool_lost_at"] == 3_000_000.0


def test_the_same_pool_as_fallback_is_no_fallback(database):
    miner = Miner(MinerConfig("LV08", "lv08", "127.0.0.1:9"), 15, database)
    same = {
        "fallbackStratumURL": "192.168.2.107",
        "stratumURL": "192.168.2.107",
        "fallbackStratumPort": 3333,
        "stratumPort": 3333,
        "fallbackStratumUser": "bc1q.lv08",
        "stratumUser": "bc1q.lv08",
    }
    feed_info(miner, axeos_info(5, isUsingFallbackStratum=0, **same), 4_000_000.0)
    v = feed_info(miner, axeos_info(6, isUsingFallbackStratum=1, **same), 4_000_030.0)
    assert v["fallback_same"] and v["using_fallback"]
    assert not any("fallback" in e["text"] for e in database.events(miner="lv08"))
    assert "fallback_same" not in normalize(Fake("lv08").info())  # the mock has a different fallback


class LateBroker:
    """Home Assistant without a broker at first, and another login later."""

    available = True

    def __init__(self):
        self.answers = [None, None, {"host": "broker", "port": 1883, "username": "a", "password": "1"}]
        self.last = {"host": "broker", "port": 1883, "username": "a", "password": "2"}

    async def get_mqtt_service(self):
        return self.answers.pop(0) if self.answers else self.last


async def test_mqtt_keeps_looking_for_a_broker(database, monkeypatch):
    monkeypatch.setattr(mqtt_module, "BROKER_RETRY", 0.01)
    monkeypatch.setattr(mqtt_module, "PUBLISH_INTERVAL", 0.01)
    logins = []

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        def username_pw_set(self, user, password):
            logins.append(password)

        def __getattr__(self, name):
            return lambda *args, **kwargs: None

    monkeypatch.setattr(mqtt_module.mqtt, "Client", Client)
    publisher = MqttPublisher(Config(), LateBroker(), [], None)
    task = asyncio.create_task(publisher.run(None))
    await asyncio.sleep(0.2)
    assert not task.done()
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    # No broker twice, then the first login, and the new one once that didn't connect
    assert logins == ["1", "2"]
