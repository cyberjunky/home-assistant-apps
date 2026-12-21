"""One miner on the network, read over its AxeOS web API.

Works with the firmware of the Bitaxe family (ESP-Miner, AxeOS), the NerdQAxe firmware in both its lines
(the C++ ESP-Miner-NerdQAxePlus and its Rust successor NerdOS) and the forks other makers ship, like Lucky
Miner's: they all answer /api/system/info. Values a firmware doesn't report are left out, and so are their
sensors.

Besides reading, this keeps what the miner forgets: the work done (hashes), the energy used, every new
best share of a session, and what happened (paused, restarted, a pool lost). Pausing goes the way the
firmware allows: AxeOS and NerdOS pause and resume in place; the C++ NerdQAxe firmware can only shut its
ASICs down and needs a restart to mine again.
"""

import asyncio
import contextlib
import json
import logging
import math
import re
import time
from collections import deque

import aiohttp

from .config import MinerConfig
from .database import Database
from .odds import format_difficulty, parse_difficulty

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT = 10
SAMPLE_SECONDS = 60
# Every reading of the last hour, for the charts between the minute samples
RECENT_SECONDS = 3600
SAVE_SECONDS = 60
# A poll later than this many poll intervals is a gap: no work or energy is counted over it
GAP_POLLS = 3
# AxeOS reports no pool connection, but counts the jobs the pool sends (workReceived): a pool sends
# a new one at least every minute or so. None for this long while mining: the pool is gone.
POOL_SILENT_SECONDS = 300
# Right after a (re)start the first job takes a moment
POOL_STARTUP_SECONDS = 90
# After a pause longer than this a miner is restarted instead of resumed: a NerdQAxe+ and a Lucky Miner
# were reported (December 2026) not to mine again on a resume after a long pause, while a restart works
LONG_PAUSE_SECONDS = 3600
# A resumed miner that has no hash rate after this long gets one restart as well
RESUME_CHECK_SECONDS = 120


class MinerError(Exception):
    """The miner can't be reached or gave an answer that can't be used."""


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _flag(value) -> bool | None:
    return None if value is None else bool(value)


def _pools(info: dict) -> list[dict]:
    stratum = info.get("stratum")
    pools = stratum.get("pools") if isinstance(stratum, dict) else None
    return [pool for pool in pools if isinstance(pool, dict)] if isinstance(pools, list) else []


# NerdOS's coinbase check: off, the address is in the payout, or that plus a pool fee limit
COINBASE_MODES = {0: "off", 1: "basic", 2: "extended"}


def coinbase_values(info: dict, fallback: bool | None) -> dict:
    """The coinbase check of the pool in use, from the v2 dashboard's coinbase and pool objects (NerdOS)."""
    coinbase = info.get("coinbase")
    if not isinstance(coinbase, dict):
        return {}
    pool = 1 if fallback else 0
    settings = coinbase.get("pools")
    setting = settings[pool] if isinstance(settings, list) and len(settings) > pool else None
    if not isinstance(setting, dict) or _number(setting.get("mode")) is None:
        return {}
    mode = int(setting["mode"])
    v: dict = {"coinbase_mode": COINBASE_MODES.get(mode, str(mode))}
    if (fee := _number(setting.get("maxFee"))) is not None:
        v["coinbase_max_fee"] = fee
    v["coinbase_enforced"] = bool(setting.get("force"))
    headers = coinbase.get("blockHeaders")
    header = (
        next(
            (h for h in headers if isinstance(h, dict) and h.get("pool") == pool),
            None,
        )
        if isinstance(headers, list)
        else None
    )
    if mode > 0 and header is not None and "verificationOk" in header:
        v["coinbase_ok"] = bool(header["verificationOk"])
        for key, source in (("coinbase_checks", "verificationCheckCount"), ("coinbase_fails", "verificationFailCount")):
            if (count := _number(header.get(source))) is not None:
                v[key] = int(count)
        total, mine = (
            _number(header.get("coinbaseValueTotalSatoshis")),
            _number(header.get("coinbaseValueUserSatoshis")),
        )
        if total and mine is not None:
            v["coinbase_share"] = round(mine / total * 100, 2)
    pools = info.get("dashboardPools")
    entry = pools[pool] if isinstance(pools, list) and len(pools) > pool else None
    if isinstance(entry, dict) and (blocked := entry.get("verifyBlocked")):
        v["coinbase_blocked"] = str(blocked)
    return v


