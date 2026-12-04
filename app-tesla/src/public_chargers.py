"""Public chargers you keep an eye on: free or taken, live, with a notification when that changes.

The data is NDW's DOT-NL open data: under the EU's AFIR rules every Dutch charge point operator
(Allego, Shell, Vattenfall, TotalEnergies, ...) publishes its charge points' availability there.
No account, no key. One location is one feature: an address, an operator and per connector type
how many of how many are available.

Watched chargers are kept in a small JSON file next to the database, not in the database: they
are settings, and the database layout stays as it is.
"""

import asyncio
import contextlib
import json
import logging
import math
import re
import time
from datetime import datetime
from pathlib import Path

import aiohttp

from .config import ADDON_VERSION, DATA_DIR
from .ha_client import HAClient, HAClientError

logger = logging.getLogger(__name__)

NDW_URL = "https://dotnl.ndw.nu/api/rest/geojson/dynamic-road-status/charge-point-data/v1/features"
STORE_FILE = "public_chargers.json"
POLL_SECONDS = 60
# After failures the next try waits longer: 1, 2, 4 ... minutes, at most 15
BACKOFF_MAX_SECONDS = 900
MAX_WATCHED = 20
# NDW answers at most this many locations for one area; a wider area is cut off
NDW_PAGE_LIMIT = 1000
# The map asks for an area at most this big (degrees), about 5 by 8 km in the Netherlands
NEARBY_MAX_SPAN = 0.08
NEARBY_CACHE_SECONDS = 30
# Around a watched charger: about 100 m each way, enough for one location and its neighbours
LOOKUP_HALF_SPAN = 0.001
TIMEOUT = aiohttp.ClientTimeout(total=20, connect=10)
NOTIFY_SERVICE = re.compile(r"^notify\.[a-z0-9_]+$")
NOTIFY_WHEN = ("free", "taken", "both", "off")
EVENT_TYPE = "tesla_public_charger"
ID_PATTERN = re.compile(r"^[A-Za-z0-9*._:-]{1,64}$")


class NdwError(Exception):
    """NDW's open data could not be read: no answer, an error answer, or something unexpected."""


def _number(value, low: float, high: float) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and low <= number <= high else None


def _count(value) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return max(0, number)


def _text(value, limit: int = 120) -> str:
    return str(value).strip()[:limit] if value is not None else ""


def _timestamp(value) -> float | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def parse_location(feature) -> dict | None:
    """One NDW feature as a location, or None when it lacks what a location needs."""
    if not isinstance(feature, dict):
        return None
    location_id = _text(feature.get("id"), 64)
    geometry = feature.get("geometry") or {}
    coordinates = geometry.get("coordinates") if isinstance(geometry, dict) else None
    properties = feature.get("properties")
    if not ID_PATTERN.match(location_id) or not isinstance(coordinates, list | tuple) or len(coordinates) < 2:
        return None
    if not isinstance(properties, dict):
        return None
    lon, lat = _number(coordinates[0], -180, 180), _number(coordinates[1], -90, 90)
    if lat is None or lon is None:
        return None
    connectors = []
    for entry in properties.get("availabilities") or []:
        if not isinstance(entry, dict):
            continue
        total = _count(entry.get("total"))
        power_w = _number(entry.get("power_max"), 0, 2_000_000)
        connectors.append(
            {
                "type": _text(entry.get("connector_type"), 40),
                "format": _text(entry.get("connector_format"), 20),
                "power_type": _text(entry.get("power_type"), 10),
                "power_kw": round(power_w / 1000, 1) if power_w else None,
                "available": min(_count(entry.get("available")), total),
                "total": total,
            }
        )
    available = sum(c["available"] for c in connectors)
    total = sum(c["total"] for c in connectors)
    powers = [c["power_kw"] for c in connectors if c["power_kw"]]
    return {
        "id": location_id,
        "lat": lat,
        "lon": lon,
        "address": _text(properties.get("address")),
        "operator": _text(properties.get("operator_name") or properties.get("owner_name")),
        "updated_ts": _timestamp(properties.get("last_updated")),
        "connectors": connectors,
        "available": available,
        "total": total,
        "power_kw": max(powers) if powers else None,
        "dc": any(c["power_type"] == "DC" for c in connectors),
        "state": state_of(available, total),
    }


def state_of(available: int, total: int) -> str:
    if total <= 0:
        return "unknown"
    return "free" if available > 0 else "taken"


def check_bbox(west: float, south: float, east: float, north: float, max_span: float) -> tuple:
    """A bounding box in the Netherlands' part of the world, west < east, south < north, not too big."""
    values = (west, south, east, north)
    if not all(isinstance(v, int | float) and math.isfinite(v) for v in values):
        raise ValueError("The area needs four numbers")
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError("That is not an area on the map")
    if east - west > max_span or north - south > max_span:
        raise ValueError("Zoom in further to see the chargers")
    return tuple(round(v, 6) for v in values)


