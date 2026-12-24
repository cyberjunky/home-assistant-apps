"""The devices in the house: what they draw, learned from the house's power, and what they used.

Off until it is turned on in the Devices view. Then, once a day:

- the lights, switches, fans, humidifiers and media players of Home Assistant are listed, with when
  they were switched since the last time;
- each switch moment gets its step in the house's power (see learning.py) and is kept, for longer than
  Home Assistant keeps its history;
- what stands out is suggested. Only what the user approves counts.

The user can also give a device the power it is known to draw. That one isn't learned any more, and
helps to learn the others.

A device with a power sensor of its own isn't learned but read, and taken out of the house's power
first, which makes the steps of the others clearer.

Every five minutes the energy of the approved devices is worked out for today, from the history of just
those entities.
"""

import asyncio
import json
import logging
import time
from datetime import date, datetime, timedelta
from itertools import pairwise
from pathlib import Path

from .config import Config
from .database import MAX_GAP, Database, _day_bounds
from .ha_client import HAClient, HAClientError
from .learning import (
    MIN_MOMENTS,
    SKIP_AFTER,
    WINDOW_SECONDS,
    Learned,
    Moment,
    add_lines,
    find_moments,
    learn,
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
MAX_NAME = 60
LOOKING = "Looking at what was switched"
MAX_WATTS = 20000

UNKNOWN = {"unavailable", "unknown", "none", ""}
OFF = {"off", "standby"}

# What can be switched and draws power, with its name, room, and the power sensor of its device. Left
# out: groups (their members are in the list), hidden entities, and this app's own switches.
LIST_TEMPLATE = """
{%- set ns = namespace(out=[]) -%}
{%- for domain in ['light', 'switch', 'fan', 'humidifier', 'media_player'] -%}
{%- for s in states[domain] if s.attributes.entity_id is not defined and not is_hidden_entity(s.entity_id) -%}
{%- set dev = device_id(s.entity_id) -%}
{%- if not dev or device_attr(dev, 'manufacturer') != 'GoodWe' -%}
{%- set ns.sensors = [] -%}
{%- if dev -%}{%- for x in device_entities(dev) if x.startswith('sensor.') and state_attr(x, 'device_class') == 'power' and state_attr(x, 'unit_of_measurement') in ['W', 'kW'] -%}
{%- set ns.sensors = ns.sensors + [[x, state_attr(x, 'unit_of_measurement')]] -%}
{%- endfor -%}{%- endif -%}
{%- set ns.out = ns.out + [{'id': s.entity_id, 'name': s.name, 'area': area_name(s.entity_id) or '', 'device': dev or '', 'sensors': ns.sensors}] -%}
{%- endif -%}
{%- endfor -%}
{%- endfor -%}
{{ ns.out | to_json }}
"""


def is_on(state: str) -> bool | None:
    """On, off, or not known."""
    state = state.lower()
    return None if state in UNKNOWN else state not in OFF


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
        self.factors: dict[str, float] = {}  # power sensors: to W
        self.unsure: list[dict] = []  # what was looked at but isn't suggested, and why
        self.busy = ""
        self.error = ""
        self._retry_at = 0.0
        self._days: set[str] = set()  # earlier days to work out again
        self._wake = asyncio.Event()
        self._now: dict[str, float | None] = {}
        self._now_at = -1e9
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

    def _save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        keys = ("learning", "learned_until", "looked_at", "factors", "unsure")
        self.file.write_text(json.dumps({k: getattr(self, k) for k in keys}))

    def forget(self) -> None:
        """All recorded data was deleted: start over."""
        self.learned_until, self.looked_at, self.unsure, self._days = 0, 0, [], set()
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

    def decide(self, key: str, body: dict) -> None:
        """Approve or ignore a device, or change its name or power. A device that couldn't be learned
        is added by giving it its power."""
        device = next((d for d in self.database.devices() if d["key"] == key), None)
        if device is None:
            unsure = next((u for u in self.unsure if u["key"] == key), None)
            if unsure is None:
                raise ValueError("This device is no longer in the list")
            if body.get("status") == "ignored":
                # What was seen of it wasn't good enough to use, so that isn't kept as its power
                unsure = {**unsure, "watts": None, "margin": None}
            elif not body.get("watts"):
                raise ValueError("Give the device its power")
            device = {**unsure, "sensor": "", "status": "approved", "manual_w": None}
        status = body.get("status", device["status"])
        if status not in ("suggested", "approved", "ignored"):
            raise ValueError("Unknown status")
        name = str(body.get("name", device["name"])).strip()[:MAX_NAME]
        if not name:
            raise ValueError("Give the device a name")
        if "watts" in body and not device["sensor"]:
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
            d["today"] = today.get(d["key"])
        return {
            "available": self.ha_client.available,
            "learning": self.learning,
            "looked_at": self.looked_at or None,
            "busy": self.busy,
            "error": self.error,
            "devices": devices,
            "unsure": self.unsure if self.learning else [],
            "min_moments": MIN_MOMENTS,
        }

    async def _read_now(self, approved: list[dict]) -> None:
        """What the approved devices draw at this moment. Only read while someone looks at the page."""
        if not approved or time.monotonic() - self._now_at < NOW_SECONDS:
            return
        self._now_at = time.monotonic()
        wanted = sorted({e for d in approved for e in ([d["sensor"]] if d["sensor"] else d["key"].split(","))})
        parts = ", ".join(f"'{e}': states('{e}')" for e in wanted)
        try:
            states = await self.ha_client.render_template(f"{{{{ {{{parts}}} | to_json }}}}")
        except HAClientError as e:
            logger.debug(f"Devices: current states not read ({e})")
            self._now = {}
            return
        now: dict[str, float | None] = {}
        for d in approved:
            if d["sensor"]:
                state = str(states.get(d["sensor"], ""))
                now[d["key"]] = None if state in UNKNOWN else _watts(state, self.factors.get(d["sensor"], 1.0))
            else:
                on = [is_on(str(states.get(e, ""))) for e in d["key"].split(",")]
                known = [v for v in on if v is not None]
                now[d["key"]] = self._power(d) * sum(known) / len(on) if known else None
        self._now = now

    def day_flow(self, day: str) -> dict:
        """The day's energy flow, with the home split into its devices, the miners, and the rest."""
        flow = self.database.energy_flow(day)
        used = self.database.device_day(day)
        parts = [
            {"kind": "measured" if d["sensor"] else "learned", "name": d["name"], **used[d["key"]]}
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
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), ACCOUNT_SECONDS)
            except TimeoutError:
                continue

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
        for e in found.values():
            per_device[e["device"]] = per_device.get(e["device"], 0) + 1
        measured = {
            i: e["sensors"][0]
            for i, e in found.items()
            if e["device"] and per_device[e["device"]] == 1 and len(e["sensors"]) == 1
        }
        measured = {i: s for i, s in measured.items() if s[0] not in self.skip}
        self.factors = {s: 1000.0 if unit == "kW" else 1.0 for s, unit in measured.values()}

        now = int(time.time())
        # Up to where the windows after the last switch are complete
        end = now - SKIP_AFTER - WINDOW_SECONDS
        start = max(self.learned_until, now - HISTORY_DAYS * DAY)
        sensors = sorted({s for s, _ in measured.values()})
        if end > start:
            self.busy = f"Reading when {len(found)} devices were switched"
            margin = WINDOW_SECONDS + 60
            states = await self._history(sorted(found), start - margin, end)
            power = await self._history(sensors, start - margin, end) if sensors else {}
            house = await asyncio.to_thread(self.database.house_power, start - margin, now)
            self.busy = "Comparing with the power of the house"
            moments = await asyncio.to_thread(self._moments, states, power, house, measured)
            new = [(m.ts, m.changes, m.delta) for m in moments if start <= m.ts < end]
            self.database.add_moments(new, KEEP_MOMENTS_DAYS)
            self.learned_until = end
        await self._suggest(found, measured)
        self.looked_at = now
        self._save()
        logger.info(f"Devices: looked at {len(found)} devices, {len(measured)} with a power sensor")

    def _moments(self, states: dict, power: dict, house: list, measured: dict) -> list[Moment]:
        changes = [
            (ts, entity, way)
            for entity, line in states.items()
            if entity not in measured
            for ts, way in switched([(ts, is_on(s)) for ts, s in line])
        ]
        times = [ts for ts, _, _ in house]
        lines = [[(ts, _watts(s, self.factors[sensor])) for ts, s in line] for sensor, line in power.items()]
        rest = subtract(times, [w - miners for _, w, miners in house], lines)
        return find_moments(changes, times, rest)

    async def _suggest(self, found: dict[str, dict], measured: dict[str, list]) -> None:
        stored = self.database.devices()
        # What the user decided about stays one device, whatever is learned later
        decided = {d["key"]: d for d in stored if d["status"] != "suggested"}
        fixed = [tuple(key.split(",")) for key, d in decided.items() if not d["sensor"]]
        moments = [
            Moment(ts, {e: w for e, w in changes.items() if e in found or any(e in f for f in fixed)}, delta)
            for ts, changes, delta in self.database.moments()
        ]
        given = {tuple(key.split(",")): float(d["manual_w"]) for key, d in decided.items() if d["manual_w"]}
        results: list[Learned] = await asyncio.to_thread(learn, [m for m in moments if m.changes], fixed, given)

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
            elif r.reason:
                unsure.append({"key": r.key, "name": _group_name(names), "area": area, "reason": r.reason, **learned})
            else:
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
        entities = sorted({e for d in approved for e in ([d["sensor"]] if d["sensor"] else d["key"].split(","))})
        for day in sorted(days, reverse=True):
            _, start, end = _day_bounds(day)
            house = await asyncio.to_thread(self.database.house_power, start, end)
            if len(house) > 1:
                states = await self._history(entities, start, min(end, int(time.time())))
                # A day Home Assistant no longer knows keeps what was worked out before
                if states:
                    totals = await asyncio.to_thread(self._share_out, approved, states, house)
                    self.database.save_device_day(day, totals)
            self._days.discard(day)

    def _share_out(self, approved: list[dict], states: dict, house: list) -> dict[str, tuple[float, float]]:
        lines = {}
        for d in approved:
            if d["sensor"]:
                line = states.get(d["sensor"], [])
                lines[d["key"]] = [(ts, _watts(s, self.factors.get(d["sensor"], 1.0))) for ts, s in line]
            else:
                members = d["key"].split(",")
                each = self._power(d) / len(members)
                lines[d["key"]] = add_lines(
                    [power_line([(ts, bool(is_on(s))) for ts, s in states.get(e, [])], each) for e in members]
                )
        readings = [(a[0], b[0], b[1], b[2]) for a, b in pairwise(house) if 0 < b[0] - a[0] <= MAX_GAP]
        return share_out(readings, lines, {d["key"] for d in approved if d["sensor"]})
