"""The dashboard, served through Home Assistant's ingress."""

import asyncio
import contextlib
import json
import logging
import os
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

import asyncssh
from aiohttp import web

from .boxtalk import BoxTalkError, ConfigRefused
from .config import APP_VERSION, DATA_DIR
from .control import CommandRefused
from .database import Database, backup_copy, database_report
from .donate import DonatePrompt
from .history import ARCHIVES
from .metrics import METRIC_BY_KEY, METRICS
from .monitor import ToonMonitor, ToonNotConnected
from .mqtt import MqttPublisher
from .optimizer import EXPECTED_DAYS, OUTCOMES, Optimizer, load_result, parse_test
from .stats import BUCKETS, Stats, buckets_csv

logger = logging.getLogger(__name__)

WEB_DIR = Path(__file__).resolve().parent / "web"
# Home Assistant's ingress proxy
INGRESS_ADDRESS = "172.30.32.2"
MAX_RANGE_HOURS = 24 * 3660


def public_config(config) -> dict:
    """The options to show. Passwords stay out; for the MQTT user only whether there is one."""
    return {
        "ssh_host": config.ssh_host,
        "ssh_port": config.ssh_port,
        "ssh_username": config.ssh_username,
        "trust_new_host_key": config.trust_new_host_key,
        "import_history": config.import_history,
        "raw_retention_days": config.raw_retention_days,
        "mqtt_enabled": config.mqtt_enabled,
        "mqtt_base_topic": config.mqtt_base_topic,
        "mqtt_discovery_prefix": config.mqtt_discovery_prefix,
        "log_level": config.log_level,
        "gas_kwh_per_m3": config.gas_kwh_per_m3,
        "read_only": config.read_only,
        "boiler_name": config.boiler_name,
        "prices": config.prices,
    }


def next_change(monitor: ToonMonitor) -> dict:
    """When the week program changes next, in real time: the Toon counts with its own clock."""
    schedule = monitor.schedule
    result = {"time": None, "state": None}
    try:
        toon_time = int(schedule.get("nextTime") or 0)
    except ValueError:
        toon_time = 0
    if toon_time > 0:
        result["time"] = toon_time - float(monitor.values.get("clock_offset") or 0)
    with contextlib.suppress(KeyError, ValueError):
        result["state"] = int(schedule["nextState"])
    return result