def suggest_service(chosen: str, services: list[str]) -> str | None:
    """The existing notify action meant by a wrong one: notify.mobile_app_phone for notify.phone.

    An action ending in the name wins over one only containing it; among equals the shortest, the
    closest to the name. Names under 3 letters suggest nothing: they'd match about anything.
    """
    name = chosen.split(".", 1)[-1]
    if len(name) < 3:
        return None
    names = [(service.split(".", 1)[-1], service) for service in services]
    for fits in (str.endswith, str.__contains__):
        matches = sorted((len(n), service) for n, service in names if fits(n, name))
        if matches:
            return matches[0][1]
    return None


class NdwClient:
    """NDW's live charge point data, by area."""

    def __init__(self, url: str = NDW_URL):
        self.url = url
        self._session: aiohttp.ClientSession | None = None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=TIMEOUT, headers={"User-Agent": f"home-assistant-app-tesla/{ADDON_VERSION}"}
            )
        return self._session

    async def area(self, west: float, south: float, east: float, north: float) -> list[dict]:
        """The locations in an area. Raises NdwError."""
        params = {"bbox": f"{west},{south},{east},{north}"}
        try:
            session = await self._get_session()
            async with session.get(self.url, params=params) as response:
                if response.status == 429:
                    raise NdwError("NDW asks to slow down (too many requests)")
                if response.status != 200:
                    raise NdwError(f"NDW answered {response.status}")
                body = await response.json(content_type=None)
        except NdwError:
            raise
        except TimeoutError as e:
            raise NdwError("NDW did not answer in time") from e
        except aiohttp.ClientError as e:
            raise NdwError(f"NDW could not be reached ({type(e).__name__})") from e
        except ValueError as e:
            raise NdwError("NDW sent something that isn't JSON") from e
        features = body.get("features") if isinstance(body, dict) else None
        if not isinstance(features, list):
            raise NdwError("NDW's answer has no list of chargers")
        return [location for location in map(parse_location, features) if location]

    async def around(self, lat: float, lon: float, location_id: str) -> dict | None:
        """One location by its id, looked up in a small area around where it is."""
        half = LOOKUP_HALF_SPAN
        locations = await self.area(
            round(lon - half, 6), round(lat - half, 6), round(lon + half, 6), round(lat + half, 6)
        )
        return next((location for location in locations if location["id"] == location_id), None)

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
        self._session = None


