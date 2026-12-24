"""What a switched device draws, learned from the house's own power.

When something is switched, the power of the house steps up or down. One step says little (the fridge
may start in the same minute), many of them do: the median over all the times a device was switched is
what it draws, and how far those steps lie apart says how sure that is.

- A *moment* is one or more switches within GROUP_SECONDS, with the step in the house's power: the
  median just after it minus the median just before it. Nothing else may be switched in those windows.
- Devices that are always switched together can't be told apart: they are learned as one group.
- A moment with several devices counts for one of them once the draw of the others is known.
- A dimmed light steps by less than it draws at full brightness. Where the brightness is known the step
  is scaled up to full; the brighter the light was, the more that moment counts.
- Something on the network (a device tracker) is seen late: it is home some seconds after it was switched
  on, and away only minutes after it was switched off. Its moments leave that time out.
"""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from itertools import pairwise
from statistics import median

# Switches this close together are one moment
GROUP_SECONDS = 45
# The windows before and after a moment, and the time around it that is left out: the inverter is read
# every 20 s, and Home Assistant hears of some switches a little late
WINDOW_SECONDS = 120
SKIP_BEFORE, SKIP_AFTER = 15, 25
MIN_READINGS = 2
# How long before a tracker says so the thing can have come on, or gone off: most integrations wait three
# to five minutes before they call something away
TRACKER_ON_LAG, TRACKER_OFF_LAG = 60, 360
# A light dimmed below this says too little about its power at full brightness
MIN_LEVEL = 0.25

# What it takes to suggest a device
MIN_MOMENTS = 8
MIN_EACH_WAY = 3
MIN_WATTS = 10
MIN_CERTAINTY = 4.0  # the draw against the error of its median
MIN_AGREE = 0.8  # the share of the steps in the right direction
# A power sensor may tell of a step this long before or after the inverter does
SENSOR_LAG = 25
MIN_LAG_STEP = 30
# From here on a draw is known well enough to be taken out of a shared moment
MIN_KNOWN = 5
# Switched together this often: one group
TOGETHER = 0.8
MIN_TOGETHER = 5
PASSES = 6


@dataclass
class Moment:
    ts: int
    changes: dict[str, int]  # entity: 1 switched on, -1 switched off
    delta: float  # W
    levels: dict[str, float] = field(default_factory=dict)  # dimmable lights: how bright (0 to 1), if known


@dataclass
class Learned:
    """What the moments say about one device, or one group of devices."""

    entities: tuple[str, ...]
    moments: int = 0
    watts: float | None = None
    margin: float | None = None  # +- W, about 95%
    reason: str = ""  # why it isn't suggested: few, small, varies
    full: bool = False  # watts is at full brightness, not at how bright it usually was
    steps: list[float] = field(default_factory=list, repr=False)

    @property
    def key(self) -> str:
        return ",".join(self.entities)


def is_tracker(entity: str) -> bool:
    return entity.startswith("device_tracker.")


def find_moments(
    changes: list[tuple[int, str, int]], times: list[int], watts: list[float], trackers: bool = False
) -> list[Moment]:
    """The usable moments. changes: (time, entity, 1 or -1); times and watts: the house's power.
    `trackers`: only the moments at which nothing but trackers changed, with their late reports left out."""
    clusters: list[list[tuple[int, str, int]]] = []
    for change in sorted(changes):
        if clusters and change[0] - clusters[-1][-1][0] <= GROUP_SECONDS:
            clusters[-1].append(change)
        else:
            clusters.append([change])
    out = []
    for i, cluster in enumerate(clusters):
        first, last = cluster[0][0], cluster[-1][0]
        skip = SKIP_BEFORE
        if trackers:
            if not all(is_tracker(entity) for _, entity, _ in cluster):
                continue
            skip += TRACKER_OFF_LAG if any(way < 0 for _, _, way in cluster) else TRACKER_ON_LAG
        start, end = first - skip - WINDOW_SECONDS, last + SKIP_AFTER + WINDOW_SECONDS
        if i:
            start = max(start, clusters[i - 1][-1][0] + SKIP_AFTER)
        if i + 1 < len(clusters):
            end = min(end, clusters[i + 1][0][0] - SKIP_BEFORE)
        before = watts[bisect_left(times, start) : bisect_right(times, first - skip)]
        after = watts[bisect_left(times, last + SKIP_AFTER) : bisect_right(times, end)]
        if len(before) < MIN_READINGS or len(after) < MIN_READINGS:
            continue
        net: dict[str, int] = {}
        for _, entity, way in cluster:
            net[entity] = net.get(entity, 0) + way
        net = {entity: 1 if way > 0 else -1 for entity, way in net.items() if way}
        if net:
            out.append(Moment(first, net, round(median(after) - median(before), 1)))
    return out


