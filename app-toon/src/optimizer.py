"""The Optimizer: what the measurements say about the heating, and what a change would save.

Everything here is advice. The app can't set the boiler, and it changes nothing by itself. A saving is
worked out from what was measured; where a rule of thumb is needed (the boiler's efficiency by return
temperature) the page says so. Runs in a worker thread, on the read-only connection of Stats.
"""

import itertools
import json
import math
import sqlite3
import statistics
import threading
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .house import STEP_MINUTES, House, Measured, fit_house
from .stats import (
    CONDENSING_RETURN,
    DAY,
    HEATING,
    HOUR,
    SHORT_CYCLE_SECONDS,
    Stats,
    day_key,
    estimated_efficiency,
    price_on,
)

MINUTE = 60
# How far back the behaviour of the heating is looked at, and the gas against the weather
RECENT_DAYS = 28
PROFILE_DAYS = 365
CACHE_SECONDS = 600
# The heat model takes seconds to fit and the house doesn't change: once a day, over two weeks
HOUSE_SECONDS = DAY
HOUSE_DAYS = 14
# Sun, people and appliances heat a house a few degrees; the gas only follows the rest
FREE_HEAT = 2.0
# A heating day runs from 7:00 to 7:00, so a night belongs to the evening before it
DAY_SHIFT = 7 * HOUR
MIN_DAYS = 5
# Days with less than this between inside and outside say little about the heating
MIN_DEGREES = 6.0
# From this many days and this much spread in weather a line can be fitted, with hot water as its base
FIT_DAYS = 14
FIT_SPREAD = 5.0
# The room this far under the set temperature is warming up, otherwise the heating keeps it warm
WARMING_UP = 0.5
WARM_UP_STEP = 0.8
REACHED = 0.2
# The evening, when a lower set temperature is taken for the night's
EVENING = (17, 3)
COOL_HOURS = 3
COMFORT_STEP = 0.5
# The heating water goes down in steps: the next one is advised once the last is done
WATER_STEPS = (70.0, 60.0, 55.0, 50.0)
# Advice that saves less than this share of the gas isn't worth anyone's time
MIN_SHARE = 0.002
NIGHT = (23, 7)
SMALL_HOURS = (1, 5)
KEEP_HOT_BURN = 90
MILD = 16.0
# Heating water a heat pump can make well, with a little slack for the boiler's overshoot
LOW_WATER = 50.0
LOW_WATER_SLACK = 2.0
COLD_DAY = 3.0
COLD_DAYS_NEEDED = 3
TEST_DAYS = 21
TEST_MIN_DAYS = 7
TEST_KINDS = ("sleep", "comfort", "water", "water50", "night", "left_on", "keep_hot", "mild", "other")
OUTCOMES = ("kept", "reverted")
# Of a change made longer ago the advice, and so what it was expected to save, may be gone already
EXPECTED_DAYS = 2
STATE_AGE = 1800
SLOW_AGE = 2 * HOUR


def mean(values: list) -> float | None:
    known = [v for v in values if v is not None]
    return sum(known) / len(known) if known else None


def rounded(value: float | None, digits: int) -> float | None:
    return None if value is None else round(value, digits)


def fit_days(days: list[dict]) -> dict | None:
    """How a day's gas follows from the degrees between inside and outside.

    With enough different weather a line: its base is what doesn't depend on the weather, hot water less
    any free heat beyond the usual. Before that the plain ratio. spread is how far a day normally lies from it, in m³.
    """
    days = [d for d in days if d["degrees"] >= MIN_DEGREES]
    if len(days) < MIN_DAYS:
        return None
    x, y = [d["degrees"] for d in days], [d["gas"] for d in days]
    base, slope, line = 0.0, sum(y) / sum(x), False
    if len(days) >= FIT_DAYS and max(x) - min(x) >= FIT_SPREAD:
        fitted = statistics.linear_regression(x, y)
        if fitted.slope > 0:
            base, slope, line = fitted.intercept, fitted.slope, True
    left = [b - (base + slope * a) for a, b in zip(x, y, strict=True)]
    spread = math.sqrt(sum(r * r for r in left) / max(1, len(left) - (2 if line else 1)))
    return {"days": len(days), "base": base, "per_degree": slope, "line": line, "spread": spread}


def compare(before: list[dict], after: list[dict]) -> dict | None:
    """What the gas did after a change, against what the days before it predict for the same weather.

    Both use one fixed room temperature, so a cooler room counts as the saving it is. margin is twice
    the uncertainty that the normal difference between days gives.
    """
    room = mean([d["room"] for d in before])
    if room is None:
        return None
    before = [{**d, "degrees": room - FREE_HEAT - d["outside"]} for d in before]
    after = [{**d, "degrees": room - FREE_HEAT - d["outside"]} for d in after]
    fit = fit_days(before)
    after = [d for d in after if d["degrees"] >= MIN_DEGREES]
    if fit is None or not after:
        return None
    expected = sum(fit["base"] + fit["per_degree"] * d["degrees"] for d in after)
    used = sum(d["gas"] for d in after)
    error = fit["spread"] * math.sqrt(1 / len(after) + 1 / fit["days"]) / (expected / len(after))
    change = used / expected - 1
    enough = fit["days"] >= TEST_MIN_DAYS and len(after) >= TEST_MIN_DAYS
    return {
        "before_days": fit["days"],
        "after_days": len(after),
        "expected_day": round(expected / len(after), 2),
        "used_day": round(used / len(after), 2),
        "change": round(change, 4),
        "margin": round(2 * error, 4),
        "enough": enough,
        "certain": enough and abs(change) > 2 * error,
    }


