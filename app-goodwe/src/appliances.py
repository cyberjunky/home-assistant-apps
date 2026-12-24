"""Appliances without a switch in Home Assistant, recognised in the power of the house.

The user marks a few runs in the graph. What they have in common, how far the power rises and falls and
how long it stays up, is the signature. A run is then a rise of that size with a fall of that size after
it, the power up in between, and a length like the marked ones. That suits what is simply on or off: a
kettle, an oven that heats, the compressor of a fridge. Something whose power goes up and down all through
its program has no such signature, and is refused.
"""

from bisect import bisect_left, bisect_right
from dataclasses import asdict, dataclass
from datetime import datetime
from statistics import fmean, median

PREFIX = "run:"  # what the key of such a device starts with
MIN_MARKS = 2
MAX_MARKS = 50
MIN_STEP = 30  # W; less disappears in the noise of the house
SIDE = 3  # readings on each side of a step, of which the median counts
MAX_SPAN = 480  # s: over a gap in the readings a step says nothing
SNAP = 120  # s: how far a mark may be off
LONGEST = 12 * 3600
SAME_RUN = 60  # s: two appliances that would start this close to each other are one run


@dataclass
class Signature:
    up: float  # W the power rises when it goes on
    down: float  # W it falls when it goes off
    watts: float  # W on average while it is on
    margin: float  # +- W
    tolerance: float  # how far a step may be off
    shortest: int  # s
    longest: int

    def as_dict(self) -> dict:
        return asdict(self)

    @property
    def reach(self) -> int:
        """How long after it started a run can still be going on."""
        return min(int(self.longest * 1.5) + 60, LONGEST)


def steps(times: list[int], watts: list[float]) -> list[float]:
    """Per reading how far the power steps up (or down) there, 0 near a gap."""
    out = [0.0] * len(times)
    for i in range(SIDE, len(times) - SIDE + 1):
        if times[i + SIDE - 1] - times[i - SIDE] <= MAX_SPAN:
            out[i] = median(watts[i : i + SIDE]) - median(watts[i - SIDE : i])
    return out


def _between(times: list[int], start: float, end: float) -> range:
    return range(bisect_left(times, start), bisect_right(times, end))


def _clock(ts: float) -> str:
    return f"{datetime.fromtimestamp(ts):%d-%m %H:%M}"


def learn_marks(times: list[int], watts: list[float], marks: list[tuple[int, int]]) -> Signature:
    """The signature of the marked runs; raises ValueError with what is wrong with them."""
    if len(marks) < MIN_MARKS:
        raise ValueError(f"Mark at least {MIN_MARKS} runs; more make it surer")
    if len(marks) > MAX_MARKS:
        raise ValueError(f"{MAX_MARKS} runs are enough")
    step = steps(times, watts)
    ups, downs, levels, lengths = [], [], [], []
    for a, b in sorted(marks):
        if not 0 < b - a <= LONGEST:
            raise ValueError(f"The run of {_clock(a)} is too long")
        snap = min(max(SNAP, (b - a) * 0.15), 600)
        middle = (a + b) / 2
        near_on, near_off = (
            _between(times, a - snap, min(a + snap, middle)),
            _between(times, max(b - snap, middle), b + snap),
        )
        if not near_on or not near_off:
            raise ValueError(f"There are no readings around {_clock(a)}")
        on, off = max(near_on, key=lambda i: step[i]), min(near_off, key=lambda i: step[i])
        if step[on] < MIN_STEP or step[off] > -MIN_STEP or off - on < SIDE:
            raise ValueError(
                f"At {_clock(a)} the power doesn't rise and fall by {MIN_STEP} W or more; zoom in and mark it from rise to fall"
            )
        base = (median(watts[on - SIDE : on]) + median(watts[off : off + SIDE])) / 2
        run = [w - base for w in watts[on:off]]
        level = median(run)
        if sum(abs(w - level) <= max(0.35 * level, 25) for w in run) < 0.75 * len(run):
            raise ValueError(
                f"The power goes up and down during the run of {_clock(a)}, so it can't be recognised. If it heats in"
                " turns, mark each stretch by itself"
            )
        ups.append(step[on])
        downs.append(-step[off])
        # The outermost readings may be from before it was fully on, or after it went off
        levels.append(fmean(run[1:-1] if len(run) > 4 else run))
        lengths.append(times[off] - times[on])
    up, down = median(ups), median(downs)
    for (a, _), rise, fall in zip(sorted(marks), ups, downs, strict=True):
        if abs(rise - up) > max(30, 0.25 * up) or abs(fall - down) > max(30, 0.25 * down):
            raise ValueError(f"The run of {_clock(a)} differs too much from the others ({rise:.0f} W, not {up:.0f} W)")
    spread = max(max(abs(u - up) for u in ups), max(abs(d - down) for d in downs))
    level = median(levels)
    return Signature(
        up=round(up, 1),
        down=round(down, 1),
        watts=round(level, 1),
        margin=round(max(5.0, *(abs(w - level) for w in levels)), 1),
        tolerance=round(max(25.0, 0.12 * max(up, down), 1.3 * spread), 1),
        shortest=min(lengths),
        longest=max(lengths),
    )