def find_groups(moments: list[Moment], fixed: list[tuple[str, ...]]) -> list[tuple[str, ...]]:
    """Every device by itself, or with the ones it is always switched together with. The groups in
    `fixed` (the ones the user decided about) stay as they are."""
    settled = {entity for group in fixed for entity in group}
    count: dict[str, int] = {}
    pairs: dict[tuple[str, str], int] = {}
    for m in moments:
        names = sorted(e for e in m.changes if e not in settled)
        for i, a in enumerate(names):
            count[a] = count.get(a, 0) + 1
            for b in names[i + 1 :]:
                if m.changes[a] == m.changes[b]:
                    pairs[a, b] = pairs.get((a, b), 0) + 1
    parent = {e: e for e in count}

    def root(e: str) -> str:
        while parent[e] != e:
            e = parent[e]
        return e

    for (a, b), n in pairs.items():
        if n >= MIN_TOGETHER and n >= TOGETHER * max(count[a], count[b]):
            parent[root(b)] = root(a)
    groups: dict[str, list[str]] = {}
    for e in sorted(count):
        groups.setdefault(root(e), []).append(e)
    return [*fixed, *(tuple(g) for g in groups.values())]


def _median(values: list[float], weights: list[float]) -> float:
    if len(set(weights)) == 1:
        return median(values)
    half, total = sum(weights) / 2, 0.0
    for value, weight in sorted(zip(values, weights, strict=True)):
        total += weight
        if total >= half:
            return value
    return max(values)


def _estimate(steps: list[float], weights: list[float]) -> tuple[float, float]:
    """The median of the steps and the standard error of it."""
    middle = _median(steps, weights)
    spread = 1.4826 * _median([abs(s - middle) for s in steps], weights)
    count = sum(weights) ** 2 / sum(w * w for w in weights)
    return middle, max(1.2533 * spread / count**0.5, 0.5)