def night_of(at: datetime) -> str:
    """The day a night began on."""
    return (at - timedelta(hours=NIGHT[1])).date().isoformat()


class Period:
    """What the heating did in a stretch of time, as one value per minute."""

    def __init__(self, stats: Stats, db: sqlite3.Connection, start: int, end: int):
        self.start = start // MINUTE * MINUTE
        self.size = max(0, (end - self.start) // MINUTE)
        self.end = self.start + self.size * MINUTE
        self._db = db
        self.room = self._minutes("room_temperature", SLOW_AGE)
        self.setpoint = self._minutes("setpoint", SLOW_AGE)
        self.outside = self._minutes("outside_temperature", SLOW_AGE)
        self.supply = self._minutes("boiler_temperature", STATE_AGE)
        self.back = self._minutes("boiler_return_temperature", STATE_AGE)
        self.modulation = self._minutes("modulation", STATE_AGE)
        self.segments, _, _ = stats._burner(db, self.start, self.end)
        self.heat, self.hot_water = [0] * self.size, [0] * self.size
        for begin, stop, kind in self.segments:
            row = self.heat if kind in HEATING else self.hot_water
            for i in range((begin - self.start) // MINUTE, min(self.size, (stop - self.start - 1) // MINUTE + 1)):
                at = self.start + i * MINUTE
                row[i] += min(stop, at + MINUTE) - max(begin, at)
        self.gas_known = [False] * self.size
        self.gas_steps = [
            (middle - span // 2, middle + span // 2, amount)
            for middle, amount, span in stats._all_deltas(db, "gas_total", int(time.time()))
            if self.start <= middle < self.end and 0 < span <= 2 * HOUR
        ]
        self.heating_gas, self.hot_water_gas, self.unknown_gas = self._share_gas()
        self.burning = self._burning()
        self.changes = [
            i
            for i in range(1, self.size)
            if self.setpoint[i] is not None
            and self.setpoint[i - 1] is not None
            and self.setpoint[i] != self.setpoint[i - 1]
        ]

    def _minutes(self, metric: str, age: int) -> list[float | None]:
        rows = self._db.execute(
            "SELECT ts / 60 AS minute, value, MAX(ts) FROM samples WHERE metric = ? AND ts >= ? AND ts < ?"
            " GROUP BY minute ORDER BY minute",
            (metric, self.start - age, self.end),
        )
        out: list[float | None] = [None] * self.size
        first, hold = self.start // MINUTE, age // MINUTE
        last: tuple[int, float] | None = None

        def fill(until: int) -> None:
            if last:
                for i in range(max(0, last[0]), min(until, last[0] + hold, self.size)):
                    out[i] = last[1]

        for minute, value, _ in rows:
            fill(minute - first)
            last = (minute - first, value)
        fill(self.size)
        return out

    def _burning(self) -> dict[str, list[int]]:
        """The minutes the flame heated the house, warming it up or keeping it warm."""
        kinds: dict[str, list[int]] = {"warm_up": [], "keep": []}
        for i, seconds in enumerate(self.heat):
            if seconds < MINUTE / 2 or self.room[i] is None or self.setpoint[i] is None:
                continue
            if self.supply[i] is None or self.back[i] is None:
                continue
            kinds["warm_up" if self.setpoint[i] - self.room[i] >= WARMING_UP else "keep"].append(i)
        return kinds

    def while_burning(self, kind: str) -> dict | None:
        minutes = self.burning[kind]
        if len(minutes) < 30:
            return None
        lowest = [self.modulation[i] <= 1 for i in minutes if self.modulation[i] is not None]
        return {
            "hours": round(len(minutes) / 60, 1),
            "return": round(mean([self.back[i] for i in minutes]), 1),
            "supply": round(mean([self.supply[i] for i in minutes]), 1),
            "supply_max": round(max(self.supply[i] for i in minutes), 1),
            "difference": round(mean([self.supply[i] - self.back[i] for i in minutes]), 1),
            "lowest_power": round(sum(lowest) / len(lowest), 2) if lowest else None,
        }

    def _share_gas(self) -> tuple[list[float], list[float], float]:
        """The gas of each minute for heating and for hot water, shared out by the burner's time and power,
        and what was used without a known flame."""
        heating, hot_water, unknown = [0.0] * self.size, [0.0] * self.size, 0.0
        for begin, stop, amount in self.gas_steps:
            first, last = max(0, (begin - self.start) // MINUTE), min(self.size, (stop - self.start) // MINUTE + 1)
            self.gas_known[first:last] = [True] * (last - first)
            shares = [
                (i, self.heat[i] * max(self.modulation[i] or 0, 15), self.hot_water[i] * 60) for i in range(first, last)
            ]
            total = sum(heat + hot for _, heat, hot in shares)
            if not total:
                unknown += amount
                continue
            for i, heat, hot in shares:
                heating[i] += amount * heat / total
                hot_water[i] += amount * hot / total
        return heating, hot_water, unknown

    def gas_split(self) -> dict[str, float]:
        warming = sum(self.heating_gas[i] for i in self.burning["warm_up"])
        return {
            "warm_up": warming,
            "keep": sum(self.heating_gas) - warming,
            "hot_water": sum(self.hot_water_gas),
            "unknown": self.unknown_gas,
        }

    def night_hours(self) -> list[dict]:
        """Each night from 23:00 to 7:00: what was asked, how warm it was, and how long the heating held it."""
        groups: dict[str, list[int]] = defaultdict(list)
        for i in range(self.size):
            at = datetime.fromtimestamp(self.start + i * MINUTE)
            if (
                (at.hour >= NIGHT[0] or at.hour < NIGHT[1])
                and self.room[i] is not None
                and self.setpoint[i] is not None
            ):
                groups[night_of(at)].append(i)
        rows = []
        for day, minutes in groups.items():
            if len(minutes) < 7 * 60:
                continue
            asked = Counter(round(self.setpoint[i], 1) for i in minutes).most_common(1)[0][0]
            flame = sum(self.heat[i] for i in minutes) / MINUTE
            held = sum(self.room[i] <= asked + REACHED + 0.1 for i in minutes) / 60 if flame >= 20 else 0.0
            rows.append({"day": day, "asked": asked, "held": held})
        return rows

    def measured(self, kwh_per_m3: float) -> tuple[int, Measured] | None:
        """The longest stretch of whole days in which everything the heat model needs is known, and the
        minute it starts."""
        start = begin = best = 0
        rows = zip(self.room, self.outside, self.setpoint, self.gas_known, strict=True)
        for i, (room, outside, asked, gas) in enumerate(rows):
            if room is None or outside is None or asked is None or not gas:
                begin = i + 1
            elif i + 1 - begin > best:
                start, best = begin, i + 1 - begin
        days = best // (24 * 60)
        if days < MIN_DAYS:
            return None
        start += best - days * 24 * 60
        kwh = kwh_per_m3 * estimated_efficiency(45.0) * 60
        steps = [range(i, i + STEP_MINUTES) for i in range(start, start + days * 24 * 60, STEP_MINUTES)]
        return start, Measured(
            room=[self.room[step[0]] for step in steps],
            outside=[self.outside[step[0]] for step in steps],
            asked=[self.setpoint[step[-1]] for step in steps],
            heat=[sum(self.heating_gas[i] for i in step) / STEP_MINUTES * kwh for step in steps],
        )

    def hour(self, i: int) -> int:
        return datetime.fromtimestamp(self.start + i * MINUTE).hour

    def _until_change(self, i: int) -> int:
        return next((c for c in self.changes if c > i), self.size)

    def warm_ups(self) -> list[dict]:
        """Every time a higher set temperature had to be reached: how long it took."""
        rows = []
        for i in self.changes:
            room, target = self.room[i], self.setpoint[i]
            if target <= self.setpoint[i - 1] or room is None or target - room < WARM_UP_STEP:
                continue
            stop = self._until_change(i)
            hit = next((j for j in range(i, stop) if (self.room[j] or 0) >= target - REACHED), None)
            # Still going on, or changed again too soon to say it wasn't reached
            if hit is None and (stop == self.size or stop - i < 180):
                continue
            begin = self.start + i * MINUTE
            rows.append(
                {
                    "ts": begin,
                    "from": round(room, 1),
                    "to": round(target, 1),
                    "minutes": None if hit is None else hit - i,
                    "outside": rounded(mean(self.outside[i : hit or stop]), 1),
                }
            )
        return rows

    def nights(self) -> list[dict]:
        """The evenings a lower temperature was set and the heating stayed off: how the room cooled."""
        rows = []
        for i in self.changes:
            hour = datetime.fromtimestamp(self.start + i * MINUTE).hour
            if self.setpoint[i] >= self.setpoint[i - 1] or not (hour >= EVENING[0] or hour < EVENING[1]):
                continue
            stop = self._until_change(i)
            if self.room[i] is None or stop - i < COOL_HOURS * 60 or i + COOL_HOURS * 60 >= self.size:
                continue
            if sum(self.heat[i + 10 : i + COOL_HOURS * 60]) > 2 * MINUTE:
                continue
            curve = [self.room[i + step] for step in range(0, COOL_HOURS * 60 + 1, 15)]
            if None in curve or curve[0] <= curve[-1]:
                continue
            finished = stop < self.size and self.setpoint[stop] > self.setpoint[i]
            low = self.room[stop - 1] if finished else None
            rows.append(
                {
                    "ts": self.start + i * MINUTE,
                    "curve": [round(v, 2) for v in curve],
                    "outside": rounded(mean(self.outside[i : i + COOL_HOURS * 60]), 1),
                    # How far the room had cooled when the heating was asked again
                    "drop": None if low is None else round(max(0.0, curve[0] - low), 2),
                }
            )
        return rows

    def comfort(self) -> dict | None:
        """The highest temperature that is asked for a good part of the time."""
        held = Counter(round(v, 1) for v in self.setpoint if v is not None)
        total = sum(held.values())
        if total < DAY / MINUTE:
            return None
        often = [value for value, minutes in held.items() if minutes >= 0.15 * total]
        if not often:
            return None
        return {"temperature": max(often), "hours": round(held[max(often)] / total * 24, 1)}

    def cooler_water(self, target: float) -> float:
        """The share of the heating gas saved with heating water up to target: where the supply was
        warmer, the return would be as many degrees cooler."""
        minutes = self.burning["warm_up"] + self.burning["keep"]
        if not minutes:
            return 0.0
        now = cooler = weight = 0.0
        for i in minutes:
            power = max(self.modulation[i] or 0, 15)
            back = self.back[i]
            less = max(self.room[i], back - max(0.0, self.supply[i] - target))
            # Gas needed for the same heat goes with one over the efficiency
            heat = power * estimated_efficiency(back)
            now += power
            cooler += heat / estimated_efficiency(min(back, less))
            weight += heat
        return 1 - cooler / now if now else 0.0

    def low_water_days(self) -> dict:
        """Cold days on which the heating water stayed low, and whether the house was warm enough."""
        groups: dict[str, list[int]] = defaultdict(list)
        for i in range(self.size):
            groups[day_key(self.start + i * MINUTE - DAY_SHIFT)].append(i)
        burning = set(self.burning["warm_up"] + self.burning["keep"])
        cold, low, warm, coldest = 0, 0, 0, None
        for minutes in groups.values():
            outside = [self.outside[i] for i in minutes if self.outside[i] is not None]
            if len(outside) < 20 * 60:
                continue
            average = sum(outside) / len(outside)
            coldest = average if coldest is None else min(coldest, average)
            supply = sorted(self.supply[i] for i in minutes if i in burning)
            if average > COLD_DAY or len(supply) < 60:
                continue
            cold += 1
            if supply[int(len(supply) * 0.95)] > LOW_WATER + LOW_WATER_SLACK:
                continue
            low += 1
            asked = [
                self.setpoint[i] - self.room[i]
                for i in minutes
                if self.room[i] is not None and self.setpoint[i] is not None
            ]
            # Warming up in the morning may take a few hours, not the whole day
            if sum(short > WARMING_UP for short in asked) <= 0.15 * len(asked):
                warm += 1
        return {"cold": cold, "low": low, "warm": warm, "coldest": rounded(coldest, 1)}

    def summary(self) -> dict:
        """The numbers a test compares, besides the gas."""
        warm_ups = self.warm_ups()
        times = [w["minutes"] for w in warm_ups if w["minutes"] is not None]
        up = self.while_burning("warm_up")
        both = [i for kind in self.burning.values() for i in kind]
        return {
            "warm_up_minutes": round(statistics.median(times)) if times else None,
            "warm_ups": len(warm_ups),
            "reached": len(times),
            "warm_up_return": up["return"] if up else None,
            "supply": rounded(mean([self.supply[i] for i in both]), 1),
            "room": rounded(mean(self.room), 1),
            "outside": rounded(mean(self.outside), 1),
        }


@dataclass
class Facts:
    """What a rule can use: the recent weeks, and what a degree costs."""

    period: Period
    # The heat model with the moments of its steps; None while there is too little to fit it
    house: House | None
    moments: list[datetime]
    nights: list[dict]
    warm_ups: list[dict]
    heating_day: float
    # The days with gas readings
    length: float

    def schedule_saves(self, change) -> float:
        """Gas a day saved by another schedule: change gets a moment and the temperature asked then."""
        asked = [change(at, value) for at, value in zip(self.moments, self.house.measured.asked, strict=True)]
        return self.heating_day * self.house.saving(asked)


def is_night(at: datetime) -> bool:
    return at.hour >= NIGHT[0] or at.hour < NIGHT[1]


def sleep_earlier(f: Facts) -> dict | None:
    drops = [n["drop"] for n in f.nights if n["drop"] is not None]
    if not f.house or len(drops) < 3:
        return None
    after_hour = [n["curve"][4] for n in f.nights]
    asked, ahead = f.house.measured.asked, 60 // STEP_MINUTES
    evening = {n["ts"] for n in f.nights}
    earlier = list(asked)
    for i in range(1, len(asked)):
        begins = f.moments[i].timestamp()
        if asked[i] < asked[i - 1] and any(abs(begins - ts) <= STEP_MINUTES * MINUTE for ts in evening):
            earlier[max(0, i - ahead) : i] = [asked[i]] * min(i, ahead)
    return {
        "m3_day": f.heating_day * f.house.saving(earlier),
        "drop": round(mean(drops), 1),
        "after_hour": [round(min(after_hour), 1), round(max(after_hour), 1)],
    }


def comfort_lower(f: Facts) -> dict | None:
    comfort = f.period.comfort()
    if not f.house or not comfort or comfort["temperature"] < 20:
        return None
    warm, to = comfort["temperature"], comfort["temperature"] - COMFORT_STEP
    return {
        "m3_day": f.schedule_saves(lambda _, asked: to if abs(asked - warm) < 0.1 else asked),
        "from": warm,
        "to": to,
        "hours": comfort["hours"],
        "degree_share": round(f.schedule_saves(lambda _, asked: asked - 1) / f.heating_day, 3),
    }


def cooler_water(f: Facts) -> dict | None:
    parts = {kind: f.period.while_burning(kind) for kind in ("warm_up", "keep")}
    highest = max((part["supply_max"] for part in parts.values() if part), default=0)
    target = next((step for step in WATER_STEPS if step < highest - 2), None)
    # A house that already doesn't get warm needs its warm water
    if target is None or any(w["minutes"] is None for w in f.warm_ups):
        return None
    return {
        "m3_day": f.heating_day * f.period.cooler_water(target),
        "from": highest,
        "to": target,
        "keep_supply": parts["keep"] and parts["keep"]["supply"],
    }


def usual_night(nights: list[dict]) -> float | None:
    """The temperature asked at night: the lowest that is set on a good part of the nights."""
    asked = Counter(n["asked"] for n in nights)
    return min((value for value, times in asked.items() if times >= 0.3 * len(nights)), default=None)


def night_lower(f: Facts) -> dict | None:
    nights = f.period.night_hours()
    usual = usual_night(nights)
    held = [n for n in nights if n["asked"] == usual and n["held"] >= 1]
    if not f.house or len(held) < 3 or usual <= 15:
        return None
    saved = f.schedule_saves(lambda at, asked: asked - 1 if is_night(at) and abs(asked - usual) < 0.1 else asked)
    return {"m3_day": saved, "from": usual, "to": usual - 1, "nights": len(held), "of": len(nights)}


def night_left_on(f: Facts) -> dict | None:
    nights = f.period.night_hours()
    usual = usual_night(nights)
    if not f.house or usual is None or len(nights) < 5:
        return None
    warm = [n for n in nights if n["asked"] >= usual + 1 and n["held"] > 0]
    if len(warm) < 2:
        return None
    days = {n["day"] for n in warm}

    def lowered(at: datetime, asked: float) -> float:
        return min(asked, usual) if is_night(at) and night_of(at) in days else asked

    return {
        "m3_day": f.schedule_saves(lowered),
        "nights": len(warm),
        "of": len(nights),
        "asked": max(n["asked"] for n in warm),
        "usual": usual,
    }


def hot_water_ready(f: Facts) -> dict | None:
    """Short burns for hot water in the small hours, night after night: nobody opens a tap then."""
    p = f.period
    small = [i for i in range(p.size) if SMALL_HOURS[0] <= p.hour(i) < SMALL_HOURS[1] and p.supply[i] is not None]
    nights = len(small) / 60 / (SMALL_HOURS[1] - SMALL_HOURS[0])
    burns = [
        stop - begin
        for begin, stop, kind in p.segments
        if kind not in HEATING and SMALL_HOURS[0] <= datetime.fromtimestamp(begin).hour < SMALL_HOURS[1]
    ]
    if nights < 5 or len(burns) < nights or max(burns) > KEEP_HOT_BURN:
        return None
    gas = sum(p.hot_water_gas[i] for i in small) / len(small) * 24 * 60
    return {"m3_day": gas, "per_night": round(len(burns) / nights, 1), "longest": max(burns)}


def heating_when_mild(f: Facts) -> dict | None:
    p = f.period
    minutes = [i for i in range(p.size) if p.heating_gas[i] and (p.outside[i] or -99) >= MILD]
    days = {day_key(p.start + i * MINUTE) for i in minutes}
    if len(days) < 3:
        return None
    return {"m3_day": sum(p.heating_gas[i] for i in minutes) / f.length, "days": len(days), "outside": MILD}


# Every rule looks at the latest measurements each time, and gives advice only when they call for it
RULES = {
    "sleep": sleep_earlier,
    "comfort": comfort_lower,
    "water": cooler_water,
    "night": night_lower,
    "left_on": night_left_on,
    "keep_hot": hot_water_ready,
    "mild": heating_when_mild,
}
# These depend on the season: half a warm week says nothing about a year
NOT_PER_YEAR = ("mild", "keep_hot")
# These need the heat model; without it nothing can be said about them
NEED_HOUSE = ("sleep", "comfort", "night", "left_on")


class Optimizer:
    """Answers the Optimizer page. Call from a worker thread."""

    def __init__(self, stats: Stats):
        self.stats = stats
        # One calculation at a time: a second page that opens waits for the first one's answer
        self._lock = threading.Lock()
        self._report: tuple[float, dict] | None = None
        self._tests: dict[int, tuple[float, dict]] = {}
        self._house: tuple[float, House | None, list[datetime]] | None = None

    def clear_cache(self) -> None:
        with self._lock:
            self._report = None
            self._house = None
            self._tests.clear()

    def heating_days(self, db: sqlite3.Connection, start: int, end: int) -> list[dict]:
        """Complete heating days: the gas, and the average temperature inside and outside."""
        gas: dict[str, float] = defaultdict(float)
        covered: dict[str, int] = defaultdict(int)
        for middle, amount, span in self.stats._all_deltas(db, "gas_total", int(time.time())):
            if start <= middle < end and span <= 2 * HOUR:
                day = day_key(middle - DAY_SHIFT)
                gas[day] += amount
                covered[day] += span
        averages = {}
        for name, metric in (("room", "room_temperature"), ("outside", "outside_temperature")):
            hours: dict[str, list[float]] = defaultdict(list)
            for ts, value in db.execute(
                "SELECT ts, avg FROM hourly WHERE metric = ? AND ts >= ? AND ts < ?", (metric, start, end)
            ):
                hours[day_key(ts - DAY_SHIFT)].append(value)
            averages[name] = {day: mean(values) for day, values in hours.items() if len(values) >= 20}
        rows = []
        for day in sorted(gas):
            room, outside = averages["room"].get(day), averages["outside"].get(day)
            if covered[day] < 22 * HOUR or room is None or outside is None:
                continue
            rows.append(
                {"day": day, "gas": gas[day], "room": room, "outside": outside, "degrees": room - FREE_HEAT - outside}
            )
        return rows

    def _year_heating(self, db: sqlite3.Connection, now: int) -> float | None:
        """The gas for heating in the past year: all of it, less what a summer day uses. None without a
        whole year of readings."""
        days: dict[str, float] = defaultdict(float)
        covered = 0
        for middle, amount, span in self.stats._all_deltas(db, "gas_total", now):
            if middle >= now - 365 * DAY:
                days[day_key(middle)] += amount
                covered += span
        summer = [amount for day, amount in days.items() if day[5:7] in ("06", "07", "08")]
        if covered < 330 * DAY or len(summer) < 30:
            return None
        return max(0.0, sum(days.values()) - statistics.median(summer) * 365)

    def report(self, now: int | None = None) -> dict:
        now = now or int(time.time())
        with self._lock:
            if self._report and now - self._report[0] < CACHE_SECONDS:
                return self._report[1]
            db = self.stats._connect()
            try:
                result = self._work_out(db, now)
            finally:
                db.close()
            self._report = (now, result)
            return result

    def _heat_model(
        self, db: sqlite3.Connection, first: int, end: int, now: int
    ) -> tuple[House | None, list[datetime]]:
        if self._house and now - self._house[0] < (HOUSE_SECONDS if self._house[1] else HOUR):
            return self._house[1:]
        period = Period(self.stats, db, max(first, end - HOUSE_DAYS * DAY), end)
        found = period.measured(self.stats.gas_kwh_per_m3)
        house, moments = None, []
        if found and sum(found[1].heat) > 0:
            begin, measured = found
            house = fit_house(measured)
            step = STEP_MINUTES * MINUTE
            at = period.start + begin * MINUTE
            moments = [datetime.fromtimestamp(at + i * step) for i in range(len(measured.room))]
        self._house = (now, house, moments)
        return house, moments

    def _work_out(self, db: sqlite3.Connection, now: int) -> dict:
        first, last = db.execute(
            "SELECT MIN(ts), MAX(ts) FROM samples WHERE metric = 'boiler_temperature' AND ts >= ?",
            (now - RECENT_DAYS * DAY,),
        ).fetchone()
        outside = db.execute("SELECT 1 FROM hourly WHERE metric = 'outside_temperature' LIMIT 1").fetchone()
        price = price_on(self.stats.prices, day_key(now)) if self.stats.prices else None
        gas_price = price["gas"] if price and price["gas"] > 0 else None
        result = {
            "ready": False,
            "outside_sensor": outside is not None,
            "gas_price": gas_price,
            "min_days": MIN_DAYS,
        }
        if first is None:
            return result
        period = Period(self.stats, db, first, min(now, last + MINUTE))
        house, moments = self._heat_model(db, first, period.end, now)
        days = self.heating_days(db, now - PROFILE_DAYS * DAY, now)
        fit = fit_days(days)
        keep, warm_up = period.while_burning("keep"), period.while_burning("warm_up")
        split = period.gas_split()
        nights, warm_ups = period.nights(), period.warm_ups()
        known = sum(split.values())
        length = sum(stop - begin for begin, stop, _ in period.gas_steps) / DAY
        gas_day = known / length if length >= 1 else None
        heating_day = (known - split["hot_water"] - split["unknown"]) / length if length >= 1 else None
        result.update(
            ready=keep is not None or warm_up is not None,
            start=period.start,
            end=period.end,
            days=round((period.end - period.start) / DAY, 1),
            gas_day=rounded(gas_day, 2),
            gas_split={k: round(v / known, 3) for k, v in split.items()} if known else None,
            per_degree=rounded(self._gas_per_degree(house) if house else fit and fit["per_degree"], 3),
            model_error=rounded(house and house.error, 2),
            keep=keep,
            warm_up=warm_up,
            warm_ups=self._warm_up_times(warm_ups),
            first_hour=[round(n["curve"][4] - n["curve"][0], 2) for n in nights],
            heating_days=len([d for d in days if d["degrees"] >= MIN_DEGREES]),
        )
        result["advice"], result["watching"] = [], []
        if gas_day and heating_day and gas_day > 0.2:
            year = self._year_heating(db, now)
            facts = Facts(period, house, moments, nights, warm_ups, heating_day, length)
            for kind, rule in RULES.items():
                item = rule(facts)
                saved = item.pop("m3_day") if item else 0.0
                if saved < MIN_SHARE * gas_day:
                    if house or kind not in NEED_HOUSE:
                        result["watching"].append(kind)
                    continue
                per_year = None if year is None or kind in NOT_PER_YEAR else saved / heating_day * year
                item |= {"kind": kind, "share": round(saved / gas_day, 4)}
                item |= {"m3_week": round(saved * 7, 2), "m3_year": rounded(per_year, 1)}
                for span in ("week", "year"):
                    m3 = item[f"m3_{span}"]
                    item[f"euro_{span}"] = None if gas_price is None or m3 is None else round(m3 * gas_price, 2)
                result["advice"].append(item)
            result["advice"].sort(key=lambda a: a["m3_week"], reverse=True)
        result["checks"] = self._checks(db, period, keep, warm_up, warm_ups)
        hot = [w for w in warm_ups if w["minutes"]]
        if hot and any(a["kind"] == "water" for a in result["advice"]):
            # The latest one with the hours after it measured too
            whole = [w for w in hot if w["ts"] + 9 * HOUR <= period.end] or hot
            begin = whole[-1]["ts"] - HOUR
            result["example"] = {"start": begin, "end": min(period.end, begin + 10 * HOUR)}
        result["house"] = self._describe(
            period, days, fit, nights, house, (known and split["hot_water"] / length) or 0.0
        )
        return result

    @staticmethod
    def _warm_up_times(warm_ups: list[dict]) -> dict | None:
        reached = [w for w in warm_ups if w["minutes"] is not None]
        if not reached:
            return None
        target = Counter(w["to"] for w in reached).most_common(1)[0][0]
        same = [w for w in reached if w["to"] == target]
        times = [w["minutes"] for w in same]
        return {
            "to": target,
            "from": round(mean([w["from"] for w in same]), 1),
            "shortest": min(times),
            "longest": max(times),
            "median": round(statistics.median(times)),
            "count": len(same),
        }

    @staticmethod
    def _checks(db: sqlite3.Connection, period: Period, keep, warm_up, warm_ups: list[dict]) -> list[dict]:
        checks = []
        part = keep or warm_up
        if part:
            minutes = period.burning["warm_up"] + period.burning["keep"]
            hot = sum(period.back[i] >= CONDENSING_RETURN for i in minutes) / len(minutes)
            checks.append(
                {"kind": "return", "ok": part["return"] < 50 and hot < 0.1, "hot_share": round(hot, 2)}
                | {"keep": keep and keep["return"], "warm_up": warm_up and warm_up["return"]}
            )
            checks.append(
                {"kind": "difference", "ok": 5 <= part["difference"] <= 25}
                | {"keep": keep and keep["difference"], "warm_up": warm_up and warm_up["difference"]}
            )
        if warm_ups:
            reached = sum(w["minutes"] is not None for w in warm_ups)
            checks.append({"kind": "reached", "ok": reached == len(warm_ups), "reached": reached, "of": len(warm_ups)})
        starts = [
            row[0]
            for row in db.execute(
                "SELECT value FROM samples WHERE metric = 'failed_burner_starts' AND ts >= ? ORDER BY ts",
                (period.start,),
            )
        ]
        if starts:
            failed = sum(max(0, b - a) for a, b in itertools.pairwise(starts))
            checks.append({"kind": "failed_starts", "ok": failed == 0, "failed": int(failed)})
        burns = [stop - begin for begin, stop, kind in period.segments if kind in HEATING]
        if len(burns) >= 10:
            short = sum(length < SHORT_CYCLE_SECONDS for length in burns)
            checks.append(
                {"kind": "short_burns", "ok": short <= 0.25 * len(burns), "short": short, "of": len(burns)}
                | {"lowest_power": keep and keep["lowest_power"]}
            )
        low = db.execute(
            "SELECT MIN(value) FROM samples WHERE metric = 'boiler_pressure' AND value > 0 AND ts >= ?",
            (period.end - 7 * DAY,),
        ).fetchone()[0]
        if low is not None:
            checks.append({"kind": "pressure", "ok": low >= 1.2, "lowest": round(low, 2)})
        return sorted(checks, key=lambda c: c["ok"])

    def _gas_per_degree(self, house: House) -> float:
        return house.loss * 24 / (self.stats.gas_kwh_per_m3 * estimated_efficiency(45.0))

    def _describe(
        self,
        period: Period,
        days: list[dict],
        fit: dict | None,
        nights: list[dict],
        house: House | None,
        hot_water: float,
    ) -> dict:
        heating = [d for d in days if d["degrees"] >= MIN_DEGREES]
        result: dict = {
            "days": [{"day": d["day"], "gas": round(d["gas"], 2), "outside": round(d["outside"], 1)} for d in heating],
            "nights": nights[-7:],
            "line": None,
            "cold": None,
            "heat_pump": self._heat_pump(period.low_water_days()),
        }
        if not fit:
            return result
        room = mean([d["room"] for d in heating])
        base, per_degree = fit["base"] - fit["per_degree"] * FREE_HEAT, fit["per_degree"]
        if house and not fit["line"]:
            # Few days in much the same weather: the heat model knows more about other weather
            per_degree = self._gas_per_degree(house)
            base = hot_water - house.free / house.loss * per_degree
        result["line"] = {"room": round(room, 1), "base": round(base, 3), "per_degree": round(per_degree, 4)}
        kwh = self.stats.gas_kwh_per_m3 * estimated_efficiency(45.0)
        gas = {degrees: base + per_degree * (room + degrees) for degrees in (0, 10)}
        result["cold"] = {
            "gas_0": round(gas[0], 1),
            "gas_10": round(gas[10], 1),
            "power_10": round((gas[10] - hot_water) * kwh / 24, 1),
            "coldest_day": round(min(d["outside"] for d in heating), 1),
        }
        return result

    @staticmethod
    def _heat_pump(found: dict) -> dict:
        state = "unknown"
        if found["low"] >= COLD_DAYS_NEEDED:
            state = (
                "yes" if found["warm"] >= 0.8 * found["low"] else "no" if found["warm"] < found["low"] / 2 else state
            )
        return {"state": state, **found}

    # Tests

    def test_result(self, test: dict, others: list[dict], now: int | None = None) -> dict:
        """What a test shows so far: gas for the same weather before and after, and what else changed."""
        if test.get("result"):
            return test["result"]
        now = now or int(time.time())
        with self._lock:
            cached = self._tests.get(test["id"])
            if cached and now - cached[0] < CACHE_SECONDS:
                return cached[1]
            result = self._work_out_test(test, others, now)
            self._tests[test["id"]] = (now, result)
            return result

    def _work_out_test(self, test: dict, others: list[dict], now: int) -> dict:
        changed = date.fromisoformat(test["day"])
        begin = changed - timedelta(days=TEST_DAYS)
        for other in others:
            if other["id"] == test["id"] or other["day"] >= test["day"] or not other["end_day"]:
                continue
            # Another change may not count as this one's: what was kept is the new normal, from its start
            clean = other["day"] if other["outcome"] == "kept" else other["end_day"]
            begin = max(begin, date.fromisoformat(clean) + timedelta(days=1))

        def moment(day: date) -> int:
            return int(datetime(day.year, day.month, day.day, 7).timestamp())

        # The day of the change itself is neither before nor after
        before = (moment(begin), moment(changed))
        after = (moment(changed + timedelta(days=1)), now)
        db = self.stats._connect()
        try:
            days = [self.heating_days(db, *span) if span[1] > span[0] else [] for span in (before, after)]
            gas = compare(*days)
            # The behaviour needs samples, minute by minute; for a long test its last weeks are enough
            recent = (max(after[0], now - RECENT_DAYS * DAY), now)
            behaviour = [
                Period(self.stats, db, *span).summary() if span[1] - span[0] >= DAY else None
                for span in (before, recent)
            ]
        finally:
            db.close()
        return {
            "gas": gas,
            "days": [len(rows) for rows in days],
            "needed": TEST_MIN_DAYS,
            "aim": TEST_DAYS,
            "before": behaviour[0],
            "after": behaviour[1],
            "saved": self._saved(gas, test["day"]),
        }

    def _saved(self, gas: dict | None, day: str) -> dict | None:
        """What the change saves in a week with this weather, in gas and in euro."""
        if not gas:
            return None
        m3 = (gas["expected_day"] - gas["used_day"]) * 7
        price = price_on(self.stats.prices, day) if self.stats.prices else None
        return {
            "m3_week": round(m3, 2),
            "euro_week": round(m3 * price["gas"], 2) if price and price["gas"] > 0 else None,
        }


def parse_test(body: object, today: date) -> dict:
    """A new test as the page sends it. Raises ValueError with what is wrong with it."""
    kinds = body.get("kinds") if isinstance(body, dict) else None
    if not isinstance(kinds, list) or not kinds or any(kind not in TEST_KINDS for kind in kinds):
        raise ValueError("Choose what you changed")
    if "water" in kinds and "water50" in kinds:
        raise ValueError("The heating water can have only one new temperature")
    name = body.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Give the test a name")
    try:
        day = date.fromisoformat(body.get("day"))
    except (TypeError, ValueError) as e:
        raise ValueError("Give the day of the change as a date") from e
    if day > today or day < today - timedelta(days=60):
        raise ValueError("The day of the change must be within the past 60 days")
    return {"kinds": [kind for kind in TEST_KINDS if kind in kinds], "name": name.strip()[:160], "day": day.isoformat()}


def load_result(text: str | None) -> dict | None:
    return json.loads(text) if text else None
