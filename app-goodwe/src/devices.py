"""The devices in the house: what they draw, learned from the house's power, and what they used.

Off until it is turned on in the Devices view. Then, once a day:

- the lights, switches, fans, humidifiers and media players of Home Assistant are listed, with when
  they were switched since the last time;
- each switch moment gets its step in the house's power (see learning.py) and is kept, for longer than
  Home Assistant keeps its history;
- what stands out is suggested. Only what the user approves counts.

Trackers (home or away) count as on and off, for things on the network without a switch.

Home Assistant doesn't keep the brightness of lights in its history. So the app follows its dimmable
lights and notes how bright they are set. A light is then learned at full brightness, and counts for
as much as it was on.

The user can also give a device the power it is known to draw. That one isn't learned any more, and
helps to learn the others.

A device with a power sensor of its own, found or chosen by the user, isn't learned but read, and taken out of the house's power
first, which makes the steps of the others clearer.

An appliance Home Assistant can't see being switched is recognised in the house's power, after the user
marked a few of its runs in the graph (see appliances.py).

Every five minutes the energy of the approved devices is worked out for today, from the history of just
those entities.
"""

import asyncio
import json
import logging
import re
import secrets
import time
from datetime import date, datetime, timedelta
from itertools import pairwise
from pathlib import Path

from .appliances import PREFIX, Signature, find_runs, learn_marks, run_line, share_runs
from .config import Config
from .database import MAX_GAP, Database, _day_bounds
from .ha_client import HAClient, HAClientError
from .learning import (
    MIN_MOMENTS,
    SKIP_AFTER,
    TRACKER_OFF_LAG,
    WINDOW_SECONDS,
    Learned,
    Moment,
    add_lines,
    dimmed_line,
    find_moments,
    is_tracker,
    learn,
    level_at,
    power_line,
    share_out,
    subtract,
    switched,
)

logger = logging.getLogger(__name__)

DAY = 86400
# Home Assistant keeps ten days of history unless told otherwise
HISTORY_DAYS = 10
KEEP_MOMENTS_DAYS = 90
LEARN_SECONDS = DAY
RETRY_SECONDS = 3600
ACCOUNT_SECONDS = 300
# How many entities to ask the history of in one request
CHUNK = 40
NOW_SECONDS = 10
RUNS_NOW_SECONDS = 30
MAX_NAME = 60
LOOKING = "Looking at what was switched"
MAX_WATTS = 20000
# A change in brightness smaller than this isn't noted
LEVEL_STEP = 0.04
LISTEN_RETRY_SECONDS = 60
NO_ROOM = "No room"
SENSOR_ID = re.compile(r"sensor\.[a-z0-9_]+")

UNKNOWN = {"unavailable", "unknown", "none", ""}
OFF = {"off", "standby"}
NOT_DIMMABLE = {"onoff", "unknown"}

# What can be switched and draws power, with its name, room, and the power sensor of its device. Left
# out: groups (their members are in the list), hidden entities, and this app's own switches.
LIST_TEMPLATE = """
{%- set ns = namespace(out=[]) -%}
{%- for domain in ['light', 'switch', 'fan', 'humidifier', 'media_player', 'device_tracker'] -%}
{%- for s in states[domain] if s.attributes.entity_id is not defined and not is_hidden_entity(s.entity_id) -%}
{%- set dev = device_id(s.entity_id) -%}
{%- if not dev or device_attr(dev, 'manufacturer') != 'GoodWe' -%}
{%- set ns.sensors = [] -%}
{%- if dev -%}{%- for x in device_entities(dev) if x.startswith('sensor.') and state_attr(x, 'device_class') == 'power' and state_attr(x, 'unit_of_measurement') in ['W', 'kW'] -%}
{%- set ns.sensors = ns.sensors + [[x, state_attr(x, 'unit_of_measurement')]] -%}
{%- endfor -%}{%- endif -%}
{%- set ns.out = ns.out + [{'id': s.entity_id, 'name': s.name, 'area': area_name(s.entity_id) or '', 'device': dev or '', 'sensors': ns.sensors, 'modes': (s.attributes.supported_color_modes | default([], true) | list) if domain == 'light' else []}] -%}
{%- endif -%}
{%- endfor -%}
{%- endfor -%}
{{ ns.out | to_json }}
"""

