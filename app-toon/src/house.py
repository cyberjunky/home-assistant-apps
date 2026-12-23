"""A small heat model of the house, fitted to what was measured, to work out what a changed schedule saves.

Two stores of heat, the rooms and the walls and floors, and a steady gift of free heat from sun, people and
appliances. Fitted by driving it with the heat the boiler really gave: the right values make it follow the
measured room temperature. A saving is then the difference between two runs, the real schedule and the
changed one, so that a lower temperature also counts in the hours the house stays cooler afterwards.
"""

import math
import random
from dataclasses import dataclass

STEP_MINUTES = 10
STEP = STEP_MINUTES / 60
# A model that is further off than this from the measured room temperature isn't used
MAX_ERROR = 0.35
STARTS = 4
TRIES = 500
# Heat loss kW/K, exchange between rooms and walls kW/K, heat stored in both kWh/K, free heat kW,
# hours the radiators lag behind, and how much warmer the rooms were than the walls at the start
LOWEST = (0.03, 0.05, 0.3, 1.0, 0.0, STEP, -1.0)
HIGHEST = (1.0, 6.0, 15.0, 150.0, 2.0, 2.0, 2.0)


@dataclass
class Measured:
    """One value per step: the room, outside, the temperature asked and the heat from the boiler in kW."""

    room: list[float]
    outside: list[float]
    asked: list[float]
    heat: list[float]


def follow(values: tuple, m: Measured) -> float:
    """How far the model is from the measured room temperature, as the root of the mean square, in °C."""
    loss, exchange, rooms, walls, free, lag, ahead = values
    room = m.room[0]
    wall, radiator, error = room - ahead, 0.0, 0.0
    a, b, share = STEP / rooms, STEP / walls, min(1.0, STEP / lag)
    for real, outside, heat in zip(m.room, m.outside, m.heat, strict=True):
        error += (room - real) ** 2
        radiator += (heat - radiator) * share
        flow = exchange * (wall - room)
        room += a * (radiator + free + flow - loss * (room - outside))
        wall -= b * flow
        if not -50 < room < 100:
            return math.inf
    return math.sqrt(error / len(m.room))


@dataclass
class House:
    values: tuple
    error: float
    measured: Measured

    @property
    def loss(self) -> float:
        return self.values[0]

    @property
    def free(self) -> float:
        return self.values[4]

    def heat_needed(self, asked: list[float]) -> float:
        """The heat in kWh for this schedule in the measured weather. The period is run three times and the
        last counts, so that heat left in the walls at the start or the end makes no difference."""
        loss, exchange, rooms, walls, free, _, ahead = self.values
        burning = sorted(heat for heat in self.measured.heat if heat > 0)
        most = max(4.0, burning[int(len(burning) * 0.98)]) if burning else 4.0
        room = self.measured.room[0]
        wall, total = room - ahead, 0.0
        for _ in range(3):
            total = 0.0
            for want, outside in zip(asked, self.measured.outside, strict=True):
                flow = exchange * (wall - room)
                without = room + STEP / rooms * (free + flow - loss * (room - outside))
                heat = min(most, max(0.0, (want - without) * rooms / STEP))
                room = without + STEP / rooms * heat
                wall -= STEP / walls * flow
                total += heat * STEP
        return total

    def saving(self, asked: list[float]) -> float:
        """The share of the heat that this schedule saves."""
        now = self.heat_needed(self.measured.asked)
        return 0.0 if now <= 0 else 1 - self.heat_needed(asked) / now


def fit_house(measured: Measured) -> House | None:
    """Search the values that make the model follow the measurements, from a few starting points."""
    best: tuple[float, tuple] = (math.inf, ())
    for start in range(STARTS):
        rnd = random.Random(start)
        values = (
            *(rnd.uniform(*r) for r in ((0.08, 0.35), (0.2, 2.0), (0.5, 5.0), (3.0, 40.0), (0.0, 1.0), (0.2, 1.0))),
            rnd.uniform(0.0, 1.0),
        )
        error, width = follow(values, measured), 0.3
        for _ in range(TRIES):
            tried = tuple(
                min(high, max(low, v * math.exp(rnd.gauss(0, width)) + (rnd.gauss(0, 0.05) if i in (4, 6) else 0)))
                for i, (v, low, high) in enumerate(zip(values, LOWEST, HIGHEST, strict=True))
            )
            result = follow(tried, measured)
            if result < error:
                values, error, width = tried, result, min(0.4, width * 1.3)
            else:
                width = max(0.02, width * 0.98)
        if error < best[0]:
            best = (error, values)
    if best[0] > MAX_ERROR:
        return None
    return House(best[1], best[0], measured)
