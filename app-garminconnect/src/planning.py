"""The workouts on the Garmin calendar, with duration and steps for the coming week.

The calendar holds the workouts you scheduled yourself and those of a Garmin Coach or adaptive
training plan. Your own have a workoutId to read the steps with. Plan workouts don't: their steps
are found through the training plan's own schedule, as ha-garmin does.
"""

import logging
import re
from datetime import date, timedelta
from typing import Any

from .account import GarminAccount, NotSignedIn, RateLimited, is_refusal

logger = logging.getLogger(__name__)

ITEM_TYPES = ("workout", "fbtAdaptiveWorkout")
# Duration and steps are fetched this many days ahead: a request per workout
DETAIL_DAYS = 7
UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


def _key(value: Any, key: str) -> Any:
    return value.get(key) if isinstance(value, dict) else None


def _target(step: dict, kind: str, low: str, high: str, zone: str) -> dict | None:
    name = _key(step.get(kind), "workoutTargetTypeKey")
    if not name or name == "no.target":
        return None
    # Garmin fills in 0.0 where a value means nothing
    values = sorted(v for v in (step.get(low), step.get(high)) if isinstance(v, int | float) and v > 0)
    if not values and not step.get(zone):
        return None
    return {"type": name, "values": values, "zone": step.get(zone) or None}


def workout_step(step: dict) -> dict:
    """One step of a workout, or a repeat with the steps inside it."""
    inner = step.get("workoutSteps")
    if isinstance(inner, list):
        return {
            "repeat": step.get("numberOfIterations"),
            "steps": [workout_step(s) for s in inner if isinstance(s, dict)],
        }
    targets = (
        _target(step, "targetType", "targetValueOne", "targetValueTwo", "zoneNumber"),
        _target(
            step, "secondaryTargetType", "secondaryTargetValueOne", "secondaryTargetValueTwo", "secondaryZoneNumber"
        ),
    )
    return {
        "kind": _key(step.get("stepType"), "stepTypeKey") or "step",
        "end": _key(step.get("endCondition"), "conditionTypeKey"),
        "end_value": step.get("endConditionValue"),
        "targets": [t for t in targets if t],
        "note": step.get("description") or None,
    }


def workout_steps(workout: Any) -> list[dict]:
    segments = _key(workout, "workoutSegments") or []
    return [
        workout_step(step)
        for segment in segments
        if isinstance(segment, dict)
        for step in segment.get("workoutSteps") or []
        if isinstance(step, dict)
    ]


def match_plan_workout(item: dict, plan_workouts: list[dict], titles: set) -> dict:
    """The training plan's workout behind a calendar item, or {}.

    They share no id, so this goes by date, then plan, then name. Names can be in another language, so
    a single workout left over matches too, unless the calendar uses its name for another item: then
    the plan is behind on a change. Any doubt gives {}: no steps are better than the wrong steps.
    """
    candidates = [
        w for w in plan_workouts if str(w.get("scheduleDate") or "")[:10] == item.get("date") and not w.get("isRestDay")
    ]
    if plan_id := item.get("trainingPlanId"):
        candidates = [
            w
            for w in candidates
            if not (ids := {w.get("trainingPlanId"), w.get("fbtAdaptivePlanId")} - {None, 0}) or plan_id in ids
        ]
    named = [w for w in candidates if w.get("workoutName") == item.get("title")]
    if len(named) == 1:
        return named[0]
    if len(candidates) != 1 or candidates[0].get("workoutName") in titles:
        return {}
    return candidates[0]


def plan_workouts_of(answer: Any) -> list[dict]:
    plans = _key(_key(_key(answer, "data"), "trainingPlanScalar"), "trainingPlanWorkoutScheduleDTOS")
    return [
        workout
        for plan in (plans if isinstance(plans, list) else [])
        if isinstance(plan, dict)
        for workout in plan.get("workoutScheduleSummaries") or []
        if isinstance(workout, dict)
    ]


class ScheduleReader:
    """Reads the schedule once. `incomplete` tells whether a request failed that is worth repeating."""

    def __init__(self, account: GarminAccount):
        self.account = account
        self.incomplete = False

    async def _try(self, method: str, *args: Any) -> Any:
        """Details are an extra: when Garmin doesn't give them, the calendar still shows."""
        try:
            return await self.account.call(method, *args)
        except (RateLimited, NotSignedIn):
            raise
        except Exception as e:
            logger.debug(f"Planning: {method} failed: {e}")
            self.incomplete = self.incomplete or not is_refusal(e)
            return None

    async def read(self, today: date) -> list[dict] | None:
        """The scheduled workouts from today on, this month and the next. None when the calendar fails."""
        next_month = (today.replace(day=1) + timedelta(days=32)).replace(day=1)
        months = [await self._try("get_scheduled_workouts", m.year, m.month) for m in (today, next_month)]
        if all(month is None for month in months):
            return None
        # A month also holds the days around it, so an item can come twice
        found: dict[Any, dict] = {}
        for month in months:
            for item in _key(month, "calendarItems") or []:
                if (
                    isinstance(item, dict)
                    and item.get("itemType") in ITEM_TYPES
                    and str(item.get("date") or "") >= today.isoformat()
                ):
                    found[item.get("id") or (item["date"], item.get("title"))] = item
        items = sorted(found.values(), key=lambda i: i["date"])
        details = await self._details([i for i in items if i["date"] <= (today + timedelta(DETAIL_DAYS)).isoformat()])
        return [self._row(item, details.get(index, {})) for index, item in enumerate(items)]

    async def _details(self, items: list[dict]) -> dict[int, dict]:
        """Per item (they come first in the list) its duration, distance and steps."""
        result: dict[int, dict] = {}
        workouts: dict[int, Any] = {}
        plan: list[dict] = []
        titles = {i.get("title") for i in items}
        for index, item in enumerate(items):
            workout_id = item.get("workoutId")
            if isinstance(workout_id, int) and workout_id > 0:
                if workout_id not in workouts:
                    workouts[workout_id] = await self._try("get_workout_by_id", workout_id)
                result[index] = workouts[workout_id] or {}
                continue
            # One answer covers several days: only ask for a day that isn't in there yet
            if not any(str(w.get("scheduleDate") or "")[:10] == item["date"] for w in plan):
                query = (
                    f'query{{trainingPlanScalar(calendarDate:"{date.fromisoformat(item["date"]).isoformat()}", '
                    'lang:"en-US", firstDayOfWeek:"monday")}'
                )
                answer = await self._try("query_garmin_graphql", {"query": query})
                plan += [w for w in plan_workouts_of(answer) if w not in plan]
            match = match_plan_workout(item, plan, titles)
            uuid = match.get("workoutUuid")
            steps = None
            if isinstance(uuid, str) and UUID.fullmatch(uuid):
                steps = await self._try("connectapi", f"/workout-service/fbt-adaptive/{uuid}")
            # The workout's own estimates go first, the plan's fill in what it leaves out
            result[index] = {**match, **{k: v for k, v in (steps or {}).items() if v is not None}}
        return result

    @staticmethod
    def _row(item: dict, detail: dict) -> dict:
        return {
            "date": item["date"],
            "title": item.get("title") or detail.get("workoutName") or "Workout",
            "sport": item.get("sportTypeKey") or _key(detail.get("sportType"), "sportTypeKey"),
            "plan": bool(item.get("trainingPlanId") or item.get("atpPlanId")),
            "duration_s": detail.get("estimatedDurationInSecs"),
            "distance_m": detail.get("estimatedDistanceInMeters"),
            "steps": workout_steps(detail),
        }