# The sensors a user can choose from as the power of a device. Not the ones of the inverter.
SENSORS_TEMPLATE = """
{%- set ns = namespace(out=[]) -%}
{%- for s in states.sensor if s.attributes.device_class is defined and s.attributes.device_class == 'power' and s.attributes.unit_of_measurement in ['W', 'kW'] -%}
{%- set dev = device_id(s.entity_id) -%}
{%- if not dev or device_attr(dev, 'manufacturer') != 'GoodWe' -%}
{%- set ns.out = ns.out + [{'id': s.entity_id, 'name': s.name, 'area': area_name(s.entity_id) or '', 'unit': s.attributes.unit_of_measurement}] -%}
{%- endif -%}
{%- endfor -%}
{{ ns.out | to_json }}
"""


def is_on(state: str, entity: str = "") -> bool | None:
    """On, off, or not known. A tracker is on while it is home, and off away or in another zone."""
    state = state.lower()
    if state in UNKNOWN:
        return None
    return state == "home" if is_tracker(entity) else state not in OFF


def entities_of(device: dict) -> list[str]:
    """What to ask Home Assistant for to know what this device draws. Nothing for a marked appliance."""
    if device["key"].startswith(PREFIX):
        return []
    return [device["sensor"]] if device["sensor"] else device["key"].split(",")


def brightness(attributes: dict) -> float:
    """How bright a light that is on is set, 0 to 1. One that doesn't say is taken as fully on."""
    try:
        return min(max(float(attributes["brightness"]) / 255, 0.01), 1.0)
    except (KeyError, TypeError, ValueError):
        return 1.0


def _watts(state: str, factor: float) -> float:
    try:
        value = float(state) * factor
    except ValueError:
        return 0.0
    return max(value, 0.0) if value == value else 0.0


def _group_name(names: list[str]) -> str:
    if len(names) <= 3:
        return " + ".join(names)
    return f"{names[0]}, {names[1]} and {len(names) - 2} more"


