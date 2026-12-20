"""Electricity prices that change through the day, from a Home Assistant sensor.

A price tag can name a sensor (Nord Pool, ENTSO-e, Tibber, Zonneplan, a template of
your own). Its prices are copied into the app's database, so every part of a charging
session is priced with what a kWh cost at that moment, also long after Home Assistant
itself forgot: the recorder keeps the exact values for some days and hourly averages
(long-term statistics) for good.
"""

import asyncio
import logging
import re
import time
from datetime import UTC, datetime

from .config import Config
from .database import Database
from .ha_client import HAClient, HAClientError

logger = logging.getLogger(__name__)

# How often the latest prices are copied; only with a price tag that names a sensor
SYNC_INTERVAL = 300
# A piece without exact values longer than this is filled with the hourly statistics
STATISTICS_GAP = 3600
ENTITY_PATTERN = re.compile(r"^(sensor|input_number|number)\.[a-z0-9_]+$")
CENTS = {"c", "ct", "cent", "cents", "eurocent", "€ct", "ctkr", "¢", "p", "pence", "öre", "øre", "ore"}
ENERGY_UNITS = {"kwh": 1.0, "mwh": 0.001, "wh": 1000.0}


class PriceSensorError(Exception):
    """The sensor can't be used as a price; the message says why."""


def unit_factor(unit: str | None, currency: str) -> float:
    """What to multiply a sensor's value by to get whole currency per kWh."""
    money, _, energy = str(unit or "").replace(" ", "").lower().partition("/")
    factor = 0.01 if money in CENTS else 1.0
    if energy in ENERGY_UNITS:
        return factor * ENERGY_UNITS[energy]
    # No "per": only a bare amount of money can be read as a price per kWh
    if not energy and (factor != 1.0 or money in ("", "€", "$", "£", "kr", "eur", currency.lower())):
        return factor
    raise PriceSensorError(f"it is in {unit}, which is not a price per kWh")


def _price(value, factor: float) -> float | None:
    """A state as a price, None while the sensor had no value."""
    try:
        number = float(value) * factor
    except (TypeError, ValueError):
        return None
    return round(number, 6) if -1000 < number < 1000 else None


def _timestamp(value) -> int | None:
    try:
        return int(datetime.fromisoformat(str(value)).timestamp())
    except ValueError:
        return None


def _iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat()


class EnergyPrices:
    """Keeps the prices of the sensors the price tags name."""

    def __init__(self, config: Config, database: Database, ha_client: HAClient):
        self.config = config
        self.database = database
        self.ha_client = ha_client
        self.errors: dict[str, str] = {}
        self._no_statistics: set[str] = set()
        self._lock = asyncio.Lock()

    async def run(self) -> None:
        if not self.ha_client.available:
            return
        while True:
            for entity in self.database.price_entities():
                try:
                    await self.sync(entity)
                except PriceSensorError as e:
                    if self.errors.get(entity) != str(e):
                        logger.warning(f"Electricity prices: {entity}: {e}")
                    self.errors[entity] = str(e)
                except Exception:
                    # A surprise in one answer must not end the logging of trips
                    logger.exception(f"Electricity prices: reading {entity} failed")
                    self.errors[entity] = "reading it failed, see the app log"
            await asyncio.sleep(SYNC_INTERVAL)

    async def sync(self, entity: str) -> None:
        """Copy the prices since the last time (at first: since the first charge), and price the
        sessions that ended meanwhile. Raises PriceSensorError when the sensor can't be used."""
        if not ENTITY_PATTERN.match(entity):
            raise PriceSensorError("that is not the entity ID of a sensor, such as sensor.electricity_price")
        if not self.ha_client.available:
            raise PriceSensorError("prices from a sensor only work when the app runs in Home Assistant")
        async with self._lock:
            try:
                state = await self.ha_client.get_state(entity)
                if state is None:
                    raise PriceSensorError("Home Assistant has no such entity")
                factor = unit_factor((state.get("attributes") or {}).get("unit_of_measurement"), self.config.currency)
                now = int(time.time())
                known = self.database.price_span(entity)
                earliest = self.database.first_charge_ts() or now - 86400
                if known is None:
                    since = min(earliest, now - 86400)
                    start = await self._copy(entity, since, now, factor, state)
                    reprice_from = since
                else:
                    start, until = known["synced_from"], known["synced_until"]
                    reprice_from = until
                    if earliest < start - STATISTICS_GAP:
                        # Older sessions turned up (an import)
                        older = await self._copy(entity, earliest, start, factor)
                        reprice_from, start = (earliest if older < start else until), older
                    if until < now:
                        await self._copy(entity, until, now, factor, state)
            except HAClientError as e:
                raise PriceSensorError(f"Home Assistant could not be asked: {e}") from e
            self.database.set_price_span(entity, start, now)
            self.errors.pop(entity, None)
        if known is None:
            logger.info(f"Electricity prices: {entity} read since {_iso(start)}")
        await asyncio.to_thread(self.database.recompute_charge_costs, self.config.cost_per_kwh, reprice_from)

    async def _copy(self, entity: str, start: int, end: int, factor: float, state: dict | None = None) -> int:
        """Copy the prices between two moments. Returns from when on they are complete: later than
        `start` when the statistics for the older part could not be read."""
        rows = []
        for item in await self.ha_client.get_history(entity, _iso(start), _iso(end)):
            ts = _timestamp(item.get("last_changed"))
            if ts is not None and ts < end:
                rows.append((max(ts, start), _price(item.get("state"), factor)))
        if not rows and state:
            # Not kept by the recorder: at least the price it has now, since when it has it
            ts = _timestamp(state.get("last_changed"))
            rows.append((min(max(ts or end, start), end), _price(state.get("state"), factor)))
        exact_from = rows[0][0] if rows else end
        if exact_from - start > STATISTICS_GAP:
            try:
                hours = await self.ha_client.get_hourly_statistics(entity, _iso(start - start % 3600), _iso(exact_from))
            except HAClientError as e:
                if entity not in self._no_statistics:
                    logger.warning(f"Electricity prices: no hourly statistics of {entity}, trying again: {e}")
                    self._no_statistics.add(entity)
                self.database.store_prices(entity, exact_from, end, rows)
                return exact_from
            older: list[tuple[int, float | None]] = [(start, None)]
            covered = start
            for hour in hours:
                hour_start, hour_end = _timestamp(hour.get("start")), _timestamp(hour.get("end"))
                if hour_start is None or hour_end is None or hour_end <= start or hour_start >= exact_from:
                    continue
                if hour_start > covered:
                    older.append((covered, None))
                older.append((max(hour_start, start), _price(hour.get("mean", hour.get("state")), factor)))
                covered = hour_end
            if covered < exact_from:
                older.append((covered, None))
            rows = older + rows
        self.database.store_prices(entity, start, end, rows)
        return start