def _edges(step: list[float], size: float, tolerance: float) -> list[int]:
    """Where the power steps by about this much (negative: down), one place per step."""
    way = 1 if size > 0 else -1
    out: list[int] = []
    for i, w in enumerate(step):
        if abs(w - size) > tolerance or w * way <= 0:
            continue
        around = step[max(i - SIDE, 0) : i + SIDE + 1]
        # The flank of a bigger step isn't this one
        if max(v * way for v in around) > abs(size) + tolerance:
            continue
        if out and i - out[-1] < SIDE:
            if abs(w - size) < abs(step[out[-1]] - size):
                out[-1] = i
            continue
        out.append(i)
    return out


def find_runs(times: list[int], watts: list[float], sign: Signature) -> list[tuple[int, int | None, float]]:
    """The runs of an appliance as (on, off, how far its steps are off). Off is None for a run that is
    still going on at the end."""
    step = steps(times, watts)
    ups, downs = _edges(step, sign.up, sign.tolerance), _edges(step, -sign.down, sign.tolerance)
    shortest = max(sign.shortest * 0.5 - 30, 20)
    out: list[tuple[int, int | None, float]] = []
    free = 0
    for on in ups:
        if on < free:
            continue
        floor = median(watts[on - SIDE : on]) + 0.5 * sign.up
        # Up to where the power stays up
        low, end = 0, len(times)
        for i in range(on + 1, len(times)):
            if times[i] - times[i - 1] > MAX_SPAN / 2 or times[i] - times[on] > sign.reach:
                end = i
                break
            low = low + 1 if watts[i] < floor else 0
            if low >= SIDE:
                end = i - SIDE + 1
                break
        near = range(bisect_left(downs, on + 1), len(downs))
        off = next((downs[n] for n in near if times[downs[n]] - times[on] >= shortest), None)
        miss = abs(step[on] - sign.up)
        if off is not None and off <= end + 1:
            out.append((times[on], times[off], miss + abs(-step[off] - sign.down)))
            free = off
        elif end == len(times):
            out.append((times[on], None, miss * 2))
            free = end
    return out


def share_runs(found: dict[str, list[tuple[int, int | None, float]]]) -> dict[str, list[tuple[int, int | None]]]:
    """Give every run to one appliance: the one it looks like most."""
    out: dict[str, list[tuple[int, int | None]]] = {key: [] for key in found}
    taken: list[int] = []
    for _, key, on, off in sorted((miss, key, on, off or 0) for key, runs in found.items() for on, off, miss in runs):
        if any(abs(on - other) < SAME_RUN for other in taken):
            continue
        taken.append(on)
        out[key].append((on, off or None))
    return {key: sorted(runs) for key, runs in out.items()}


def run_line(runs: list[tuple[int, int | None]], watts: float) -> list[tuple[int, float]]:
    """The runs as power."""
    out: list[tuple[int, float]] = [(0, 0.0)]
    for on, off in runs:
        out.append((on, watts))
        if off:
            out.append((off, 0.0))
    return out
