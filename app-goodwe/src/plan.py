"""The rest of the day: how full the battery is expected to be, quarter by quarter.

The house's use is the average of the same quarter of the hour over the last two weeks, the sun is
the forecast. Used for the day chart, and by the controller to see whether the sun fills the
battery anyway.
"""

import itertools
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

QUARTER = 900
PROFILE_DAYS = 14
# Of what goes in, this much is stored; and of what is stored, this much comes out
ONE_WAY = 0.92
MAX_CHARGE_W = 2500.0
MAX_DISCHARGE_W = 2300.0


def house_profile(con, now: datetime, days: int = PROFILE_DAYS) -> list[float]:
    """Average W of the house, without the miners, in each quarter of the day (96 values).

    One in three of the recent rows is plenty; the compacted ones sit on the last second of a minute."""
    start = int((now - timedelta(days=days)).timestamp())
    end = int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    total: dict[int, float] = defaultdict(float)
    count: dict[int, int] = defaultdict(int)
    for ts, text in con.execute(
        "SELECT ts, data FROM snapshots WHERE ts >= ? AND ts < ? AND (ts % 3 = 0 OR ts % 60 = 59)", (start, end)
    ):
        d = json.loads(text)
        if d.get("load_ptotal") is None:
            continue
        t = datetime.fromtimestamp(ts)
        q = (t.hour * 60 + t.minute) // 15
        total[q] += max(float(d["load_ptotal"]) - max(float(d.get("miners_w") or 0), 0), 0)
        count[q] += 1
    if not count:
        return []
    mean = sum(total.values()) / sum(count.values())
    return [total[q] / count[q] if count[q] else mean for q in range(96)]


@dataclass
class Battery:
    capacity_kwh: float
    floor: float  # % the battery may discharge to
    charge_w: float = 0.0  # what a full charge takes from the grid, 0 = none


def sun_at(points: list[dict], ts: float) -> float:
    """Forecast W at a moment, straight lines between the hourly points."""
    if not points or ts < points[0]["ts"] or ts > points[-1]["ts"]:
        return 0.0
    for a, b in itertools.pairwise(points):
        if a["ts"] <= ts <= b["ts"]:
            return a["watts"] + (b["watts"] - a["watts"]) * (ts - a["ts"]) / max(b["ts"] - a["ts"], 1)
    return float(points[-1]["watts"])


def expect(now: datetime, soc: float, battery: Battery, profile: list[float], sun: list[dict], held) -> list[dict]:
    """Quarter by quarter until midnight. `held(when, soc)` tells whether the battery may not discharge."""
    out: list[dict] = []
    if not profile or battery.capacity_kwh <= 0:
        return out
    ts = int(now.timestamp()) // QUARTER * QUARTER + QUARTER
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    level = battery.capacity_kwh * soc / 100
    floor = battery.capacity_kwh * battery.floor / 100
    charging = battery.charge_w > 0
    while ts < midnight:
        when = datetime.fromtimestamp(ts)
        load = profile[(when.hour * 60 + when.minute) // 15]
        solar = sun_at(sun, ts + QUARTER / 2)
        surplus = solar - load
        room = (battery.capacity_kwh - level) / 0.25 / ONE_WAY * 1000
        state, power = "idle", 0.0
        if charging and room > 1:
            power, state = min(max(battery.charge_w, min(surplus, MAX_CHARGE_W)), room), "charge_grid"
            if surplus >= battery.charge_w:
                state = "charge"
        elif surplus > 0:
            power = min(surplus, MAX_CHARGE_W, room)
            state = "charge" if power > 50 else "idle"
        elif held(when, level / battery.capacity_kwh * 100):
            state = "hold" if level > floor + battery.capacity_kwh * 0.01 else "idle"  # empty is not held
        else:
            power = -min(-surplus, MAX_DISCHARGE_W, max(level - floor, 0) / 0.25 * ONE_WAY * 1000)
            state = "discharge" if power < -50 else "idle"
        level += (power * ONE_WAY if power > 0 else power / ONE_WAY) * 0.25 / 1000
        level = min(max(level, 0.0), battery.capacity_kwh)
        if charging and level >= battery.capacity_kwh * 0.999:
            charging = False
        out.append(
            {
                "ts": ts,
                "solar": round(solar),
                "load": round(load),
                "battery": round(power),
                "left": round(max(surplus - max(power, 0), 0)),
                "soc": round(level / battery.capacity_kwh * 100, 1),
                "state": state,
            }
        )
        ts += QUARTER
    return out


def spare_kwh(rows: list[dict]) -> float:
    """Solar that neither the house nor the battery is expected to take today."""
    return round(sum(r["left"] for r in rows) * 0.25 / 1000, 2)
