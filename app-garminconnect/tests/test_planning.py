"""The coming workouts: own ones and those of a training plan, with their steps."""

import time
from datetime import date, timedelta

from src.collector import Collector
from src.config import Config
from src.datasets import DATASET_BY_KEY
from src.planning import ScheduleReader, match_plan_workout


async def test_own_and_plan_workouts_with_steps(signed_in):
    own, plan = await ScheduleReader(signed_in).read(date.today())
    assert (own["title"], own["duration_s"], own["distance_m"], own["plan"]) == ("Intervals 6x800", 3300, 9800.0, False)
    warmup, repeat, cooldown = own["steps"]
    assert warmup["targets"] == [{"type": "heart.rate.zone", "values": [120.0, 140.0], "zone": None}]
    assert repeat["repeat"] == 6 and repeat["steps"][0]["targets"][0]["values"] == [3.8, 4.0]
    assert repeat["steps"][1]["targets"] == [] and cooldown["end"] == "lap.button"
    # The plan workout has another name there, and only its schedule knows the duration
    assert (plan["title"], plan["duration_s"], plan["plan"], len(plan["steps"])) == ("Threshold", 2400, True, 3)


def test_no_steps_when_in_doubt():
    item = {"date": "2026-01-01", "title": "Recovery", "trainingPlanId": 7}
    base = {"scheduleDate": "2026-01-01", "workoutName": "Base", "trainingPlanId": 7}
    assert match_plan_workout(item, [base], {"Recovery"}) == base
    # The calendar has Base on another day: the plan hasn't caught up with the change yet
    assert match_plan_workout(item, [base], {"Recovery", "Base"}) == {}
    assert match_plan_workout(item, [base, {**base, "workoutName": "Sprint"}], {"Recovery"}) == {}
    assert match_plan_workout(item, [{**base, "trainingPlanId": 8}], {"Recovery"}) == {}
    assert match_plan_workout(item, [{**base, "isRestDay": True}], {"Recovery"}) == {}


async def test_calendar_shows_without_details(signed_in, monkeypatch):
    from garminconnect import GarminConnectConnectionError

    def refuse(*_args):
        raise GarminConnectConnectionError("API Error 403")

    def offline(*_args):
        raise GarminConnectConnectionError("no route to host")

    monkeypatch.setattr(signed_in.api, "query_garmin_graphql", refuse)
    reader = ScheduleReader(signed_in)
    rows = await reader.read(date.today())
    assert [r["title"] for r in rows] == ["Intervals 6x800", "Threshold"] and rows[1]["steps"] == []
    assert reader.incomplete is False
    monkeypatch.setattr(signed_in.api, "get_workout_by_id", offline)
    reader = ScheduleReader(signed_in)
    assert len(await reader.read(date.today())) == 2 and reader.incomplete is True


async def test_snapshots_wait_for_their_turn(collector, monkeypatch):
    asked = []
    call = collector.account.call

    async def counted(method, *args):
        asked.append(method)
        return await call(method, *args)

    monkeypatch.setattr(collector.account, "call", counted)
    await collector.update()
    assert "get_gear_list" in asked
    asked.clear()
    await collector.update()
    assert "get_gear_list" not in asked and "get_daily_summaries" in asked
    # A part failed on the network: not kept waiting for hours
    collector._incomplete.add("records")
    await collector.update()
    assert "get_gear_list" in asked and not collector._incomplete
    collector.db.set_progress("records", last_fetch=int(time.time()) - 7 * 3600)
    assert collector._snapshot_due(DATASET_BY_KEY["records"])


async def test_connect_iq_and_strength_are_collected(db, signed_in, monkeypatch):
    from src import collector as collector_module
    from src import stats

    monkeypatch.setattr(collector_module, "PAUSE_BETWEEN_REQUESTS", 0)
    today = date.today()
    config = Config(start_date=(today - timedelta(days=80)).isoformat())
    config.datasets = {k: k in ("activities", "activity_details") for k in config.datasets}
    collector = Collector(config, db, signed_in)
    await collector.update()
    while await collector.history_turn():
        pass
    assert db.activities_without_connect_iq(1) == []
    ride = db.scalar("SELECT id FROM activities WHERE type = 'cycling' LIMIT 1")
    assert db.connect_iq(ride)[0]["field"] == "Work"
    lifts = {e["exercise"]: e for e in stats.strength(db, config.start_date, today.isoformat())}
    assert lifts["bench press"]["sets"] == 3 * lifts["bench press"]["days"]
    assert lifts["bench press"]["max_kg"] >= 40 and lifts["pull up"]["max_kg"] == 0
    # Details from before the app kept the sets per exercise give the same
    before = stats.strength(db, config.start_date, today.isoformat())
    db._db.execute("DELETE FROM events WHERE kind = 'exercise_sets'")
    assert await collector.collect_missing_sets(2) > 0
    assert stats.strength(db, config.start_date, today.isoformat()) == before
    assert await collector.collect_missing_sets() == 0
