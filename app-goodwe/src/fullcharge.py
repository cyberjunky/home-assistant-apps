"""A full charge now and then, from the grid when the sun doesn't manage it.

In the dark months the battery can sit near its floor for weeks. The cells are balanced, and the
state of charge is corrected, only near 100%. So when the battery hasn't been full for the set
number of days, it is charged once, slowly, with the first Eco schedule of the inverter.

Safety. The schedule is for today only and has an end time, so the inverter stops by itself if the
app or the connection fails. The charge is ended early when the house and the charge together take
too much from the grid, when the battery is too warm or too cold, on a fault, and when the inverter
turns out not to charge. Then the inverter goes back to General mode, and that is checked.
"""

import asyncio
import contextlib
import json
import logging
import math
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from goodwe import InverterError

logger = logging.getLogger(__name__)

LOOP_SECONDS = 20
FULL_SOC = 100
TOP_SECONDS = 1800  # how long it stays at 100%, for the cells to level out
START_SECONDS = 900  # it must be charging this long after the start
IMPORT_SECONDS = 180  # too much from the grid for this long ends it
CHARGING_W = 100
TEMPERATURE = (5.0, 45.0)
MARGIN_HOURS = 1.0  # on top of the calculated time: charging slows down near the top
LATEST = (23, 45)
MAX_FAILURES = 3  # in a row; after that only by hand
ERRORS = (InverterError, OSError, TimeoutError, ValueError)