def using_fallback(info: dict) -> bool | None:
    if "isUsingFallbackStratum" in info:
        return bool(info["isUsingFallbackStratum"])
    stratum = info.get("stratum")
    if isinstance(stratum, dict) and "usingFallback" in stratum:
        return bool(stratum["usingFallback"])
    return None


# The firmware lines, as firmware_kind() tells them apart
AXEOS = "axeos"
NERDQAXE = "nerdqaxe"
NERDOS = "nerdos"
OTHER = "other"
FIRMWARE_NAMES = {
    AXEOS: "AxeOS",
    NERDQAXE: "NerdQAxe (C++)",
    NERDOS: "NerdOS (Rust)",
    OTHER: "an AxeOS fork",
}
# NerdOS's pause states (miningState); the chain mines in the others
NOT_MINING_STATES = ("pausing", "paused")


def _major(version) -> int | None:
    match = re.match(r"v?(\d+)\.", str(version or ""))
    return int(match.group(1)) if match else None


def firmware_kind(info: dict) -> str:
    """Which firmware line answers: AxeOS, the C++ NerdQAxe firmware, NerdOS (its Rust successor) or another fork.

    Only the NerdQAxe lines report a deviceModel. NerdOS reports its pause state (miningState, taken from
    its v2 dashboard) and counts from version 2; the C++ line stays at 1.x.
    """
    if "miningState" in info:
        return NERDOS
    if info.get("deviceModel"):
        major = _major(info.get("version"))
        return NERDOS if major is not None and major >= 2 else NERDQAXE
    if str(info.get("boardVersion") or "").isdigit():
        return AXEOS
    return OTHER


def pause_mode(info: dict) -> str | None:
    """How this firmware stops mining: "pause" (and resume), "shutdown" (and restart), or None.

    NerdOS is told by its version too: its miningState comes from the v2 dashboard, and a poll whose
    dashboard request failed must not turn a pause into a shutdown it can only leave by a restart.
    """
    if "miningPaused" in info or "miningState" in info or firmware_kind(info) == NERDOS:
        return "pause"
    if "shutdown" in info:
        return "shutdown"
    return None


def chips(info: dict) -> list[dict]:
    """Per ASIC: hash rate (GH/s), errors and temperature, as far as the firmware reports them."""
    temps = [_number(t) for t in info.get("asicTemps") or [] if not isinstance(t, dict)]
    out: list[dict] = []
    monitor = info.get("hashrateMonitor")
    asics = monitor.get("asics") if isinstance(monitor, dict) else None
    if isinstance(asics, list) and asics:
        for asic in asics:
            asic = asic if isinstance(asic, dict) else {}
            out.append({"hashrate": _number(asic.get("total")), "errors": _number(asic.get("errorCount"))})
    elif isinstance(info.get("chips"), list):
        # The NerdQAxe v2 dashboard: valid and error hash rate per chip
        for chip in info["chips"]:
            chip = chip if isinstance(chip, dict) else {}
            valid, error = _number(chip.get("hashRate")), _number(chip.get("errorHashRate"))
            out.append(
                {
                    "hashrate": None if valid is None else round(valid + (error or 0), 2),
                    "error_hashrate": error,
                }
            )
    for i, temp in enumerate(temps):
        if i >= len(out):
            out.append({})
        out[i]["temp"] = temp
    return out