def learn(
    moments: list[Moment],
    fixed: list[tuple[str, ...]] | None = None,
    given: dict[tuple[str, ...], float] | None = None,
    dimmable: set[str] | None = None,
) -> list[Learned]:
    """What each device, or group, draws. `given`: the power the user gave some of the fixed ones,
    which is taken as known for the others. `dimmable`: the lights that can be dimmed. With enough moments
    of known brightness such a light is learned at full brightness, from those moments only."""
    dimmable = dimmable or set()
    groups = find_groups(moments, fixed or [])
    group_of = {entity: i for i, group in enumerate(groups) for entity in group}
    # Per moment: which part of each group switched, and which way (half a group counts for half)
    parts: list[tuple[dict[int, float], float]] = []
    # The same with the brightness of the lights in it, for the groups of which that is known
    loads: list[dict[int, float]] = []
    for m in moments:
        share: dict[int, float] = {}
        load: dict[int, float] = {}
        unknown = set()
        for entity, way in m.changes.items():
            i = group_of[entity]
            share[i] = share.get(i, 0) + way / len(groups[i])
            if entity in dimmable and entity not in m.levels:
                unknown.add(i)
            load[i] = load.get(i, 0) + way * m.levels.get(entity, 1.0) / len(groups[i])
        parts.append(({i: s for i, s in share.items() if s}, m.delta))
        loads.append({i: s for i, s in load.items() if i not in unknown})
    mine: list[list[int]] = [[] for _ in groups]
    for n, (share, _) in enumerate(parts):
        for i in share:
            mine[i].append(n)

    sure = {i: given[g] for i, g in enumerate(groups) if given and g in given}

    def bright(i: int, n: int) -> bool:
        return abs(parts[n][0][i]) >= 0.5 and abs(loads[n].get(i, 0)) >= MIN_LEVEL

    # The groups with a dimmable light that are learned at full brightness
    full = set()
    for i, group in enumerate(groups):
        if dimmable.intersection(group):
            ways = [parts[n][0][i] > 0 for n in mine[i] if bright(i, n)]
            if i in sure or (len(ways) >= MIN_MOMENTS and MIN_EACH_WAY <= sum(ways) <= len(ways) - MIN_EACH_WAY):
                full.add(i)

    def load_of(i: int, n: int) -> float | None:
        """How much of the group's power switched at a moment, None when that isn't known."""
        if i not in full:
            return parts[n][0][i]
        return loads[n].get(i, parts[n][0][i] if i in sure else None)

    def steps_of(i: int, known: dict[int, float]) -> list[tuple[int, float, float]]:
        """(way, W, weight) of every moment that says something about this group."""
        out = []
        for n in mine[i]:
            share, delta = parts[n]
            load = load_of(i, n)
            if abs(share[i]) < 0.5 or load is None or (i in full and not bright(i, n)):
                continue
            others = {j: load_of(j, n) for j in share if j != i}
            if any(j not in known or part is None for j, part in others.items()):
                continue
            rest = delta - sum(part * known[j] for j, part in others.items())
            out.append((1 if share[i] > 0 else -1, rest / load, abs(load)))
        return out

    known = dict(sure)
    for _ in range(PASSES):
        found = dict(sure)
        for i in range(len(groups)):
            if i in sure:
                continue
            steps = steps_of(i, known)
            if len(steps) >= MIN_KNOWN:
                found[i] = max(_estimate([s for _, s, _ in steps], [w for _, _, w in steps])[0], 0.0)
        settled = found.keys() == known.keys() and all(abs(found[i] - known[i]) < 1 for i in found)
        known = found
        if settled:
            break

    out = []
    for i, group in enumerate(groups):
        steps = steps_of(i, known)
        result = Learned(tuple(group), moments=len(steps), steps=[s for _, s, _ in steps], full=i in full)
        out.append(result)
        on = [s for way, s, _ in steps if way > 0]
        off = [s for way, s, _ in steps if way < 0]
        if len(steps) < MIN_MOMENTS or min(len(on), len(off)) < MIN_EACH_WAY:
            result.reason = "few"
            continue
        watts, error = _estimate(result.steps, [w for _, _, w in steps])
        result.watts, result.margin = round(watts, 1), round(2 * error, 1)
        agree = sum(s > 0 for s in result.steps) / len(steps)
        if watts < MIN_WATTS:
            result.reason = "small"
        elif watts < MIN_CERTAINTY * error or agree < MIN_AGREE or abs(median(on) - median(off)) > 0.5 * watts:
            result.reason = "varies"
    return out