class PublicChargers:
    """The watched chargers: their live state, polled every minute, and notifications on a change."""

    def __init__(self, ha_client: HAClient, ndw: NdwClient | None = None, path: Path | None = None):
        self.ha_client = ha_client
        self.ndw = ndw or NdwClient()
        self.path = path or DATA_DIR / STORE_FILE
        self.notify_service = ""
        self.watched: list[dict] = []
        self.live: dict[str, dict] = {}
        self.last_poll: float | None = None
        self.error = ""
        self.notify_error = ""
        self._failures = 0
        self._wake = asyncio.Event()
        self._nearby_cache: dict[tuple, tuple[float, list[dict]]] = {}
        self._load()

    # ------------------------------------------------------------------
    # Settings, kept in a small JSON file
    # ------------------------------------------------------------------
    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text())
        except FileNotFoundError:
            return
        except (OSError, ValueError) as e:
            logger.warning(f"Public chargers: {self.path} could not be read ({e}); starting without watched chargers")
            return
        if not isinstance(data, dict):
            return
        service = str(data.get("notify_service") or "")
        self.notify_service = service if NOTIFY_SERVICE.match(service) else ""
        for entry in data.get("watched") or []:
            try:
                self.watched.append(self._clean_watch(entry))
            except (TypeError, ValueError, KeyError):
                continue
        self.watched = self.watched[:MAX_WATCHED]

    def _save(self) -> None:
        data = {"notify_service": self.notify_service, "watched": self.watched}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, indent=1))
        temporary.replace(self.path)

    @staticmethod
    def _clean_watch(entry: dict) -> dict:
        location_id = str(entry["id"])
        if not ID_PATTERN.match(location_id):
            raise ValueError("bad id")
        lat, lon = _number(entry["lat"], -90, 90), _number(entry["lon"], -180, 180)
        if lat is None or lon is None:
            raise ValueError("bad position")
        notify = entry.get("notify", "both")
        return {
            "id": location_id,
            "lat": lat,
            "lon": lon,
            "name": _text(entry.get("name"), 60),
            "notify": notify if notify in NOTIFY_WHEN else "both",
        }

    def _find(self, location_id: str) -> dict:
        watch = next((w for w in self.watched if w["id"] == location_id), None)
        if watch is None:
            raise LookupError("That charger isn't watched")
        return watch

    # ------------------------------------------------------------------
    # Changes from the page
    # ------------------------------------------------------------------
    async def watch(self, location_id: str, lat: float, lon: float, name: str = "") -> dict:
        """Watch a charger: it must be in NDW's data where the page says it is."""
        if any(w["id"] == location_id for w in self.watched):
            raise ValueError("That charger is watched already")
        if len(self.watched) >= MAX_WATCHED:
            raise ValueError(f"At most {MAX_WATCHED} chargers can be watched")
        watch = self._clean_watch({"id": location_id, "lat": lat, "lon": lon, "name": name})
        location = await self.ndw.around(watch["lat"], watch["lon"], location_id)
        if location is None:
            raise LookupError("NDW doesn't know that charger there")
        watch["lat"], watch["lon"] = location["lat"], location["lon"]
        self.watched.append(watch)
        self._save()
        # The first state is the starting point: no notification for it
        self.live[location_id] = {**location, "checked_ts": time.time(), "error": ""}
        logger.info(f"Public chargers: watching {self.label(watch, location)} ({location_id})")
        return self.view(watch)

    def update(self, location_id: str, name: str | None = None, notify: str | None = None) -> dict:
        watch = self._find(location_id)
        if name is not None:
            watch["name"] = _text(name, 60)
        if notify is not None:
            if notify not in NOTIFY_WHEN:
                raise ValueError(f"notify must be one of {', '.join(NOTIFY_WHEN)}")
            watch["notify"] = notify
        self._save()
        return self.view(watch)

    def unwatch(self, location_id: str) -> None:
        watch = self._find(location_id)
        self.watched.remove(watch)
        live = self.live.pop(location_id, None)
        self._save()
        logger.info(f"Public chargers: no longer watching {self.label(watch, live)} ({location_id})")

    def set_notify_service(self, service: str) -> None:
        service = (service or "").strip()
        if service and not NOTIFY_SERVICE.match(service):
            raise ValueError("Give a notify service like notify.mobile_app_your_phone")
        self.notify_service = service
        self.notify_error = ""
        self._save()

    # ------------------------------------------------------------------
    # What the page shows
    # ------------------------------------------------------------------
    @staticmethod
    def label(watch: dict, live: dict | None = None) -> str:
        return watch.get("name") or (live or {}).get("address") or watch["id"]

    def view(self, watch: dict) -> dict:
        live = self.live.get(watch["id"]) or {}
        return {
            **{k: live.get(k) for k in ("address", "operator", "connectors", "power_kw", "dc", "updated_ts")},
            **watch,
            "label": self.label(watch, live),
            "state": live.get("state", "unknown"),
            "available": live.get("available"),
            "total": live.get("total"),
            "checked_ts": live.get("checked_ts"),
            "error": live.get("error", ""),
        }

    def summary(self) -> dict:
        return {
            "watched": [self.view(w) for w in self.watched],
            "notify_service": self.notify_service,
            "notify_error": self.notify_error,
            "poll_seconds": POLL_SECONDS,
            "last_poll": self.last_poll,
            "error": self.error,
            "max_watched": MAX_WATCHED,
        }

    async def nearby(self, west: float, south: float, east: float, north: float) -> dict:
        """The public chargers in an area of the map, with which of them are watched."""
        box = check_bbox(west, south, east, north, NEARBY_MAX_SPAN)
        key = tuple(round(v, 3) for v in box)
        now = time.monotonic()
        cached = self._nearby_cache.get(key)
        if cached and now - cached[0] < NEARBY_CACHE_SECONDS:
            locations = cached[1]
        else:
            locations = await self.ndw.area(*box)
            self._nearby_cache = {k: v for k, v in self._nearby_cache.items() if now - v[0] < NEARBY_CACHE_SECONDS}
            self._nearby_cache[key] = (now, locations)
        watched = {w["id"] for w in self.watched}
        return {
            "chargers": [{**location, "watched": location["id"] in watched} for location in locations],
            "truncated": len(locations) >= NDW_PAGE_LIMIT,
        }

    # ------------------------------------------------------------------
    # Polling
    # ------------------------------------------------------------------
    async def run(self) -> None:
        """Poll the watched chargers every minute, longer after failures. Never ends on an error."""
        while True:
            if self.watched:
                try:
                    await self.poll()
                except Exception:  # a bug must not stop the watching
                    logger.exception("Public chargers: polling failed")
            if self._failures:
                delay = min(POLL_SECONDS * 2 ** (self._failures - 1), BACKOFF_MAX_SECONDS)
            else:
                delay = POLL_SECONDS
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout=delay)

    def wake(self) -> None:
        self._wake.set()

    async def poll(self) -> None:
        """Ask NDW for every watched charger at once; notify the changes."""
        watched = list(self.watched)
        results = await asyncio.gather(
            *(self.ndw.around(w["lat"], w["lon"], w["id"]) for w in watched), return_exceptions=True
        )
        now = time.time()
        self.last_poll = now
        failed = 0
        for watch, result in zip(watched, results, strict=True):
            if watch not in self.watched:
                continue  # unwatched while asking
            before = self.live.get(watch["id"])
            if isinstance(result, BaseException):
                if not isinstance(result, NdwError):
                    logger.warning(f"Public chargers: {self.label(watch, before)}: {result!r}")
                failed += 1
                self.live[watch["id"]] = {**(before or {}), "error": str(result) or type(result).__name__}
                continue
            if result is None:
                failed += 1
                self.live[watch["id"]] = {**(before or {}), "error": "NDW no longer lists this charger here"}
                continue
            self.live[watch["id"]] = {**result, "checked_ts": now, "error": ""}
            if before and before.get("state") in ("free", "taken") and result["state"] != before["state"]:
                await self._changed(watch, before, result)
        if failed == len(watched):
            self._failures += 1
            first = next((str(r) for r in results if isinstance(r, BaseException)), "")
            self.error = first or "NDW lists none of the watched chargers"
            if self._failures == 1:
                logger.warning(f"Public chargers: {self.error}; trying again with longer pauses")
        else:
            if self._failures:
                logger.info("Public chargers: NDW answers again")
            self._failures = 0
            self.error = ""

    async def _changed(self, watch: dict, before: dict, now: dict) -> None:
        name = self.label(watch, now)
        logger.info(f"Public chargers: {name} is {now['state']} ({now['available']} of {now['total']} free)")
        event = {
            "id": watch["id"],
            "name": name,
            "address": now.get("address", ""),
            "operator": now.get("operator", ""),
            "state": now["state"],
            "previous": before.get("state"),
            "available": now["available"],
            "total": now["total"],
            "latitude": now["lat"],
            "longitude": now["lon"],
        }
        if not self.ha_client.available:
            return
        try:
            await self.ha_client.fire_event(EVENT_TYPE, event)
        except HAClientError as e:
            logger.warning(f"Public chargers: the event could not be sent to Home Assistant: {e}")
        if not self.notify_service or watch["notify"] == "off":
            return
        if watch["notify"] not in ("both", now["state"]):
            return
        with contextlib.suppress(HAClientError):  # logged in notify(); the watching goes on
            await self.notify(
                f"⚡ {name} is {'free' if now['state'] == 'free' else 'taken'}",
                f"{now['available']} of {now['total']} free"
                + (f" · {now['operator']}" if now.get("operator") else "")
                + (f" · {now['address']}" if now.get("address") and now["address"] != name else ""),
                tag=f"tesla-charger-{watch['id']}",
            )

    async def notify(self, title: str, message: str, tag: str = "tesla-charger") -> None:
        """A notification through the chosen notify service. Raises HAClientError for the test button."""
        if not self.notify_service:
            raise HAClientError("No notify service chosen")
        chosen = self.notify_service
        service = chosen.split(".", 1)[1]
        # The tag makes a newer notification of the same charger replace the older one on the phone
        try:
            await self.ha_client.call_service(
                "notify", service, {"title": title, "message": message, "data": {"tag": tag}}
            )
        except HAClientError as e:
            explained = await self._explain(chosen, e)
            # Another action may have been chosen meanwhile: its note starts clean
            if self.notify_service == chosen:
                self.notify_error = explained
            logger.warning(f"Public chargers: notification through {chosen} failed: {explained}")
            raise HAClientError(explained) from e
        if self.notify_service == chosen:
            self.notify_error = ""

    async def notify_services(self) -> list[str]:
        """The notify actions Home Assistant has, for the page's list. Raises HAClientError."""
        return await self.ha_client.get_notify_services()

    async def _explain(self, chosen: str, error: HAClientError) -> str:
        """Why a notification failed, in words: a bare "HTTP 400" usually means the action doesn't exist."""
        # Only a 400 can be a missing action; anything else (HA down or slow) isn't worth a second request
        if not str(error).startswith("HTTP 400"):
            return str(error)
        try:
            services = await self.notify_services()
        except HAClientError:
            return str(error)
        if chosen in services:
            return str(error)
        message = f"Home Assistant has no action {chosen}"
        guess = suggest_service(chosen, services)
        if guess:
            return f"{message}. Did you mean {guess}?"
        return f"{message}. Choose one from the list." if services else f"{message}, nor any other notify action."

    async def close(self) -> None:
        await self.ndw.close()
