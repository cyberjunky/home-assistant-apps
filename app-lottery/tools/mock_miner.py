"""Stand-in miners for development: python3 -m tools.mock_miner [--port 18601]

Serves three miners on three ports: an AxeOS miner like the Lucky Miner LV08 (four BM1366, pauses and
resumes in place) on --port, a NerdQAxe+ with the C++ firmware (four BM1368, shuts down and restarts, v2
dashboard with per-chip hash rates) on --port + 1, and a NerdQAxe+ with NerdOS, the Rust firmware (pauses
and resumes in place, miningState in its v2 dashboard) on --port + 2. The numbers wander like the real ones
and shares beat the best now and then. Pause, resume, shutdown and restart work, and each sends a few log
lines a second over /api/ws, one listener at a time, like the real ones.
"""

import argparse
import asyncio
import math
import random
import time

from aiohttp import WSMsgType, web

NETWORK = 149.3e12


class Fake:
    def __init__(self, kind: str):
        self.kind = kind
        self.started = time.time() - random.randint(3600, 5 * 86400)
        self.paused = False
        # NerdOS: shut down (until a restart) besides paused
        self.shutdown = False
        self.down_until = 0.0
        # The one /api/ws listener
        self.log_socket: web.WebSocketResponse | None = None
        self.best_ever = 2.87e9 if kind == "lv08" else 4.21e9
        self.best_session = self.best_of((time.time() - self.started) * self.nominal * 1e9)
        self.last_tick = time.time()
        self.accepted = random.randint(5000, 20000)
        self.rejected = 12
        # NerdOS's coinbase check: 0 off, 1 basic, 2 extended; a failing pool
        self.coinbase_mode = 1
        self.coinbase_fails = False
        self.coinbase_checks = 0
        # The pool: down (POST /mock/pool {"down": true}), and the jobs it sent (AxeOS's workReceived)
        self.pool_down = False
        self.work = 0
        self.work_at = time.time()

    @property
    def nerd(self) -> bool:
        return self.kind in ("nerdqaxe", "nerdos")

    @property
    def mining_state(self) -> str:
        return "paused" if self.paused else "running"

    @property
    def nominal(self) -> float:
        return 4500.0 if self.kind == "lv08" else 2500.0

    @staticmethod
    def best_of(hashes: float) -> float:
        """The best share of this many hashes: below d with a chance of exp(-hashes / (d x 2^32))."""
        return hashes / 2**32 / random.expovariate(1)

    def tick(self) -> None:
        now = time.time()
        if not self.paused:
            share = self.best_of((now - self.last_tick) * self.nominal * 1e9)
            self.best_session = max(self.best_session, share)
            self.best_ever = max(self.best_ever, share)
        self.last_tick = now
        if not self.paused and not self.pool_down:
            self.accepted += random.randint(0, 3)
            # A pool sends a new job about every 30 s
            jobs = int((now - self.work_at) // 30)
            if jobs:
                self.work += jobs
                self.work_at += jobs * 30
        else:
            self.work_at = now

    def info(self) -> dict:
        self.tick()
        t = time.time()
        running = not self.paused and not self.shutdown and not self.pool_down
        rate = self.nominal * (0.97 + 0.04 * math.sin(t / 300)) * (1 if running else 0)
        power = (120.0 if self.kind == "lv08" else 72.0) * (1 if running else 0.06)
        base = {
            "power": round(power + random.uniform(-1, 1), 2),
            "voltage": 12050 if self.kind == "lv08" else 11980,
            "current": round(power / 12 * 1000),
            "temp": round(58 + 6 * running + random.uniform(-0.5, 0.5), 1),
            "vrTemp": round(49 + 5 * running, 1),
            "hashRate": round(rate, 1),
            "hashRate_1m": round(rate * 0.99, 1),
            "hashRate_10m": round(self.nominal * 0.985 * running, 1),
            "hashRate_1h": round(self.nominal * 0.98, 1),
            "expectedHashrate": self.nominal,
            "bestDiff": self.best_ever,
            "bestSessionDiff": self.best_session,
            "poolDifficulty": 4096 if self.kind == "lv08" else 2048,
            "networkDifficulty": NETWORK,
            "blockHeight": 925114 + int((t - 1795300000) / 600),
            "sharesAccepted": self.accepted,
            "sharesRejected": self.rejected,
            "frequency": 525 if self.kind == "lv08" else 490,
            "coreVoltage": 1200 if self.kind == "lv08" else 1150,
            "coreVoltageActual": 1194,
            "fanspeed": 72 if self.kind == "lv08" else 55,
            "fanrpm": 5200 if self.kind == "lv08" else 3900,
            "autofanspeed": 1,
            "overheat_mode": 0,
            "errorPercentage": 0.42,
            "uptimeSeconds": int(t - self.started),
            "wifiRSSI": -58 if self.kind == "lv08" else -63,
            "freeHeap": 182000,
            "stratumURL": "solo.ckpool.org",
            "stratumPort": 3333,
            "stratumUser": "bc1qexample.worker",
            "fallbackStratumURL": "pool.nerdminers.org",
            "fallbackStratumPort": 3333,
            "asicTemps": [round(57 + i + 5 * running, 1) for i in range(4)],
            "macAddr": "AA:BB:CC:00:00:01" if self.kind == "lv08" else "AA:BB:CC:00:00:02",
            "hostname": self.kind,
        }
        if self.kind == "lv08":
            base.update(
                {
                    "ASICModel": "BM1366",
                    "asicCount": 4,
                    "smallCoreCount": 894,
                    "boardVersion": "LV08",
                    "version": "v2.4.2-lucky",
                    "miningPaused": self.paused,
                    "isUsingFallbackStratum": int(self.pool_down),
                    "workReceived": self.work,
                    "blockFound": 0,
                    "lastpingrtt": 21.4,
                    "recentpingloss": 0.0,
                    "hashrateMonitor": {
                        "asics": [
                            {"total": round(rate / 4 + random.uniform(-15, 15), 1), "errorCount": 30 + i}
                            for i in range(4)
                        ]
                    },
                }
            )
        else:
            base.update(
                {
                    "ASICModel": "BM1368",
                    "deviceModel": "NerdQAxe+",
                    "asicCount": 4,
                    "version": "v2.0.0-beta.2" if self.kind == "nerdos" else "v1.0.31",
                    # NerdOS pauses in place; the C++ line only shuts down
                    "shutdown": self.shutdown if self.kind == "nerdos" else self.paused,
                    "foundBlocks": 0,
                    "totalFoundBlocks": 0,
                    "responseTime": 34.0,
                    "lastResetReason": "SYSTEM.RESET_POWERON",
                    "stratum": {"usingFallback": False, "pools": [{"connected": not self.pool_down}]},
                    "fanCount": 1,
                }
            )
            if self.kind == "nerdos":
                base.update({"lastpingrtt": 9.86, "recentpingloss": 0.0})
        return base


def make_app(fake: Fake) -> web.Application:
    app = web.Application()

    def up() -> None:
        if time.time() < fake.down_until:
            raise web.HTTPServiceUnavailable()

    async def info(request):
        up()
        return web.json_response(fake.info())

    async def dashboard(request):
        up()
        if not fake.nerd:
            raise web.HTTPNotFound()
        rate = 0 if fake.paused or fake.shutdown else fake.nominal / 4
        chips = [
            {"hashRate": round(rate + random.uniform(-10, 10), 1), "errorHashRate": round(random.uniform(0, 3), 2)}
            for _ in range(4)
        ]
        dashboard = {"performance": {"chips": chips}}
        if fake.kind == "nerdos":
            dashboard["system"] = {"shutdown": fake.shutdown, "miningState": fake.mining_state}
            fake.coinbase_checks += 1
            header = {"pool": 0, "blockHeight": 978330, "networkDifficulty": NETWORK, "scriptSig": "ckpool/solo/"}
            if fake.coinbase_mode:
                header.update(
                    {
                        "coinbaseValueTotalSatoshis": 312500000,
                        "coinbaseValueUserSatoshis": 0 if fake.coinbase_fails else 306250000,
                        "verificationOk": not fake.coinbase_fails,
                        "verificationFailCount": 1 if fake.coinbase_fails else 0,
                        "verificationCheckCount": fake.coinbase_checks,
                    }
                )
            dashboard["coinbase"] = {
                "blockHeaders": [header],
                "pools": [{"mode": fake.coinbase_mode, "maxFee": 3, "force": False}] * 2,
            }
            dashboard["stratum"] = {"pools": [{"connected": True, "active": True, "verifyBlocked": ""}]}
        return web.json_response(dashboard)

    async def command(request):
        up()
        action = request.match_info["action"]
        if action in ("pause", "resume") and fake.shutdown:
            # NerdOS refuses pause and resume while shut down: only a restart gets it mining again
            return web.json_response({"ok": False, "miningState": fake.mining_state}, status=409)
        if action == "pause" and fake.kind in ("lv08", "nerdos"):
            fake.paused = True
        elif action == "resume" and fake.kind in ("lv08", "nerdos"):
            fake.paused = False
        elif action == "shutdown" and fake.kind == "nerdqaxe":
            fake.paused = True
        elif action == "shutdown" and fake.kind == "nerdos":
            fake.shutdown = True
        elif action == "restart":
            fake.paused = fake.shutdown = False
            fake.started = time.time() + 8
            fake.best_session = 0
            fake.last_tick = time.time()
            fake.down_until = time.time() + 8
        else:
            raise web.HTTPNotFound()
        return web.json_response({"ok": True})

    async def log(request):
        up()
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        # One listener at a time, the newest, like the firmware
        if fake.log_socket is not None:
            await fake.log_socket.close()
        fake.log_socket = socket
        sender = asyncio.create_task(send_log(socket))
        try:
            async for message in socket:
                if message.type == WSMsgType.ERROR:
                    break
        finally:
            sender.cancel()
            if fake.log_socket is socket:
                fake.log_socket = None
        return socket

    async def send_log(socket: web.WebSocketResponse) -> None:
        tick = 0
        while not socket.closed:
            tick += 1
            ms = int((time.time() - fake.started) * 1000)
            info = fake.info()
            lines = [
                f"\x1b[0;32mI ({ms}) power_management: vin: 12.0, pin: {info['power']}, "
                f"vr-temp: {info['vrTemp']}\x1b[0m\n"
            ]
            if tick % 5 == 0:
                lines.append(f"\x1b[0;33mW ({ms}) stratum: pool response {info.get('responseTime', 30)}ms\x1b[0m\n")
            if tick % 13 == 0:
                lines.append(f"\x1b[0;31mE ({ms}) asic: CRC error on chip 2\x1b[0m\n")
            for line in lines:
                await socket.send_str(line)
            await asyncio.sleep(0.5)

    app.router.add_get("/api/system/info", info)
    app.router.add_get("/api/v2/dashboard", dashboard)
    app.router.add_post("/api/system/{action}", command)
    app.router.add_get("/api/ws", log)

    async def pool(request):
        """Development only: take the pool away ({"down": true}) or give it back. {"fresh": true}: as if
        the miner started while the pool was down, so no job came in at all."""
        body = await request.json()
        fake.pool_down = bool(body.get("down"))
        if body.get("fresh"):
            fake.work = 0
            fake.started = time.time() - 600
        return web.json_response({"pool_down": fake.pool_down})

    app.router.add_post("/mock/pool", pool)
    return app


async def main(port: int) -> None:
    runners = []
    for offset, kind in enumerate(("lv08", "nerdqaxe", "nerdos")):
        runner = web.AppRunner(make_app(Fake(kind)), access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", port + offset).start()
        runners.append(runner)
        print(f"{kind} on http://127.0.0.1:{port + offset}")
    await asyncio.Event().wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18601)
    asyncio.run(main(parser.parse_args().port))