def normalize(info: dict) -> dict:
    """The miner's values under one set of names, whatever its firmware calls them."""
    v: dict = {}

    def put(key: str, value) -> None:
        if value is not None:
            v[key] = value

    n = info.get
    for key, source in (
        ("hashrate", "hashRate"),
        ("hashrate_1m", "hashRate_1m"),
        ("hashrate_10m", "hashRate_10m"),
        ("hashrate_1h", "hashRate_1h"),
        ("hashrate_1d", "hashRate_1d"),
        ("expected_hashrate", "expectedHashrate"),
        ("power", "power"),
        ("max_power", "maxPower"),
        ("voltage", "voltage"),
        ("nominal_voltage", "nominalVoltage"),
        ("core_voltage", "coreVoltage"),
        ("core_voltage_actual", "coreVoltageActual"),
        ("temp", "temp"),
        ("temp2", "temp2"),
        ("vr_temp", "vrTemp"),
        ("vr_temp_int", "vrTempInt"),
        ("target_temp", "temptarget"),
        ("frequency", "frequency"),
        ("core_count", "smallCoreCount"),
        ("asic_count", "asicCount"),
        ("error_rate", "errorPercentage"),
        ("pool_diff", "poolDifficulty"),
        ("block_height", "blockHeight"),
        ("shares_accepted", "sharesAccepted"),
        ("shares_rejected", "sharesRejected"),
        ("total_blocks_found", "totalFoundBlocks"),
        ("fan_speed", "fanspeed"),
        ("fan_rpm", "fanrpm"),
        ("wifi_rssi", "wifiRSSI"),
        ("pool_response", "responseTime"),
        ("pool_ping", "lastpingrtt"),
        ("uptime", "uptimeSeconds"),
        ("free_heap", "freeHeap"),
        ("duplicate_nonces", "duplicateHWNonces"),
        ("work_received", "workReceived"),
    ):
        put(key, _number(n(source)))

    if (current := _number(n("current"))) is not None:
        v["current"] = round(current / 1000, 2)  # reported in mA
    if (loss := _number(n("recentpingloss"))) is not None:
        v["ping_loss"] = round(loss * 100, 1)  # reported as a fraction
    put("blocks_found", _number(n("blockFound", n("foundBlocks"))))
    fans = _number(n("fanCount")) or 0
    if "fan2rpm" in info or fans > 1:
        put("fan2_rpm", _number(n("fan2rpm", n("fanrpm2"))))
    if fans > 1:
        put("fan2_speed", _number(n("fanspeed2")))
    if v.get("power") is not None and (v.get("hashrate") or 0) > 0:
        v["efficiency"] = round(v["power"] / (v["hashrate"] / 1000), 2)

    put("best_diff", parse_difficulty(n("bestDiff")))
    put("best_session_diff", parse_difficulty(n("bestSessionDiff")))
    put("network_diff", parse_difficulty(n("networkDifficulty")))

    if "miningPaused" in info:
        v["mining"] = not bool(info["miningPaused"])
    elif "miningState" in info:
        # NerdOS: paused in place, or shut down (no mining until a restart)
        v["mining"] = not info.get("shutdown") and info["miningState"] not in NOT_MINING_STATES
    elif "shutdown" in info:
        v["mining"] = not bool(info["shutdown"])

    fallback = using_fallback(info)
    put("using_fallback", fallback)
    # The same pool as fallback: "on the fallback" then only means it is trying its pool again
    same = (n("stratumURL"), n("stratumPort"), n("stratumUser")) == (
        n("fallbackStratumURL"),
        n("fallbackStratumPort"),
        n("fallbackStratumUser"),
    )
    if same and n("stratumURL"):
        v["fallback_same"] = True
    v.update(coinbase_values(info, fallback))
    url, port = (n("fallbackStratumURL"), n("fallbackStratumPort")) if fallback else (n("stratumURL"), n("stratumPort"))
    if url:
        v["pool"] = f"{url}:{port}" if port else str(url)
    if user := (n("fallbackStratumUser") if fallback else n("stratumUser")):
        v["pool_user"] = str(user)
    pools = _pools(info)
    if any("connected" in pool for pool in pools):
        v["pool_connected"] = all(pool.get("connected") for pool in pools)
    put("overheat", _flag(n("overheat_mode")))
    put("auto_fan", _flag(n("autofanspeed")))
    put("overclock", _flag(n("overclockEnabled")))

    if n("lastResetReason") is not None:
        v["reset_reason"] = str(n("lastResetReason")).removeprefix("SYSTEM.RESET_")
    elif n("resetReason") is not None:
        v["reset_reason"] = str(n("resetReason"))
    for key, source in (
        ("model", "deviceModel"),
        ("board", "boardVersion"),
        ("asic_model", "ASICModel"),
        ("version", "version"),
        ("hostname", "hostname"),
        ("mac", "macAddr"),
    ):
        if n(source) not in (None, ""):
            v[key] = str(n(source))
    return v