class Devices:
    def __init__(self, config: Config, ha_client: HAClient, database: Database, data_dir: Path):
        self.ha_client = ha_client
        self.database = database
        self.file = data_dir / "devices.json"
        self.skip = {m.switch for m in config.miners if m.switch} | {m.sensor for m in config.miners if m.sensor}
        self.learning = False
        self.learned_until = 0  # up to when the switch moments were looked at
        self.looked_at = 0
        self.trackers_until = 0  # the same for the trackers
        self.factors: dict[str, float] = {}  # power sensors: to W
        self.dimmable: set[str] = set()  # the lights that can be dimmed
        self.full: set[str] = set()  # the devices whose learned power is at full brightness
        self.unsure: list[dict] = []  # what was looked at but isn't suggested, and why
        self.busy = ""
        self.error = ""
        self._retry_at = 0.0
        self._days: set[str] = set()  # earlier days to work out again
        self._wake = asyncio.Event()
        self._now: dict[str, float | None] = {}
        self._now_at = -1e9
        self._running: dict[str, bool] = {}  # the marked appliances: whether they are on now
        self._running_at = -1e9
        self._levels: dict[str, float] = {}  # the brightness noted last
        self._listener: asyncio.Task | None = None
        self._listening: list[str] = []
        self._load()

    # ------------------------------------------------------------------ persistence
    def _load(self) -> None:
        try:
            data = json.loads(self.file.read_text())
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            self.learning = bool(data.get("learning"))
            self.learned_until = int(data.get("learned_until") or 0)
            self.looked_at = int(data.get("looked_at") or 0)
            self.factors = dict(data.get("factors") or {})
            self.unsure = list(data.get("unsure") or [])
            self.trackers_until = int(data.get("trackers_until") or 0)
            self.dimmable = set(data.get("dimmable") or [])
            self.full = set(data.get("full") or [])
            if "dimmable" not in data:
                # Which lights can be dimmed isn't known yet: look now, not tomorrow
                self.looked_at = 0

    def _save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        keys = ("learning", "learned_until", "trackers_until", "looked_at", "factors", "unsure")
        data = {k: getattr(self, k) for k in keys} | {"dimmable": sorted(self.dimmable), "full": sorted(self.full)}
        self.file.write_text(json.dumps(data))

    def forget(self) -> None:
        """All recorded data was deleted: start over."""
        self.learned_until, self.trackers_until, self.looked_at, self.unsure, self._days = 0, 0, 0, [], set()
        self.full, self._levels = set(), {}
        self._save()
        self._wake.set()

    # ------------------------------------------------------------------ what the user does
    def set_learning(self, on: bool) -> None:
        self.learning = on
        self.error = ""
        self.looked_at = 0
        self.busy = LOOKING if on else ""
        self._retry_at = 0.0
        self._save()
        self._wake.set()

    def look_now(self) -> None:
        if not self.learning:
            raise ValueError("Learning is off")
        self.looked_at, self._retry_at, self.busy = 0, 0.0, LOOKING
        self._wake.set()

    async def power_sensors(self) -> list[dict]:
        """The power sensors to choose from, without the ones that are counted already."""
        used = {d["sensor"] for d in self.database.devices() if d["sensor"] and d["status"] == "approved"} | self.skip
        listed = await self.ha_client.render_template(SENSORS_TEMPLATE)
        return sorted((s for s in listed if s["id"] not in used), key=lambda s: s["name"].lower())

    async def check_sensor(self, key: str, sensor: str) -> dict:
        """Whether this sensor can be the power of this device; raises ValueError when not."""
        if not SENSOR_ID.fullmatch(sensor):
            raise ValueError("Choose a sensor, such as sensor.bitaxe_power")
        if sensor in self.skip:
            raise ValueError("This sensor belongs to a miner in the app's options, which is counted already")
        other = next((d for d in self.database.devices() if d["sensor"] == sensor and d["key"] != key), None)
        if other and other["status"] == "approved":
            raise ValueError(f"{other['name']} already uses this sensor")
        try:
            listed = await self.ha_client.render_template(SENSORS_TEMPLATE)
        except HAClientError as e:
            raise ValueError(f"Home Assistant could not be asked: {e}") from e
        found = next((s for s in listed if s["id"] == sensor), None)
        if found is None:
            raise ValueError("Home Assistant has no power sensor (in W or kW) with this name")
        self.factors[sensor] = 1000.0 if found["unit"] == "kW" else 1.0
        self._save()
        return found

    async def add_measured(self, sensor: str, name: str) -> None:
        """Add something the app can't find by itself: it has a power sensor, but nothing that switches."""
        found = await self.check_sensor(sensor, sensor)
        device = {"key": sensor, "name": found["name"], "area": found["area"], "sensor": sensor, "moments": 0}
        self.database.save_device({**device, "status": "approved"})
        self.decide(sensor, {"status": "approved", "name": name.strip() or found["name"]})

    def decide(self, key: str, body: dict) -> None:
        """Approve or ignore a device, or change its name, power or power sensor (see check_sensor). A
        device that couldn't be learned is added by giving it its power or its sensor."""
        device = next((d for d in self.database.devices() if d["key"] == key), None)
        if device is None:
            unsure = next((u for u in self.unsure if u["key"] == key), None)
            if unsure is None:
                raise ValueError("This device is no longer in the list")
            if body.get("status") == "ignored":
                # What was seen of it wasn't good enough to use, so that isn't kept as its power
                unsure = {**unsure, "watts": None, "margin": None}
            elif not body.get("watts") and not body.get("sensor"):
                raise ValueError("Give the device its power")
            elif body.get("sensor"):
                unsure = {**unsure, "watts": None, "margin": None}
            device = {**unsure, "sensor": "", "status": "approved", "manual_w": None}
        status = body.get("status", device["status"])
        if status not in ("suggested", "approved", "ignored"):
            raise ValueError("Unknown status")
        name = str(body.get("name", device["name"])).strip()[:MAX_NAME]
        if not name:
            raise ValueError("Give the device a name")
        if "sensor" in body and not key.startswith(("sensor.", PREFIX)):
            device["sensor"] = str(body["sensor"] or "")
            if not device["sensor"] and status == "approved" and not (device["watts"] or body.get("watts")):
                raise ValueError("Give the device its power, or a sensor")
        if "watts" in body and not device["sensor"] and not key.startswith(PREFIX):
            if body["watts"] in (None, ""):
                device["manual_w"] = None
            else:
                try:
                    watts = float(body["watts"])
                except (TypeError, ValueError):
                    raise ValueError("The power must be a number") from None
                if not 0 < watts <= MAX_WATTS:
                    raise ValueError(f"The power must be between 0 and {MAX_WATTS} W")
                device["manual_w"] = watts
        if "area" in body and key.startswith(PREFIX):
            device["area"] = str(body["area"] or "").strip()[:MAX_NAME]
        if status == "suggested" and key.startswith(("sensor.", PREFIX)):
            status = "approved"  # added by the user: there is nothing to suggest
        if status == "suggested" and device["status"] == "ignored":
            # Back from the ignored ones: look again whether it is a suggestion or not known yet
            self.looked_at = 0
            self.busy = LOOKING if self.learning else ""
        device.update(name=name, status=status)
        if status == "suggested" and not device["sensor"] and not device["watts"]:
            self.database.drop_devices([key])
            self.unsure.append(
                {k: device[k] for k in ("key", "name", "area", "watts", "margin", "moments")} | {"reason": "few"}
            )
            self._save()
            self._wake.set()
            return
        self.database.save_device(device)
        if any(u["key"] == key for u in self.unsure):
            self.unsure = [u for u in self.unsure if u["key"] != key]
            self._save()
        self._now_at = -1e9
        if status == "approved":
            # Its energy of the days Home Assistant still knows
            self._days = {(date.today() - timedelta(days=i)).isoformat() for i in range(1, HISTORY_DAYS)}
        self._wake.set()

    # ------------------------------------------------------------------ what the page shows
    async def view(self) -> dict:
        devices = self.database.devices()
        approved = [d for d in devices if d["status"] == "approved"]
        await self._read_now(approved)
        today = self.database.device_day(date.today().isoformat())
        for d in devices:
            d["entities"] = d["key"].split(",")
            d["now"] = self._now.get(d["key"]) if d["status"] == "approved" else None
            d["dimmable"] = bool(self.dimmable.intersection(d["entities"]))
            d["full"] = self._scales(d)
            d["today"] = today.get(d["key"])
        return {
            "available": self.ha_client.available,
            "learning": self.learning,
            "looked_at": self.looked_at or None,
            "busy": self.busy,
            "error": self.error,
            "devices": devices,
            "unsure": [{**u, "dimmable": bool(self.dimmable.intersection(u["key"].split(",")))} for u in self.unsure]
            if self.learning
            else [],
            "min_moments": MIN_MOMENTS,
        }

    async def _read_now(self, approved: list[dict]) -> None:
        """What the approved devices draw at this moment. Only read while someone looks at the page."""
        if not approved or time.monotonic() - self._now_at < NOW_SECONDS:
            return
        self._now_at = time.monotonic()
        wanted = sorted({e for d in approved for e in entities_of(d)})
        bright = {e: f"state_attr('{e}', 'brightness')" if e in self.dimmable else "none" for e in wanted}
        parts = ", ".join(f"'{e}': [states('{e}'), {bright[e]}]" for e in wanted)
        await self._read_running(approved)
        try:
            states = await self.ha_client.render_template(f"{{{{ {{{parts}}} | to_json }}}}") if wanted else {}
        except HAClientError as e:
            logger.debug(f"Devices: current states not read ({e})")
            self._now = {}
            return
        levels = {e: brightness({"brightness": value[1]}) for e, value in states.items()}
        states = {e: str(value[0]) for e, value in states.items()}
        now: dict[str, float | None] = {}
        for d in approved:
            if d["key"].startswith(PREFIX):
                running = self._running.get(d["key"])
                now[d["key"]] = None if running is None else self._power(d) * running
            elif d["sensor"]:
                state = states.get(d["sensor"], "")
                now[d["key"]] = None if state in UNKNOWN else _watts(state, self.factors.get(d["sensor"], 1.0))
            else:
                members = d["key"].split(",")
                on = {e: is_on(states.get(e, ""), e) for e in members}
                known = [e for e, v in on.items() if v is not None]
                part = sum(levels[e] if e in self.dimmable and self._scales(d) else 1 for e in known if on[e])
                now[d["key"]] = self._power(d) * part / len(members) if known else None
        self._now = now

    async def _read_running(self, approved: list[dict]) -> None:
        """Which marked appliances are on at this moment."""
        signs = self._signatures(approved)
        if not signs:
            self._running = {}
            return
        if time.monotonic() - self._running_at < RUNS_NOW_SECONDS:
            return
        self._running_at = time.monotonic()
        now = int(time.time())
        try:
            times, rest = await self._signal(now - max(s.reach for s in signs.values()) - 600, now)
        except HAClientError as e:
            logger.debug(f"Devices: what runs now is not known ({e})")
            self._running = {}
            return
        runs = await asyncio.to_thread(self._runs, times, rest, signs)
        fresh = bool(times) and now - times[-1] <= MAX_GAP
        self._running = {key: bool(found) and found[-1][1] is None for key, found in runs.items()} if fresh else {}

    # ------------------------------------------------------------------ marked appliances
    def _signatures(self, approved: list[dict]) -> dict[str, Signature]:
        keys = {d["key"] for d in approved if d["key"].startswith(PREFIX)}
        return {k: Signature(**data) for k, data in self.database.signatures().items() if k in keys} if keys else {}

    @staticmethod
    def _runs(times: list[int], rest: list[float], signs: dict[str, Signature]) -> dict[str, list]:
        return share_runs({key: find_runs(times, rest, sign) for key, sign in signs.items()})

    async def _signal(self, start: int, end: int) -> tuple[list[int], list[float]]:
        """The house's power without the miners and the approved devices Home Assistant knows about:
        what is left to recognise appliances in."""
        known = [d for d in self.database.devices() if d["status"] == "approved" and entities_of(d)]
        house = await asyncio.to_thread(self.database.house_power, start, end)
        states = await self._history(sorted({e for d in known for e in entities_of(d)}), start, end) if known else {}
        return await asyncio.to_thread(self._rest, house, self._lines(known, states))

    @staticmethod
    def _rest(house: list, lines: dict[str, list]) -> tuple[list[int], list[float]]:
        times = [ts for ts, _, _ in house]
        return times, subtract(times, [w - miners for _, w, miners in house], list(lines.values()))

    async def power_of_day(self, day: str) -> dict:
        """The graph to mark runs in, with the runs that are recognised already."""
        _, start, end = _day_bounds(day)
        approved = [d for d in self.database.devices() if d["status"] == "approved"]
        signs = self._signatures(approved)
        before = max((s.reach for s in signs.values()), default=0)
        now = int(time.time())
        times, rest = await self._signal(start - before, min(end, now))
        runs = await asyncio.to_thread(self._runs, times, rest, signs)
        names = {d["key"]: d["name"] for d in approved}
        return {
            "start": start,
            "end": end,
            "points": [[ts, round(w)] for ts, w in zip(times, rest, strict=True) if ts >= start],
            "runs": [
                {"name": names[key], "on": max(on, start), "off": off or min(end, now)}
                for key, found in runs.items()
                for on, off in found
                if (off or now) > start
            ],
        }

    async def mark(self, marks: list, name: str = "", area: str = "", save: bool = False) -> dict:
        """What the app makes of the marked runs, and which others it finds with that. `save` adds the
        appliance. Raises ValueError when they can't be recognised."""
        try:
            pairs = [(int(a), int(b)) for a, b in marks]
        except (TypeError, ValueError):
            raise ValueError("Mark the runs in the graph first") from None
        now = int(time.time())
        first = now - HISTORY_DAYS * DAY
        if any(a < first or b > now + 60 for a, b in pairs):
            raise ValueError(f"Mark runs of the last {HISTORY_DAYS} days")
        name = name.strip()[:MAX_NAME]
        if save and not name:
            raise ValueError("Give the appliance a name")
        try:
            times, rest = await self._signal(first, now)
        except HAClientError as e:
            raise ValueError(f"Home Assistant could not be asked: {e}") from e
        sign = await asyncio.to_thread(learn_marks, times, rest, pairs)
        runs = [(on, off or now) for on, off, _ in await asyncio.to_thread(find_runs, times, rest, sign)]
        seen = sum(any(on < b and off > a for on, off in runs) for a, b in pairs)
        if save:
            key = f"{PREFIX}{secrets.token_hex(4)}"
            self.database.save_signature(key, sign.as_dict())
            self.database.save_device(
                {"key": key, "name": name, "area": area.strip()[:MAX_NAME], "sensor": "", "status": "approved"}
                | {"watts": sign.watts, "margin": sign.margin, "moments": len(pairs)}
            )
            self._running_at = -1e9
            self.decide(key, {"status": "approved"})
        return {
            "watts": sign.watts,
            "margin": sign.margin,
            "shortest": sign.shortest,
            "longest": sign.longest,
            "marks": len(pairs),
            "marks_found": seen,
            "days": round((now - times[0]) / DAY, 1) if times else 0,
            "runs": runs,
        }

    def day_flow(self, day: str) -> dict:
        """The day's energy flow, with the home split into its devices, the miners, and the rest."""
        flow = self.database.energy_flow(day)
        used = self.database.device_day(day)
        parts = [
            {
                "kind": "measured" if d["sensor"] else "marked" if d["key"].startswith(PREFIX) else "learned",
                "name": d["name"],
                "area": d["area"] or NO_ROOM,
                **used[d["key"]],
            }
            for d in self.database.devices()
            if d["status"] == "approved" and used.get(d["key"], {}).get("kwh")
        ]
        after = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
        parts += [
            {"kind": "miner", "name": m["name"], "hours": m["hours"], "kwh": m["kwh"]}
            for m in self.database.miner_totals(day, after)
            if m["kwh"]
        ]
        home = flow["destinations"]["load"]
        total = sum(p["kwh"] for p in parts)
        if total > home > 0:
            for p in parts:
                p["kwh"] = round(p["kwh"] * home / total, 4)
            total = home
        rooms: dict[str, dict] = {}
        for p in parts:
            if "area" in p:
                room = rooms.setdefault(p["area"], {"name": p["area"], "kwh": 0.0, "devices": 0})
                room["kwh"] = round(room["kwh"] + p["kwh"], 4)
                room["devices"] += 1
        flow["rooms"] = sorted(rooms.values(), key=lambda r: -r["kwh"])
        parts.sort(key=lambda p: -p["kwh"])
        always = min(used.get("", {}).get("kwh", 0), max(home - total, 0)) if parts else 0
        if always:
            parts.append({"kind": "always", "name": "Always on", "hours": None, "kwh": round(always, 4)})
        rest = home - total - always
        if rest > 0.0005:
            parts.append({"kind": "other", "name": "Not known", "hours": None, "kwh": round(rest, 4)})
        flow["devices"] = parts
        return flow

    # ------------------------------------------------------------------ the work
    async def run(self) -> None:
        if not self.ha_client.available:
            return
        try:
            await self._run()
        finally:
            if self._listener:
                self._listener.cancel()

    async def _run(self) -> None:
        while True:
            try:
                due = time.time() - self.looked_at >= LEARN_SECONDS and time.monotonic() >= self._retry_at
                if self.learning and due:
                    self.busy = LOOKING
                    await self._learn()
                    self.error = ""
                await self._account()
            except HAClientError as e:
                self.error = f"Home Assistant: {e}"
                self._retry_at = time.monotonic() + RETRY_SECONDS
                logger.warning(f"Devices: {e}")
            except Exception as e:
                self.error = str(e)
                self._retry_at = time.monotonic() + RETRY_SECONDS
                logger.exception("Devices")
            self.busy = ""
            self._follow_lights()
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), ACCOUNT_SECONDS)
            except TimeoutError:
                continue

    def _follow_lights(self) -> None:
        """Follow the dimmable lights that count or are being learned, and only those."""
        devices = self.database.devices()
        left_out = {e for d in devices if d["status"] == "ignored" or d["sensor"] for e in d["key"].split(",")}
        wanted = self.dimmable - left_out
        if not self.learning:
            wanted &= {e for d in devices if d["status"] == "approved" for e in d["key"].split(",")}
        if sorted(wanted) == self._listening and (not wanted or (self._listener and not self._listener.done())):
            return
        if self._listener:
            self._listener.cancel()
        self._listening = sorted(wanted)
        self._listener = asyncio.create_task(self._listen(self._listening)) if wanted else None

    async def _listen(self, lights: list[str]) -> None:
        told = False
        while True:
            try:
                await self.ha_client.watch(lights, self._light_changed)
                told = False
            except HAClientError as e:
                if not told:
                    logger.warning(f"Devices: the brightness of the lights is not followed now: {e}")
                told = True
            await asyncio.sleep(LISTEN_RETRY_SECONDS)

    def _light_changed(self, entity: str, state: str, attributes: dict, ts: int) -> None:
        """Note how bright a light is set. While it is off there is nothing to note."""
        if state != "on":
            return
        level = round(brightness(attributes), 3)
        if abs(level - self._levels.get(entity, -1)) >= LEVEL_STEP:
            self._levels[entity] = level
            self.database.add_level(entity, ts, level)

    async def _history(self, entities: list[str], start: int, end: int) -> dict[str, list[tuple[int, str]]]:
        """The states of these entities, a day and a few entities at a time."""
        out: dict[str, list[tuple[int, str]]] = {}
        for first in range(start, end, DAY):
            for i in range(0, len(entities), CHUNK):
                part = await self.ha_client.get_history(entities[i : i + CHUNK], first, min(first + DAY, end))
                for entity, states in part.items():
                    line = out.setdefault(entity, [])
                    # Every request starts with the state at that time, which is no change
                    line.extend(s for s in states if not line or s[1] != line[-1][1])
        return out

    async def _learn(self) -> None:
        listed = await self.ha_client.render_template(LIST_TEMPLATE)
        found = {e["id"]: e for e in listed if e["id"] not in self.skip}
        # A power sensor says something about a switch only when its device has one of each
        per_device: dict[str, int] = {}
        for i, e in found.items():
            if not is_tracker(i):
                per_device[e["device"]] = per_device.get(e["device"], 0) + 1
        measured = {
            i: e["sensors"][0]
            for i, e in found.items()
            if e["device"] and not is_tracker(i) and per_device[e["device"]] == 1 and len(e["sensors"]) == 1
        }
        measured = {i: s for i, s in measured.items() if s[0] not in self.skip}
        factors = {s: 1000.0 if unit == "kW" else 1.0 for s, unit in measured.values()}
        # A tracker of a device that is in the list already, such as a television, would count it twice
        double = {
            found[i]["device"] for i in found if i in measured or not i.startswith(("device_tracker.", "switch."))
        }
        found = {i: e for i, e in found.items() if not is_tracker(i) or not e["device"] or e["device"] not in double}
        # What the user chose goes before what was found
        ignored = set()
        for d in self.database.devices():
            if d["status"] == "suggested" or d["key"].startswith(PREFIX):
                continue
            if d["status"] == "ignored":
                ignored |= set(d["key"].split(","))
            for entity in d["key"].split(","):
                measured.pop(entity, None)
                if d["sensor"]:
                    measured[entity] = [d["sensor"], ""]
                    factors[d["sensor"]] = factors.get(d["sensor"], self.factors.get(d["sensor"], 1.0))
        self.factors = factors
        self.dimmable = {i for i, e in found.items() if set(e.get("modes") or []) - NOT_DIMMABLE}

        now = int(time.time())
        # Up to where the windows after the last switch are complete
        end = now - SKIP_AFTER - WINDOW_SECONDS
        start = max(self.learned_until, now - HISTORY_DAYS * DAY)
        sensors = sorted({s for s, _ in measured.values()})
        # The trackers on their own: they are new to the app later than the switches, and seen late
        trackers = {i for i in found if is_tracker(i)} - ignored
        since = max(self.trackers_until, now - HISTORY_DAYS * DAY) if trackers else start
        first = min(start, since)
        if end > first:
            self.busy = f"Reading when {len(found)} devices were switched"
            margin = WINDOW_SECONDS + (TRACKER_OFF_LAG if trackers else 0) + 60
            states = await self._history(
                sorted(i for i in found if not is_tracker(i) or i in trackers), first - margin, end
            )
            power = await self._history(sensors, first - margin, end) if sensors else {}
            house = await asyncio.to_thread(self.database.house_power, first - margin, now)
            self.busy = "Comparing with the power of the house"
            moments = await asyncio.to_thread(self._moments, states, power, house, measured)
            new = [
                (m.ts, m.changes, m.delta)
                for m in moments
                if (since if any(is_tracker(e) for e in m.changes) else start) <= m.ts < end
            ]
            self.database.add_moments(new, KEEP_MOMENTS_DAYS)
            self.learned_until = end
            if trackers:
                self.trackers_until = end
        self.database.drop_levels(KEEP_MOMENTS_DAYS)
        await self._suggest(found, measured)
        self.looked_at = now
        self._save()
        logger.info(f"Devices: looked at {len(found)} devices, {len(measured)} with a power sensor")

    def _moments(self, states: dict, power: dict, house: list, measured: dict) -> list[Moment]:
        changes = [
            (ts, entity, way)
            for entity, line in states.items()
            if entity not in measured
            for ts, way in switched([(ts, is_on(s, entity)) for ts, s in line])
        ]
        times = [ts for ts, _, _ in house]
        lines = [[(ts, _watts(s, self.factors.get(sensor, 1.0))) for ts, s in line] for sensor, line in power.items()]
        rest = subtract(times, [w - miners for _, w, miners in house], lines)
        # A tracker doesn't spoil the moments of the switches; the other way round it does
        switches = find_moments([c for c in changes if not is_tracker(c[1])], times, rest)
        return switches + find_moments(changes, times, rest, trackers=True)

    async def _suggest(self, found: dict[str, dict], measured: dict[str, list]) -> None:
        stored = self.database.devices()
        # What the user decided about stays one device, whatever is learned later
        decided = {d["key"]: d for d in stored if d["status"] != "suggested"}
        fixed = [tuple(key.split(",")) for key, d in decided.items() if not d["sensor"] and not key.startswith(PREFIX)]
        moments = [
            Moment(ts, {e: w for e, w in changes.items() if e in found or any(e in f for f in fixed)}, delta)
            for ts, changes, delta in self.database.moments()
        ]
        levels = self.database.levels()
        for m in moments:
            for e, way in m.changes.items():
                # Just after it went on, or just before it went off
                level = level_at(levels[e], m.ts + (SKIP_AFTER if way > 0 else 0)) if e in levels else None
                if level is not None:
                    m.levels[e] = level
        given = {tuple(key.split(",")): float(d["manual_w"]) for key, d in decided.items() if d["manual_w"]}
        given = {key: watts for key, watts in given.items() if key in fixed}
        results: list[Learned] = await asyncio.to_thread(
            learn, [m for m in moments if m.changes], fixed, given, self.dimmable
        )
        for key, d in decided.items():
            # Moved to another room in Home Assistant
            rooms = {found[e]["area"] for e in key.split(",") if e in found}
            if len(rooms) == 1 and (room := rooms.pop()) != d["area"]:
                d["area"] = room
                self.database.save_device(d)

        suggested, unsure = set(), []
        for r in results:
            known = [found[e] for e in r.entities if e in found]
            names = [e["name"] for e in known] or list(r.entities)
            areas = {e["area"] for e in known}
            area = areas.pop() if len(areas) == 1 else ""
            learned = {"watts": r.watts, "margin": r.margin, "moments": r.moments}
            if r.key in decided:
                if r.watts is not None and not r.reason:
                    self.database.save_device({**decided[r.key], **learned})
                    self._learned_full(r)
            elif r.reason:
                unsure.append({"key": r.key, "name": _group_name(names), "area": area, "reason": r.reason, **learned})
            else:
                self._learned_full(r)
                suggested.add(r.key)
                self.database.save_device(
                    {"key": r.key, "name": _group_name(names), "area": area, "sensor": "", "status": "suggested"}
                    | learned
                )
        taken = {e for f in fixed for e in f}
        for entity, (sensor, _) in measured.items():
            if entity not in decided and entity not in taken:
                e = found[entity]
                suggested.add(entity)
                self.database.save_device(
                    {"key": entity, "name": e["name"], "area": e["area"], "sensor": sensor, "status": "suggested"}
                    | {"moments": 0}
                )
        # Not switched so far: nothing to learn from, but the user may know what it draws
        seen = {e for r in results for e in r.entities} | taken | suggested | decided.keys()
        unsure += [
            {
                "key": i,
                "name": e["name"],
                "area": e["area"],
                "reason": "few",
                "watts": None,
                "margin": None,
                "moments": 0,
            }
            for i, e in found.items()
            if i not in seen
        ]
        self.database.drop_devices(
            [d["key"] for d in stored if d["status"] == "suggested" and d["key"] not in suggested]
        )
        self.unsure = sorted(unsure, key=lambda u: (-u["moments"], u["name"].lower()))

    def _learned_full(self, result: Learned) -> None:
        (self.full.add if result.full else self.full.discard)(result.key)

    def _scales(self, device: dict) -> bool:
        """Whether the power of this device is at full brightness, so that it counts for how bright it is."""
        if device["sensor"] or not self.dimmable.intersection(device["key"].split(",")):
            return False
        return bool(device["manual_w"]) or device["key"] in self.full

    @staticmethod
    def _power(device: dict) -> float:
        return float(device["manual_w"] or device["watts"] or 0)

    async def _account(self) -> None:
        """The energy of the approved devices, for today and the days that are asked for."""
        approved = [d for d in self.database.devices() if d["status"] == "approved"]
        if not approved:
            self._days.clear()
            return
        now = datetime.now()
        days = {now.date().isoformat()} | self._days
        if now.hour == 0:
            days.add((now.date() - timedelta(days=1)).isoformat())
        entities = sorted({e for d in approved for e in entities_of(d)})
        signs = self._signatures(approved)
        # A run may have started the evening before
        before = max((s.reach for s in signs.values()), default=0)
        for day in sorted(days, reverse=True):
            _, start, end = _day_bounds(day)
            house = await asyncio.to_thread(self.database.house_power, start - before, end)
            if sum(ts >= start for ts, _, _ in house) > 1:
                states = await self._history(entities, start - before, min(end, int(time.time())))
                # A day Home Assistant no longer knows keeps what was worked out before
                if states or not entities:
                    totals = await asyncio.to_thread(self._share_out, approved, states, house, start, signs)
                    self.database.save_device_day(day, totals)
            self._days.discard(day)

    def _share_out(
        self, approved: list[dict], states: dict, house: list, start: int, signs: dict[str, Signature]
    ) -> dict[str, tuple[float, float]]:
        lines = self._lines([d for d in approved if entities_of(d)], states)
        if signs:
            runs = self._runs(*self._rest(house, lines), signs)
            power = {d["key"]: self._power(d) for d in approved}
            lines |= {key: run_line(found, power[key]) for key, found in runs.items()}
        readings = [
            (a[0], b[0], b[1], b[2]) for a, b in pairwise(house) if a[0] >= start and 0 < b[0] - a[0] <= MAX_GAP
        ]
        return share_out(readings, lines, {d["key"] for d in approved if d["sensor"]})

    def _lines(self, approved: list[dict], states: dict) -> dict[str, list[tuple[int, float]]]:
        """The power of these devices over time, from what Home Assistant knows of them."""
        lines = {}
        levels = self.database.levels()
        for d in approved:
            if d["sensor"]:
                line = states.get(d["sensor"], [])
                lines[d["key"]] = [(ts, _watts(s, self.factors.get(d["sensor"], 1.0))) for ts, s in line]
            else:
                members = d["key"].split(",")
                each = self._power(d) / len(members)
                parts = []
                for e in members:
                    on = [(ts, bool(is_on(s, e))) for ts, s in states.get(e, [])]
                    if e in self.dimmable and self._scales(d):
                        parts.append(dimmed_line(on, levels.get(e, []), each))
                    else:
                        parts.append(power_line(on, each))
                lines[d["key"]] = add_lines(parts)
        return lines