class FullCharge:
    def __init__(self, controller, data_dir: Path):
        self.controller = controller
        self.link = controller.link
        self.events = controller.events
        self.file = data_dir / "full_charge.json"
        self.running: dict | None = None  # {started, end, percent, watts, by, soc}
        self.last_full = ""  # date
        self.retry_at = 0
        self.failures = 0
        self.result = ""  # how the last one ended
        self.waiting = ""  # why it isn't charging now though it is due
        self._full_since = 0.0
        self._over_since = 0.0
        self._ending = ""  # the reason, while the inverter still has to go back to General
        self._told = False
        self._busy = asyncio.Lock()  # a step, a start and a stop never run through each other
        self._load()
        self.link.listeners.append(self._on_data)

    # ------------------------------------------------------------------
    def _load(self) -> None:
        try:
            data = json.loads(self.file.read_text())
            self.running = data.get("running") or None
            self.last_full = str(data.get("last_full") or "")
            self.retry_at = int(data.get("retry_at") or 0)
            self.failures = int(data.get("failures") or 0)
            self.result = str(data.get("result") or "")
        except (OSError, ValueError, AttributeError, TypeError):
            pass
        database = getattr(self.events, "database", None)
        if not self.last_full and database is not None:
            self.last_full = database.last_full_day() or ""

    def _save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        keys = ("running", "last_full", "retry_at", "failures", "result")
        self.file.write_text(json.dumps({k: getattr(self, k) for k in keys}, indent=2))

    def _on_data(self, data: dict) -> None:
        today = date.today().isoformat()
        if float(data.get("battery_soc") or 0) >= FULL_SOC and self.last_full != today:
            self.last_full = today
            self._save()

    # ------------------------------------------------------------------
    @property
    def settings(self):
        return self.controller.settings

    def due_on(self) -> date:
        """The day the next one is due; today when the battery was never seen full."""
        if not self.last_full:
            return date.today()
        return date.fromisoformat(self.last_full) + timedelta(days=int(self.settings.full_every_days))

    def _hours(self, soc: float, watts: float) -> float:
        capacity = self.controller.settings.battery_capacity_kwh
        return capacity * (100 - soc) / 100 / 0.92 / (watts / 1000) + TOP_SECONDS / 3600

    def view(self) -> dict:
        watts = int(self.settings.full_power_w)
        soc = float(self.link.data.get("battery_soc") or 0)
        capacity = self.controller.settings.battery_capacity_kwh
        return {
            "available": self.link.is_es,
            "running": self.running,
            "ending": self._ending,
            "last_full": self.last_full or None,
            "days_ago": (date.today() - date.fromisoformat(self.last_full)).days if self.last_full else None,
            "next": self.due_on().isoformat() if self.settings.full_charge else None,
            "retry_at": self.retry_at if self.retry_at > time.time() else None,
            "paused": self.failures >= MAX_FAILURES,
            "result": self.result,
            "waiting": self.waiting,
            "hours": round(self._hours(soc, watts), 1) if capacity and watts else None,
            "kwh": round(capacity * (100 - soc) / 100 / 0.92, 1) if capacity else None,
        }

    # ------------------------------------------------------------------
    async def run(self) -> None:
        while True:
            await asyncio.sleep(LOOP_SECONDS)
            try:
                await self.step()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.warning(f"Full charge: {e}", exc_info=True)

    async def step(self) -> None:
        async with self._busy:
            await self._step()

    async def _step(self) -> None:
        if self.link.inverter is None:
            return
        if self._ending:
            await self._end(self._ending)
        elif self.running:
            await self._watch()
        elif self.settings.full_charge:
            self.waiting = self._why_not_now()
            if not self.waiting:
                with contextlib.suppress(*ERRORS):  # reported by start
                    await self._start("schedule")

    def _why_not_now(self) -> str:
        now = datetime.now()
        due = self.due_on()
        if now.date() < due:
            return f"not needed until {due.isoformat()}"
        if self.failures >= MAX_FAILURES:
            return f"stopped trying after {MAX_FAILURES} failures; start it by hand"
        if time.time() < self.retry_at:
            return f"trying again after {datetime.fromtimestamp(self.retry_at):%a %H:%M}"
        if now.hour < int(self.settings.full_start_hour):
            return f"starts at {int(self.settings.full_start_hour)}:00"
        if self.controller.sun_fills_battery():
            return "waiting: the sun is expected to fill the battery today"
        return self._blocked()

    def _blocked(self) -> str:
        """What makes a charge from the grid impossible right now, empty when nothing does."""
        if not self.link.is_es:
            return "only known for the ES series"
        if not self.link.fresh:
            return "no fresh data from the inverter"
        data = self.link.data
        if not self.controller.settings.battery_capacity_kwh or not self.link.settings_at:
            return "the inverter's settings were not read yet"
        if not self.link.rated_w:
            return "the inverter's rated power isn't known"
        if float(data.get("battery_soc") or 0) >= FULL_SOC:
            return "the battery is full"
        temperature = data.get("battery_temperature")
        if temperature is not None and not TEMPERATURE[0] <= float(temperature) <= TEMPERATURE[1]:
            return f"the battery is {float(temperature):.0f} °C"
        if str(data.get("error_codes") or "0") not in ("0", "None"):
            return "the inverter reports a fault"
        watts = int(self.settings.full_power_w)
        importing = float(data.get("pgrid") or 0)
        if importing + watts > int(self.settings.full_max_import_w):
            return f"the house takes {importing:.0f} W from the grid, too much to add {watts} W"
        hours = self._hours(float(data.get("battery_soc") or 0), watts)
        now = datetime.now()
        if now + timedelta(hours=hours) > now.replace(hour=LATEST[0], minute=LATEST[1], second=0):
            return f"it takes {hours:.1f} hours, more than is left of today"
        return ""

    async def start(self, by: str) -> None:
        """Start charging. Raises with the reason when it can't."""
        async with self._busy:
            await self._start(by)

    async def _start(self, by: str) -> None:
        if self.running or self._ending:
            raise ValueError("A full charge is already running")
        reason = self._blocked()
        if reason:
            raise ValueError(f"Not now: {reason}")
        watts = int(self.settings.full_power_w)
        soc = float(self.link.data.get("battery_soc") or 0)
        percent = min(100, max(1, math.ceil(watts / self.link.rated_w * 100)))
        now = datetime.now()
        end = now + timedelta(hours=self._hours(soc, watts) * 1.2 + MARGIN_HOURS)
        end = min(end, now.replace(hour=23, minute=59)).replace(second=0, microsecond=0)
        # Written down first: after a crash halfway the app still knows it has to go back to General
        self.running = {
            "started": int(time.time()),
            "end": int(end.timestamp()),
            "percent": percent,
            "watts": watts,
            "by": by,
            "soc": soc,
        }
        self._full_since = self._over_since = 0.0
        self.controller.held = None
        self.controller.decision = {"text": "Full charge running: the battery is charged from the grid"}
        self._save()
        try:
            async with self.controller.writing:
                await self.link.charge_from_grid(percent, end)
                if int(await self.link.read_setting("work_mode")) != 3:
                    raise InverterError("the inverter did not go to Eco mode")
        except ERRORS as e:
            await self._end(f"could not start: {e}", failed=True)
            raise
        self.waiting = ""
        self.events.emit(
            "full_charge_started",
            f"Full charge started at {soc:.0f}%: about {watts} W, until {end:%H:%M} at the latest",
            soc=soc,
            watts=watts,
            by=by,
        )

    async def stop(self) -> None:
        async with self._busy:
            if not self.running:
                raise ValueError("No full charge is running")
            self.retry_at = int(time.time()) + 86400
            await self._end("stopped by hand")

    # ------------------------------------------------------------------
    async def _watch(self) -> None:
        now = time.time()
        run = self.running
        if now >= run["end"]:
            return await self._end("the time was up", failed=self.last_full != date.today().isoformat())
        if not self.link.fresh:
            return  # nothing to go by; the schedule has its own end
        data = self.link.data
        soc = float(data.get("battery_soc") or 0)
        power = float(data.get("pbattery1") or 0)
        if self.link.settings_at > run["started"] and self.link.settings.get("work_mode") == 0:
            self.retry_at = int(now) + 86400
            return await self._end("the inverter was put in General mode by something else")
        if str(data.get("error_codes") or "0") not in ("0", "None"):
            return await self._end("the inverter reports a fault", failed=True)
        temperature = data.get("battery_temperature")
        if temperature is not None and not TEMPERATURE[0] - 2 <= float(temperature) <= TEMPERATURE[1]:
            self.retry_at = int(now) + 6 * 3600
            return await self._end(f"the battery is {float(temperature):.0f} °C")
        if float(data.get("pgrid") or 0) > int(self.settings.full_max_import_w):
            self._over_since = self._over_since or now
            if now - self._over_since >= IMPORT_SECONDS:
                self.retry_at = int(now) + 3600
                return await self._end(f"the house takes too much from the grid ({float(data['pgrid']):.0f} W)")
        else:
            self._over_since = 0.0
        if soc >= FULL_SOC:
            self._full_since = self._full_since or now
            if now - self._full_since >= TOP_SECONDS:
                return await self._end("")
        elif now - run["started"] >= START_SECONDS and soc < 97 and power < CHARGING_W:
            run["idle"] = run.get("idle") or int(now)
            if now - run["idle"] >= IMPORT_SECONDS:
                return await self._end("the inverter took the command but isn't charging", failed=True)
        else:
            run.pop("idle", None)

    async def _end(self, reason: str, failed: bool = False) -> None:
        """Back to General mode; tried again every step until the inverter confirms it."""
        full = not reason
        self._ending = reason or "full"
        if failed:
            self.failures += 1
            self.retry_at = int(time.time()) + 86400
        try:
            async with self.controller.writing:
                await self.link.end_grid_charge()
        except ERRORS as e:
            if not self._told:
                self._told = True
                self.events.emit(
                    "inverter_write_failed",
                    f"After the full charge ({self._ending}): {e}; trying again",
                    level="warning",
                    key="work_mode",
                    value=0,
                    source="full charge",
                    error=str(e),
                )
            return
        full = full or self._ending == "full"
        soc = float(self.link.data.get("battery_soc") or 0)
        started = (self.running or {}).get("soc")
        if full:
            self.failures, self.retry_at = 0, 0
            self.result = f"full on {datetime.now():%d-%m %H:%M}"
            self.events.emit("full_charge_done", f"Full charge done: from {started or 0:.0f}% to {soc:.0f}%", soc=soc)
        else:
            self.result = f"ended at {soc:.0f}% on {datetime.now():%d-%m %H:%M}: {self._ending}"
            self.events.emit(
                "full_charge_stopped",
                f"Full charge ended at {soc:.0f}%: {self._ending}",
                level="info" if self._ending == "stopped by hand" else "warning",
                soc=soc,
                reason=self._ending,
            )
        self.running, self._ending, self._told = None, "", False
        self.controller.last_dod = None  # decide again, against what the inverter reports
        self.controller.work_mode = 0
        self.controller.decision = {}
        self._save()