def local_day(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


class Miner:
    """Reads one miner every poll_seconds and keeps its counters."""

    def __init__(self, config: MinerConfig, poll_seconds: int, database: Database, network=None):
        self.config = config
        self.name = config.name
        self.slug = config.slug
        self.poll_seconds = poll_seconds
        self.database = database
        # Gives the network difficulty, for the day's totals
        self.network = network
        self.info: dict = {}
        self.values: dict = {}
        self.connected = False
        self.last_seen: float | None = None
        self.error = ""
        self._dashboard: bool | None = None
        # NerdOS's last pause state, for polls whose dashboard request failed
        self._mining_state: str | None = None
        # The live log (/api/ws): None until a log was opened, then whether the firmware has one
        self.log_supported: bool | None = None
        self._wake = asyncio.Event()
        self._last_poll: float | None = None
        self._last_sample = 0.0
        self.recent: deque[dict] = deque()
        self._last_save = 0.0
        # AxeOS: the job counter and when it last went up (None: not seen going up yet), since
        # when it is watched, and since when the pool is lost
        self._work: float | None = None
        self._work_at: float | None = None
        self._work_watch_from: float | None = None
        self._pool_lost_at: float | None = None
        # Since when it is paused, and when it was last resumed, until it is seen mining
        self._paused_since: float | None = None
        self._resumed_at: float | None = None
        self._load()

    # --- counters kept across restarts of the app ----------------------
    def _load(self) -> None:
        state = self.database.load_state(self.slug)
        self.total_hashes = float(state.get("total_hashes") or 0)
        self.session_hashes = float(state.get("session_hashes") or 0)
        self.energy_kwh = float(state.get("energy_kwh") or 0)
        self.best_ever = state.get("best_ever")
        self.first_seen = state.get("first_seen")
        # What was seen last, to notice changes after the app was away
        self._seen = state.get("seen") or {}
        self._paused_since = state.get("paused_since")
        # The last answer: the sensors are set up from it while the miner is off
        self.snapshot = state.get("snapshot") or {}
        if self.snapshot and not self.values:
            self.values = normalize(self.snapshot)

    def state(self) -> dict:
        return {
            "total_hashes": self.total_hashes,
            "session_hashes": self.session_hashes,
            "energy_kwh": self.energy_kwh,
            "best_ever": self.best_ever,
            "first_seen": self.first_seen,
            "seen": self._seen,
            "paused_since": self._paused_since,
            "snapshot": self.snapshot,
        }

    def save(self) -> None:
        self.database.save_state(self.slug, self.state())

    def reset_counters(self) -> None:
        """After the history was deleted: start counting again from now."""
        self.total_hashes = self.session_hashes = self.energy_kwh = 0.0
        self.best_ever = self.values.get("best_diff")
        self.first_seen = time.time()
        self.save()

    # --- reading -------------------------------------------------------
    async def run(self, session: aiohttp.ClientSession) -> None:
        """Poll until cancelled."""
        try:
            while True:
                await self.poll(session)
                self._wake.clear()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._wake.wait(), self.poll_seconds)
        finally:
            self.save()

    async def _request(self, session: aiohttp.ClientSession, method: str, path: str) -> tuple[int, str, str]:
        try:
            async with (
                asyncio.timeout(REQUEST_TIMEOUT),
                session.request(method, f"{self.config.url}{path}", allow_redirects=False) as response,
            ):
                return response.status, response.content_type, await response.text(errors="replace")
        except TimeoutError as e:
            raise MinerError(f"no answer from {self.config.host}") from e
        except aiohttp.ClientError as e:
            raise MinerError(f"cannot reach {self.config.host}: {e}") from e

    async def _get_object(self, session, path: str) -> dict:
        status, _, text = await self._request(session, "GET", path)
        if status != 200:
            raise MinerError(f"HTTP {status} from {path}")
        try:
            data = json.loads(text)
        except ValueError as e:
            raise MinerError(f"{path} did not answer with JSON; is this an AxeOS miner?") from e
        if not isinstance(data, dict):
            raise MinerError(f"{path} did not answer with an object")
        return data

    async def _get_dashboard(self, session) -> dict | None:
        """The NerdQAxe v2 dashboard with per-chip hash rates, or None when the firmware has none."""
        status, content_type, text = await self._request(session, "GET", "/api/v2/dashboard")
        # Unknown addresses redirect to the captive portal or serve the web UI
        if 300 <= status < 400 or status == 404 or (status == 200 and content_type != "application/json"):
            return None
        if status != 200:
            raise MinerError(f"HTTP {status} from /api/v2/dashboard")
        try:
            data = json.loads(text)
        except ValueError:
            return None
        return data if isinstance(data, dict) else None

    async def poll(self, session: aiohttp.ClientSession) -> None:
        now = time.time()
        try:
            info = await self._get_object(session, "/api/system/info")
            # Only the NerdQAxe fork reports a deviceModel; its per-chip hash rates are in the v2 dashboard
            if "deviceModel" in info and self._dashboard is not False:
                try:
                    dashboard = await self._get_dashboard(session)
                except MinerError as e:
                    logger.debug(f"{self.name}: dashboard: {e}")
                else:
                    self._dashboard = dashboard is not None
                    if dashboard is not None:
                        performance = dashboard.get("performance")
                        info["chips"] = performance.get("chips", []) if isinstance(performance, dict) else []
                        # NerdOS pauses in place and says so only here
                        system = dashboard.get("system")
                        if isinstance(system, dict) and isinstance(system.get("miningState"), str):
                            info["miningState"] = system["miningState"]
                            self._mining_state = info["miningState"]
                        # NerdOS's coinbase check
                        if isinstance(dashboard.get("coinbase"), dict):
                            info["coinbase"] = dashboard["coinbase"]
                            stratum = dashboard.get("stratum")
                            if isinstance(stratum, dict) and isinstance(stratum.get("pools"), list):
                                info["dashboardPools"] = stratum["pools"]
            # A failed dashboard request (a weak Wi-Fi link) says nothing about the pause: keep the
            # last state instead of showing a paused miner as mining
            if "miningState" not in info and self._mining_state is not None:
                info["miningState"] = self._mining_state
        except MinerError as e:
            if self.connected or (self.last_seen is None and not self.error):
                logger.info(f"{self.name}: unreachable, probably switched off: {e}")
                self._event(now, "offline", "warn", "Not answering")
            self.connected = False
            self.error = str(e)
            self._last_poll = None
            return

        was_connected = self.connected
        self.connected = True
        self.error = ""
        self.last_seen = now
        if self.first_seen is None:
            self.first_seen = now
        if not was_connected and self._seen:
            self._event(now, "online", "ok", "Answering again")
        self.info = info
        self.snapshot = info
        values = normalize(info)
        self._account(values, now)
        self.values = values
        await self._check_resumed(session, now)

    def _pool_state(self, v: dict, now: float, restarted: bool) -> None:
        """Whether the miner has its pool: as the firmware says (NerdOS), or from the jobs coming in
        (AxeOS). Adds pool_connected (when known) and pool_lost_at to the values."""
        work = v.get("work_received")
        if "pool_connected" not in v and work is not None:
            paused = v.get("mining") is False
            if restarted or paused or self._work is None or work < self._work:
                # Start watching again: after a restart, while paused, and at the first answer
                self._work, self._work_at, self._work_watch_from = work, None, now
            elif work > self._work:
                self._work, self._work_at = work, now
            uptime = v.get("uptime")
            if paused or (uptime is not None and uptime < POOL_STARTUP_SECONDS):
                pass  # no judgement while paused or starting
            elif self._work_at is not None and now - self._work_at < POOL_SILENT_SECONDS:
                v["pool_connected"] = True
            elif work == 0 or now - (self._work_at or self._work_watch_from) >= POOL_SILENT_SECONDS:
                v["pool_connected"] = False
        if v.get("pool_connected") is False:
            if self._pool_lost_at is None:
                # Lost since its last job, when that was seen; else since now
                self._pool_lost_at = self._work_at if v.get("work_received") is not None and self._work_at else now
            v["pool_lost_at"] = self._pool_lost_at
        else:
            self._pool_lost_at = None

    def _event(self, ts: float, kind: str, level: str, text: str) -> None:
        self.database.add_event(ts, self.slug, kind, level, text)

    def _account(self, v: dict, now: float) -> None:
        """Count the work and energy since the last poll, and notice what changed."""
        seen = self._seen
        last = self.values if self._last_poll is not None else {}
        dt = now - self._last_poll if self._last_poll is not None else 0.0
        if dt > GAP_POLLS * self.poll_seconds + REQUEST_TIMEOUT:
            dt = 0.0
        self._last_poll = now

        uptime = v.get("uptime")
        restarted = uptime is not None and seen.get("uptime") is not None and uptime + 5 < seen["uptime"]
        if restarted:
            self.session_hashes = 0.0
            self._event(
                now, "restart", "info", f"Restarted ({v['reset_reason']})" if v.get("reset_reason") else "Restarted"
            )

        hashes = kwh = 0.0
        if dt > 0:
            rate = ((last.get("hashrate") or 0) + (v.get("hashrate") or 0)) / 2
            hashes = rate * 1e9 * dt
            if last.get("power") is not None and v.get("power") is not None:
                kwh = (last["power"] + v["power"]) / 2 * dt / 3_600_000
        self.total_hashes += hashes
        self.session_hashes += hashes
        self.energy_kwh += kwh

        # A new best share of this session: one of the tickets that came closest
        best = v.get("best_session_diff")
        new_best = None
        previous = None if restarted else seen.get("best_session_diff")
        if best and (previous is None or best > previous):
            new_best = best
            self.database.add_best(int(now), self.slug, best)
        if (ever := v.get("best_diff")) is not None or new_best is not None:
            top = max(x for x in (ever, new_best) if x is not None)
            if self.best_ever is not None and top > self.best_ever:
                self._event(now, "best", "ok", f"New best share ever: {format_difficulty(top)}")
            self.best_ever = top if self.best_ever is None else max(self.best_ever, top)

        shares = v.get("shares_accepted")
        new_shares = 0
        if shares is not None:
            before = None if restarted else seen.get("shares_accepted")
            if restarted:
                new_shares = int(shares)
            elif before is not None and shares >= before:
                new_shares = int(shares - before)

        blocks = v.get("blocks_found")
        if (
            blocks is not None
            and seen.get("blocks_found") is not None
            and blocks > seen["blocks_found"]
            and not restarted
        ):
            self._event(now, "block", "ok", "BLOCK FOUND! Check your wallet.")

        mining = v.get("mining")
        if mining is not False:
            self._paused_since = None
        elif self._paused_since is None:
            self._paused_since = now
        self._pool_state(v, now, restarted)
        if mining is not None and seen.get("mining") is not None and mining != seen["mining"]:
            self._event(now, "resumed" if mining else "paused", "info", "Mining again" if mining else "Paused")
        fallback = v.get("using_fallback")
        if (
            fallback is not None
            and seen.get("using_fallback") is not None
            and fallback != seen["using_fallback"]
            and not v.get("fallback_same")
        ):
            self._event(
                now,
                "pool",
                "warn" if fallback else "ok",
                f"On the fallback pool {v.get('pool', '')}".strip()
                if fallback
                else f"Back on {v.get('pool', 'its pool')}",
            )
        connected = v.get("pool_connected")
        if connected is not None and seen.get("pool_connected") is not None and connected != seen["pool_connected"]:
            self._event(now, "pool", "ok" if connected else "warn", "Pool connected" if connected else "Pool lost")
        checked = v.get("coinbase_ok")
        if checked is not None and seen.get("coinbase_ok") is not None and checked != seen["coinbase_ok"]:
            self._event(
                now,
                "coinbase",
                "ok" if checked else "bad",
                "Coinbase check passes again"
                if checked
                else "Coinbase check failed: the pool's block doesn't pay you as it should",
            )
        blocked = v.get("coinbase_blocked")
        if blocked and blocked != seen.get("coinbase_blocked"):
            self._event(now, "coinbase", "bad", f"Pool blocked by the coinbase check: {blocked.replace('_', ' ')}")
        overheat = v.get("overheat")
        if overheat and not seen.get("overheat"):
            self._event(now, "overheat", "bad", "Overheated: the firmware turned it down")
        version = v.get("version")
        if version and seen.get("version") and version != seen["version"]:
            self._event(now, "firmware", "info", f"Firmware {seen['version']} → {version}")

        network = self.network.difficulty() if self.network else None
        mining_s = dt if dt and mining is not False and (v.get("hashrate") or 0) > 0 else 0.0
        if dt or new_best or new_shares:
            self.database.add_day(
                local_day(now),
                self.slug,
                hashes=hashes,
                kwh=kwh,
                best=new_best,
                shares=max(0, new_shares),
                mining_s=mining_s,
                network=network,
            )

        self._seen = {
            key: v[key]
            for key in (
                "uptime",
                "best_session_diff",
                "shares_accepted",
                "blocks_found",
                "mining",
                "using_fallback",
                "pool_connected",
                "coinbase_ok",
                "coinbase_blocked",
                "overheat",
                "version",
            )
            if key in v
        }
        sample = {key: v.get(key) for key in ("hashrate", "power", "temp", "vr_temp")}
        sample["fan"] = v.get("fan_speed")
        sample["mining"] = None if mining is None else int(mining)
        self.recent.append({"ts": int(now), **sample})
        while self.recent and self.recent[0]["ts"] < now - RECENT_SECONDS:
            self.recent.popleft()
        if now - self._last_sample >= SAMPLE_SECONDS:
            self._last_sample = now
            self.database.add_sample(int(now), self.slug, sample)
        if now - self._last_save >= SAVE_SECONDS:
            self._last_save = now
            self.save()

    # --- commands, from the Mining switch and the Restart button -------
    @property
    def pause_mode(self) -> str | None:
        return pause_mode(self.info or self.snapshot)

    async def _post(self, session, path: str) -> None:
        status, _, _ = await self._request(session, "POST", path)
        if status >= 400:
            raise MinerError(f"HTTP {status} from {path}")

    @property
    def firmware(self) -> str:
        return firmware_kind(self.info or self.snapshot)

    async def set_mining(self, session, on: bool) -> None:
        mode = self.pause_mode
        if on and mode == "pause" and (self.info or self.snapshot).get("shutdown"):
            # NerdOS refuses a resume while shut down (by its shutdown action or the display):
            # only a restart gets it mining again
            await self._post(session, "/api/system/restart")
        elif mode == "pause" and on:
            await self._resume(session)
        elif mode == "pause":
            await self._post(session, "/api/system/pause")
        elif mode == "shutdown":
            # The C++ NerdQAxe firmware can't resume in place: a restart starts it mining again
            await self._post(session, "/api/system/restart" if on else "/api/system/shutdown")
        else:
            raise MinerError("this firmware can't pause mining")
        if not on:
            self._resumed_at = None
        logger.info(f"{self.name}: {'resume' if on else 'pause'} sent")
        self._wake.set()

    async def _resume(self, session) -> None:
        """Mine again after a pause: a resume in place, or a restart after a long pause."""
        paused = time.time() - self._paused_since if self._paused_since is not None else 0
        if paused > LONG_PAUSE_SECONDS:
            logger.info(f"{self.name}: paused for {round(paused / 60)} min, restarting it instead of a resume")
            await self._post(session, "/api/system/restart")
            return
        try:
            await self._post(session, "/api/system/resume")
        except MinerError as e:
            logger.warning(f"{self.name}: the resume failed ({e}), restarting it")
            await self._post(session, "/api/system/restart")
            return
        self._resumed_at = time.time()

    async def _check_resumed(self, session, now: float) -> None:
        """Restart a miner, once, that doesn't mine a while after a resume."""
        if self._resumed_at is None:
            return
        since = now - self._resumed_at
        uptime = self.values.get("uptime")
        # Hashing, or it restarted by itself meanwhile (some firmware resumes that way): nothing to do
        if (self.values.get("mining") and self.values.get("hashrate")) or (uptime is not None and uptime < since):
            self._resumed_at = None
            return
        if since < RESUME_CHECK_SECONDS:
            return
        self._resumed_at = None
        try:
            await self._post(session, "/api/system/restart")
        except MinerError as e:
            logger.warning(f"{self.name}: not mining after a resume, and the restart failed: {e}")
            return
        logger.warning(f"{self.name}: not mining {round(since)} s after a resume, restart sent")
        self._event(now, "restart", "warn", "Didn't mine again after a pause: restart sent")

    async def restart(self, session) -> None:
        self._resumed_at = None
        await self._post(session, "/api/system/restart")
        logger.info(f"{self.name}: restart sent")
        self._wake.set()

    # --- for the pages ---------------------------------------------------
    def summary(self) -> dict:
        return {
            "name": self.name,
            "slug": self.slug,
            "host": self.config.host,
            "connected": self.connected,
            "last_seen": self.last_seen,
            "error": self.error,
            "values": dict(self.values),
            "chips": chips(self.info or self.snapshot),
            "pause_mode": self.pause_mode,
            "firmware": self.firmware,
            "firmware_name": FIRMWARE_NAMES[self.firmware],
            "log_supported": self.log_supported,
            "total_hashes": self.total_hashes,
            "session_hashes": self.session_hashes,
            "energy_kwh": round(self.energy_kwh, 4),
            "best_ever": self.best_ever,
            "first_seen": self.first_seen,
        }