def share_out(
    readings: list[tuple[int, int, float, float]],
    devices: dict[str, list[tuple[int, float]]],
    measured: set[str],
) -> dict[str, tuple[float, float]]:
    """Share a day's energy out: {device: (Wh, seconds on)}, with "" for what is always on.

    readings: (from, to, W of the house, W already known, like the miners); devices: per device its
    power from each time on. The devices never get more than the house used: the learned ones, which
    are averages, give way to the measured ones."""
    totals = dict.fromkeys(devices, (0.0, 0.0))
    position = dict.fromkeys(devices, 0)
    left: list[tuple[int, float]] = []
    for start, end, house, other in readings:
        middle, seconds = (start + end) / 2, end - start
        now: dict[str, float] = {}
        for name, line in devices.items():
            i = position[name]
            while i < len(line) and line[i][0] <= middle:
                i += 1
            position[name] = i
            now[name] = line[i - 1][1] if i else 0.0
        room = max(house - other, 0.0)
        for names in (measured, now.keys() - measured):
            asked = sum(now[n] for n in names if n in now)
            factor = min(1.0, room / asked) if asked > 0 else 0.0
            for n in names:
                if now.get(n, 0) > 0:
                    wh, on = totals[n]
                    totals[n] = (wh + now[n] * factor * seconds / 3600, on + seconds)
            room -= asked * factor
        left.append((seconds, room))
    if left:
        # Always on: the level the rest of the house hardly ever goes under
        level = sorted(w for _, w in left)[len(left) // 20]
        totals[""] = (sum(min(w, level) * s for s, w in left) / 3600, float(sum(s for s, _ in left)))
    return totals


def power_line(changes: list[tuple[int, bool]], watts: float) -> list[tuple[int, float]]:
    """On and off as power."""
    return [(ts, watts if on else 0.0) for ts, on in changes]


def level_at(levels: list[tuple[int, float]], ts: int) -> float | None:
    """How bright a light was set at a moment, None before the first time that was noted."""
    i = bisect_right(levels, (ts, 2.0))
    return levels[i - 1][1] if i else None


def dimmed_line(
    changes: list[tuple[int, bool]], levels: list[tuple[int, float]], watts: float
) -> list[tuple[int, float]]:
    """On and off as power, by how bright the light was. Before its brightness was noted: as bright as
    it usually is."""
    usual = sum(level for _, level in levels) / len(levels) if levels else 1.0
    if not changes:
        return []
    out = []
    i, on = 0, False
    for ts in sorted({ts for ts, _ in changes} | {ts for ts, _ in levels if ts > changes[0][0]}):
        while i < len(changes) and changes[i][0] <= ts:
            on = changes[i][1]
            i += 1
        level = level_at(levels, ts)
        out.append((ts, watts * (usual if level is None else level) if on else 0.0))
    return out


def add_lines(lines: list[list[tuple[int, float]]]) -> list[tuple[int, float]]:
    """Several power lines as one."""
    if len(lines) == 1:
        return lines[0]
    level = [0.0] * len(lines)
    out: list[tuple[int, float]] = []
    for ts, i, w in sorted((ts, i, w) for i, line in enumerate(lines) for ts, w in line):
        level[i] = w
        if out and out[-1][0] == ts:
            out.pop()
        out.append((ts, sum(level)))
    return out


def subtract(times: list[int], watts: list[float], lines: list[list[tuple[int, float]]]) -> list[float]:
    """The house's power without the devices that are measured.

    A power sensor and the inverter don't tell of the same step at the same moment. Taking one from the other
    would then leave a spike as high as that step. Where it does, the value the sensor had shortly before or
    after is used instead, if the power goes on as it was with that one."""
    total = add_lines([line for line in lines if line]) if any(lines) else []
    out: list[float] = []
    starts = [ts for ts, _ in total]
    for n, (ts, w) in enumerate(zip(times, watts, strict=True)):
        i = bisect_right(starts, ts) - 1
        value = w - (total[i][1] if i >= 0 else 0.0)
        near = total[max(bisect_right(starts, ts - SENSOR_LAG) - 1, 0) : bisect_right(starts, ts + SENSOR_LAG)]
        if len(near) > 1 and n and ts - times[n - 1] <= WINDOW_SECONDS:
            sizes = [size for _, size in near]
            step = max(sizes) - min(sizes)
            if step >= MIN_LAG_STEP and abs(value - out[-1]) > step / 2:
                other = min((w - size for size in sizes), key=lambda v: abs(v - out[-1]))
                if abs(other - out[-1]) < step / 4:
                    value = other
        out.append(value)
    return out


def switched(states: list[tuple[int, bool | None]]) -> list[tuple[int, int]]:
    """When it was switched on (1) or off (-1). After a time without a known state the moment of a
    change isn't known, so that one doesn't count."""
    out = []
    for (_, was), (ts, on) in pairwise(states):
        if was is not None and on is not None and was != on:
            out.append((ts, 1 if on else -1))
    return out