class WebUI:
    """The dashboard's page and its small JSON API."""

    def __init__(self, port: int, database: Database, monitor: ToonMonitor, mqtt: MqttPublisher, external=None):
        self.port = port
        self.database = database
        self.monitor = monitor
        self.mqtt = mqtt
        self.external = external
        # A backup cut short by a crash must not stay behind in the app's storage
        for stale in database.path.parent.glob("backup-*.db"):
            stale.unlink(missing_ok=True)
        extra = tuple(sorted(external.keys)) if external else ()
        self.stats = Stats(database.path, monitor.config.gas_kwh_per_m3, extra, monitor.config.prices)
        self.optimizer = Optimizer(self.stats)
        # The last "Fetch missing history" on request: running, or what it gave
        self.fill: dict = {}
        self._fill_task: asyncio.Task | None = None
        self.app = web.Application()
        self.app.router.add_get("/", self._index)
        self.app.router.add_get("/api/status", self._status)
        self.app.router.add_get("/api/history", self._history)
        self.app.router.add_get("/api/outages", self._outages)
        DonatePrompt(DATA_DIR / "donate_prompt.json").add_routes(self.app)
        self.app.router.add_get("/api/today", self._today)
        self.app.router.add_get("/api/stats", self._stats)
        self.app.router.add_get("/api/gas-hours", self._gas_hours)
        self.app.router.add_get("/api/optimizer", self._optimizer)
        self.app.router.add_get("/api/tests", self._tests)
        self.app.router.add_post("/api/tests", self._change_tests)
        self.app.router.add_post("/api/control", self._control)
        self.app.router.add_get("/api/program", self._program)
        self.app.router.add_post("/api/program", self._save_program)
        self.app.router.add_post("/api/presets", self._save_presets)
        self.app.router.add_post("/api/data/delete", self._delete_data)
        self.app.router.add_post("/api/history/fill", self._fill_history)
        self.app.router.add_get("/api/backup", self._backup)
        self.app.router.add_get("/api/database", self._database)
        self.app.router.add_get("/api/export/periods.csv", self._export_periods)
        self.app.router.add_get("/api/export/values.csv", self._export_values)
        self.app.router.add_static("/static", WEB_DIR)

    async def start(self) -> None:
        """Serve until cancelled."""
        runner = web.AppRunner(self.app, access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", self.port).start()
        logger.info(f"Dashboard on port {self.port}")
        try:
            await asyncio.Event().wait()
        finally:
            await runner.cleanup()

    async def _index(self, request: web.Request) -> web.Response:
        page = (WEB_DIR / "index.html").read_text().replace("__VERSION__", APP_VERSION)
        return web.Response(
            text=page,
            content_type="text/html",
            # Never let the browser serve a stale cached page after an update
            headers={"Cache-Control": "no-cache, must-revalidate"},
        )

    async def _status(self, request: web.Request) -> web.Response:
        monitor = self.monitor
        return web.json_response(
            {
                "version": APP_VERSION,
                "connected": monitor.connected,
                "connected_since": monitor.connected_since,
                "error": monitor.last_error,
                "now": time.time(),
                "info": {k: monitor.info.get(k) for k in ("vers", "serialNumber", "partNumber") if k in monitor.info},
                "model": monitor.model,
                "adapters": monitor.adapters,
                "values": monitor.values,
                "next": next_change(monitor),
                "metrics": {
                    **{m.key: {"name": m.name, "unit": m.unit, "binary": m.binary} for m in METRICS},
                    **{
                        s["key"]: {"name": s["name"], "unit": s["unit"], "binary": False}
                        for s in (self.external.status() if self.external else [])
                    },
                },
                "config": public_config(monitor.config),
                "external": self.external.status() if self.external else [],
                "mqtt": {"connected": self.mqtt.connected, "broker": self.mqtt.broker},
                "database": self.database.counts(),
                "import": {
                    "running": monitor.importer.running,
                    "total": len(ARCHIVES),
                    "done": sum(self.database.import_position(a.logger, a.rra)[1] for a in ARCHIVES),
                },
                "fill": self.fill,
            }
        )

    async def _history(self, request: web.Request) -> web.Response:
        known = self.external.keys if self.external else set()
        metrics = [m for m in request.query.get("metrics", "").split(",") if m in METRIC_BY_KEY or m in known]
        if not metrics:
            raise web.HTTPBadRequest(text="no known metrics")
        try:
            hours = min(max(1, int(request.query.get("hours", "24"))), MAX_RANGE_HOURS)
            end = int(request.query.get("end", time.time()))
            start = int(request.query.get("start", end - hours * 3600))
        except ValueError as e:
            raise web.HTTPBadRequest(text="hours, start and end must be numbers") from e
        return web.json_response(self.database.history(metrics, start, end))

    async def _optimizer(self, request: web.Request) -> web.Response:
        self.database.flush()
        return web.json_response(await asyncio.to_thread(self.optimizer.report))

    def _all_tests(self) -> list[dict]:
        return [{**test, "result": load_result(test["result"])} for test in self.database.tests()]

    async def _tests(self, request: web.Request) -> web.Response:
        self.database.flush()
        tests = self._all_tests()
        for test in tests:
            test["result"] = await asyncio.to_thread(self.optimizer.test_result, test, tests)
        return web.json_response({"tests": tests})

    async def _change_tests(self, request: web.Request) -> web.Response:
        """Start, end or delete a test. That only writes in the app's own database, never to the Toon."""
        if os.environ.get("SUPERVISOR_TOKEN") and request.remote != INGRESS_ADDRESS:
            return web.json_response({"error": "Use the sidebar"}, status=403)
        if request.content_type != "application/json":
            return web.json_response({"error": "Send JSON"}, status=415)
        try:
            body = await request.json()
        except ValueError:
            body = None
        body = body if isinstance(body, dict) else {}
        tests = self._all_tests()
        running = next((test for test in tests if not test["end_day"]), None)
        today = date.today()
        if body.get("action") == "start":
            if running:
                return web.json_response({"error": "Another test is still running: end that one first"}, status=409)
            try:
                test = parse_test(body, today)
            except ValueError as e:
                return web.json_response({"error": str(e)}, status=400)
            if any(test["day"] < (other["end_day"] or "") for other in tests):
                return web.json_response({"error": "Another test was still running on that day"}, status=400)
            expected = {}
            if (today - date.fromisoformat(test["day"])).days <= EXPECTED_DAYS:
                self.database.flush()
                report = await asyncio.to_thread(self.optimizer.report)
                expected = {a["kind"]: a["share"] for a in report.get("advice", []) if a["kind"] in test["kinds"]}
            self.database.add_test(**test, expected=expected)
        elif body.get("action") == "end":
            if not running or running["id"] != body.get("id") or body.get("outcome") not in OUTCOMES:
                return web.json_response({"error": "That test isn't running"}, status=400)
            self.database.flush()
            result = await asyncio.to_thread(self.optimizer.test_result, running, tests)
            self.database.end_test(running["id"], today.isoformat(), body["outcome"], json.dumps(result))
        elif body.get("action") == "delete":
            if not any(test["id"] == body.get("id") for test in tests):
                return web.json_response({"error": "That test doesn't exist"}, status=404)
            self.database.delete_test(body["id"])
        else:
            return web.json_response({"error": "Unknown action"}, status=400)
        self.optimizer.clear_cache()
        return web.json_response({"ok": True})

    async def _control(self, request: web.Request) -> web.Response:
        """Change the thermostat, from the Dashboard's controls."""
        if self.monitor.config.read_only:
            return web.json_response({"error": "This app is set to read-only"}, status=403)
        # Under Home Assistant only its signed-in ingress proxy may do this, not other apps on the network
        if os.environ.get("SUPERVISOR_TOKEN") and request.remote != INGRESS_ADDRESS:
            return web.json_response({"error": "Use the sidebar"}, status=403)
        # Another site's page can't send this content type without the browser asking first
        if request.content_type != "application/json":
            return web.json_response({"error": "Send JSON"}, status=415)
        try:
            await self.monitor.change(await request.json())
        except ValueError as e:
            return web.json_response({"error": str(e)}, status=400)
        except ToonNotConnected as e:
            return web.json_response({"error": str(e)}, status=503)
        except (CommandRefused, OSError, TimeoutError, asyncssh.Error) as e:
            logger.warning(f"Changing the thermostat failed: {e!r}")
            return web.json_response({"error": f"The change didn't go through: {e}"}, status=502)
        return web.json_response({"ok": True})

    async def _program(self, request: web.Request) -> web.Response:
        """The preset temperatures and the week program, read from the Toon each time."""
        try:
            return web.json_response(await self.monitor.read_program())
        except ToonNotConnected as e:
            return web.json_response({"error": str(e)}, status=503)
        except (ConfigRefused, BoxTalkError, OSError, TimeoutError) as e:
            logger.warning(f"Reading the week program failed: {e!r}")
            return web.json_response({"error": f"The Toon didn't give its program: {e}"}, status=502)

    async def _save_program(self, request: web.Request) -> web.Response:
        return await self._configure(request, self.monitor.save_program)

    async def _save_presets(self, request: web.Request) -> web.Response:
        return await self._configure(request, self.monitor.save_presets)

    async def _configure(self, request: web.Request, save) -> web.Response:
        """Store presets or the week program on the Toon, with the same guards as the Dashboard's controls."""
        if self.monitor.config.read_only:
            return web.json_response({"error": "This app is set to read-only"}, status=403)
        if os.environ.get("SUPERVISOR_TOKEN") and request.remote != INGRESS_ADDRESS:
            return web.json_response({"error": "Use the sidebar"}, status=403)
        if request.content_type != "application/json":
            return web.json_response({"error": "Send JSON"}, status=415)
        try:
            await save(await request.json())
        except ValueError as e:
            return web.json_response({"error": str(e)}, status=400)
        except ToonNotConnected as e:
            return web.json_response({"error": str(e)}, status=503)
        except (ConfigRefused, BoxTalkError, OSError, TimeoutError) as e:
            logger.warning(f"Changing the Toon's configuration failed: {e!r}")
            return web.json_response({"error": f"The change didn't go through: {e}"}, status=502)
        return web.json_response({"ok": True})

    async def _fill_history(self, request: web.Request) -> web.Response:
        """Fetch what's missing from the Toon's own history. Only reads from the Toon; runs in the background."""
        if os.environ.get("SUPERVISOR_TOKEN") and request.remote != INGRESS_ADDRESS:
            return web.json_response({"error": "Use the sidebar"}, status=403)
        if request.content_type != "application/json":
            return web.json_response({"error": "Send JSON"}, status=415)
        if self._fill_task and not self._fill_task.done():
            return web.json_response({"error": "Already fetching"}, status=409)
        if not self.monitor.connected:
            return web.json_response({"error": "The Toon isn't connected"}, status=503)
        if self.monitor.importer.running:
            return web.json_response(
                {"error": "The history import is running. Try again when it has finished."}, status=409
            )
        self.fill = {"running": True, "started": int(time.time())}
        self._fill_task = asyncio.create_task(self._run_fill(), name="fill-history")
        return web.json_response({"ok": True})

    async def _run_fill(self) -> None:
        started = self.fill.get("started")
        try:
            values = await self.monitor.fill_missing()
            self.fill = {"running": False, "started": started, "ended": int(time.time()), "values": values}
            self.stats.clear_cache()
            self.optimizer.clear_cache()
        except (ToonNotConnected, RuntimeError, OSError, TimeoutError, asyncssh.Error, BoxTalkError, ValueError) as e:
            logger.warning(f"Fetching missing history failed: {e!r}")
            self.fill = {"running": False, "started": started, "ended": int(time.time()), "error": str(e)}

    async def _delete_data(self, request: web.Request) -> web.Response:
        """The danger zone: delete everything recorded. The page asks for DELETE to be typed; so does this."""
        # Under Home Assistant only its signed-in ingress proxy may do this, not other apps on the network
        if os.environ.get("SUPERVISOR_TOKEN") and request.remote != INGRESS_ADDRESS:
            return web.json_response({"error": "Use the sidebar"}, status=403)
        if request.content_type != "application/json":
            return web.json_response({"error": "Send JSON"}, status=415)
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict) or body.get("confirm") != "DELETE":
            return web.json_response({"error": "Type DELETE to confirm"}, status=400)
        if self.monitor.importer.running:
            return web.json_response(
                {"error": "The history import is running. Try again when it has finished: Info shows its progress."},
                status=409,
            )
        self.database.flush()
        removed = self.database.wipe()
        self.stats.clear_cache()
        self.optimizer.clear_cache()
        self.monitor.after_wipe()
        logger.warning(f"All recorded data was deleted: {removed}")
        return web.json_response({"ok": True, "removed": removed})

    async def _backup(self, request: web.Request) -> web.StreamResponse:
        """Download a copy of the database. The Toon's SSH key and the options aren't in it."""
        self.database.flush()
        handle, name = tempfile.mkstemp(prefix="backup-", suffix=".db", dir=self.database.path.parent)
        os.close(handle)
        path = Path(name)
        try:
            await asyncio.to_thread(backup_copy, self.database.path, path)
            stamp = time.strftime("%Y%m%d-%H%M")
            response = web.StreamResponse(
                headers={
                    "Content-Type": "application/vnd.sqlite3",
                    "Content-Length": str(path.stat().st_size),
                    "Content-Disposition": f'attachment; filename="toon-{stamp}.db"',
                }
            )
            await response.prepare(request)
            with path.open("rb") as backup:
                while chunk := await asyncio.to_thread(backup.read, 1024 * 1024):
                    await response.write(chunk)
            await response.write_eof()
            return response
        finally:
            path.unlink(missing_ok=True)

    async def _database(self, request: web.Request) -> web.Response:
        self.database.flush()
        report = await asyncio.to_thread(database_report, self.database.path)
        names = {metric.key: metric.name for metric in METRICS}
        if self.external:
            names.update(self.external.names())
        for metric in report["metrics"]:
            metric["name"] = names.get(metric["metric"], metric["metric"])
        return web.json_response(report)

    async def _outages(self, request: web.Request) -> web.Response:
        return web.json_response(self.database.outages())

    async def _today(self, request: web.Request) -> web.Response:
        self.database.flush()
        return web.json_response(await asyncio.to_thread(self.stats.today))

    async def _gas_hours(self, request: web.Request) -> web.Response:
        try:
            day = date.fromisoformat(request.query.get("day", "")).isoformat()
        except ValueError as e:
            raise web.HTTPBadRequest(text="day must be a date") from e
        self.database.flush()
        return web.json_response(await asyncio.to_thread(self.stats.day_gas_hours, day))

    @staticmethod
    def _period(request: web.Request) -> tuple[str, str]:
        today = date.today()
        try:
            first = date.fromisoformat(request.query.get("from", (today - timedelta(days=29)).isoformat()))
            last = date.fromisoformat(request.query.get("to", today.isoformat()))
        except ValueError as e:
            raise web.HTTPBadRequest(text="from and to must be dates") from e
        return first.isoformat(), last.isoformat()

    @staticmethod
    def _bucket(request: web.Request) -> str:
        bucket = request.query.get("bucket", "day")
        if bucket not in BUCKETS:
            raise web.HTTPBadRequest(text="unknown bucket")
        return bucket

    @staticmethod
    def _csv(text: str, name: str) -> web.Response:
        return web.Response(
            text=text,
            content_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    async def _stats(self, request: web.Request) -> web.Response:
        bucket = self._bucket(request)
        first, last = self._period(request)
        self.database.flush()
        return web.json_response(await asyncio.to_thread(self.stats.report, first, last, bucket))

    async def _export_periods(self, request: web.Request) -> web.Response:
        bucket = self._bucket(request)
        first, last = self._period(request)
        self.database.flush()
        report = await asyncio.to_thread(self.stats.report, first, last, bucket)
        return self._csv(buckets_csv(report), f"toon-{bucket}-{first}-{last}.csv")

    async def _export_values(self, request: web.Request) -> web.Response:
        known = self.external.keys if self.external else set()
        metrics = [m for m in request.query.get("metrics", "").split(",") if m in METRIC_BY_KEY or m in known]
        metrics = metrics or [*[m.key for m in METRICS if not m.text], *sorted(known)]
        first, last = self._period(request)
        hourly = request.query.get("source") == "hourly"
        self.database.flush()
        text = await asyncio.to_thread(self.stats.raw_csv, metrics, first, last, hourly)
        return self._csv(text, f"toon-{'hourly' if hourly else 'samples'}-{first}-{last}.csv")
