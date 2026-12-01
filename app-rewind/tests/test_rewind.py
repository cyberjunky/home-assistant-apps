"""Rewind: finding the cameras, the options, the library, and the recorder from trigger to saved clip."""

import asyncio
import shutil
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from aiohttp import web

from src import config as config_module
from src.config import Config, Settings, storage_path_error
from src.library import MISSED, SAVED, SNAPSHOT, WAITING, Library
from src.notify import Notifier, media_url
from src.recorder import Recorder, ezviz_label
from src.sources import find_cameras

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="needs ffmpeg")

DEVICES = [
    {"id": "d-front", "name": "Front door", "model": "Battery Doorbell Pro"},
    {"id": "d-garden", "name": "Hartsmannsdorf Tuin", "model": "BC1C"},
    {"id": "d-chime", "name": "Chime"},
]


def entity(entity_id, platform, device, key=None, disabled=None):
    return {
        "entity_id": entity_id,
        "platform": platform,
        "device_id": device,
        "translation_key": key,
        "disabled_by": disabled,
    }


ENTITIES = [
    entity("event.front_door_ding", "ring", "d-front", "ding"),
    entity("event.front_door_motion", "ring", "d-front", "motion"),
    entity("camera.front_door_live_view", "ring", "d-front", "live_view"),
    entity("camera.front_door_last_recording", "ring", "d-front", "last_recording"),
    entity("sensor.front_door_battery", "ring", "d-front", None),
    entity("binary_sensor.tuin_motion", "ezviz", "d-garden", None),
    entity("image.tuin_last_motion_image", "ezviz", "d-garden", "last_motion_image"),
    entity("sensor.tuin_last_alarm_type_name", "ezviz", "d-garden", "last_alarm_type_name"),
    entity("sensor.tuin_battery", "ezviz", "d-garden", "battery_level"),
    entity("camera.tuin", "ezviz", "d-garden"),
    entity("switch.chime_dnd", "ring", "d-chime", "dnd"),
    entity("light.kitchen", "hue", "d-kitchen", None),
]


def states(**extra):
    base = {
        "sensor.front_door_battery": {"state": "81", "attributes": {"device_class": "battery"}},
        "binary_sensor.tuin_motion": {"state": "off", "attributes": {"device_class": "motion"}},
        "sensor.tuin_battery": {"state": "55", "attributes": {"device_class": "battery"}},
        "camera.front_door_last_recording": {"state": "idle", "attributes": {}},
    }
    base.update(extra)
    return {k: {"entity_id": k, **v} for k, v in base.items()}


# ----------------------------------------------------------------------
# Finding the cameras
# ----------------------------------------------------------------------
def test_find_cameras():
    cameras = {c.id: c for c in find_cameras(ENTITIES, DEVICES, states())}
    assert set(cameras) == {"d-front", "d-garden"}  # the chime fires nothing
    front = cameras["d-front"]
    assert front.triggers == {"event.front_door_ding": "ding", "event.front_door_motion": "motion"}
    assert front.recording == "camera.front_door_last_recording" and front.clips
    assert front.live == "camera.front_door_live_view"
    assert front.battery == "sensor.front_door_battery"
    garden = cameras["d-garden"]
    assert garden.triggers == {"binary_sensor.tuin_motion": "motion"}
    assert garden.image == "image.tuin_last_motion_image" and not garden.clips
    assert garden.label_sensor == "sensor.tuin_last_alarm_type_name"


def test_disabled_last_recording_means_no_clips():
    entities = [dict(e) for e in ENTITIES]
    next(e for e in entities if e["translation_key"] == "last_recording")["disabled_by"] = "integration"
    front = next(c for c in find_cameras(entities, DEVICES, states()) if c.id == "d-front")
    assert front.recording_disabled and not front.clips


# ----------------------------------------------------------------------
# Options and settings
# ----------------------------------------------------------------------
def test_record_events_and_ignore(tmp_path):
    options = tmp_path / "options.json"
    options.write_text('{"record_events": ["ding", "human"], "ignore_cameras": ["Garage"]}')
    config = Config.from_options_file(options)
    assert config.records("ding", None)
    assert config.records("motion", "human")
    assert not config.records("motion", None)
    assert not config.records("motion", "other_motion")  # Ring's plain motion
    assert not config.records("motion", "package_delivery")
    assert config.ignores("garage ") and not config.ignores("Front door")
    options.write_text('{"record_events": ["fireworks"]}')
    with pytest.raises(ValueError):
        Config.from_options_file(options)


def test_storage_path(monkeypatch):
    monkeypatch.setattr(config_module, "STORAGE_ROOTS", (Path("/media"), Path("/share")))
    assert storage_path_error("/media/rewind") is None
    assert storage_path_error("/share/cams/front") is None
    assert storage_path_error("/media") is not None
    assert storage_path_error("/config/rewind") is not None
    assert storage_path_error("/media/../config") is not None
    assert storage_path_error("media/rewind") is not None


def test_settings_validation(tmp_path, monkeypatch):
    monkeypatch.setattr(config_module, "STORAGE_ROOTS", (tmp_path,))
    settings = Settings()
    settings.update(
        {"storage_path": str(tmp_path / "clips"), "keep_days": 7, "notify_service": "notify.mobile_app_pixel"}
    )
    assert settings.storage_path == str(tmp_path / "clips")
    with pytest.raises(ValueError):
        settings.update({"notify_service": "notify.x; rm -rf"})
    with pytest.raises(ValueError):
        settings.update({"keep_days": -1})
    settings.update({"cameras": {"d-front": {"enabled": False, "name": " Voordeur "}}})
    assert not settings.camera_enabled("d-front") and settings.cameras["d-front"]["name"] == "Voordeur"
    settings.save(tmp_path / "settings.json")
    assert Settings.load(tmp_path / "settings.json").cameras == settings.cameras


# ----------------------------------------------------------------------
# Library
# ----------------------------------------------------------------------
@pytest.fixture
def library(tmp_path):
    lib = Library(tmp_path / "rewind.db")
    yield lib
    lib.close()


def test_search_and_neighbours(library):
    now = int(time.time())
    a = library.add("d-front", "Front door", "ring", "ding", now - 300, SAVED)
    b = library.add("d-front", "Front door", "ring", "motion", now - 200, SAVED, "human")
    c = library.add("d-garden", "Garden", "ezviz", "motion", now - 100, SNAPSHOT)
    library.update(b, note="The postman")
    assert [e["id"] for e in library.search()] == [c, b, a]
    assert [e["id"] for e in library.search(kinds=["human"])] == [b]
    assert [e["id"] for e in library.search(text="postman")] == [b]
    assert [e["id"] for e in library.search(cameras=["d-front"], limit=1)] == [b]
    assert [e["id"] for e in library.search(before=b)] == [a]
    assert library.neighbours(b) == {"previous": a, "next": c}


def test_prune_keeps_starred_and_fits_size(library, tmp_path):
    storage = tmp_path / "media"
    now = int(time.time())
    ids = []
    for n in range(4):
        event_id = library.add("d-front", "Front door", "ring", "motion", now - (40 - n) * 86400, SAVED)
        clip = storage / f"clip{n}.mp4"
        clip.parent.mkdir(parents=True, exist_ok=True)
        clip.write_bytes(b"x" * 1000)
        library.update(event_id, video=clip.name, size=1000)
        ids.append(event_id)
    library.update(ids[0], starred=1)
    # 30 days: the four are older, all go but the starred one
    assert library.prune(storage, 30, 0, now) == 3
    assert [e["id"] for e in library.search()] == [ids[0]]
    assert not (storage / "clip1.mp4").exists() and (storage / "clip0.mp4").exists()
    # Size: new ones over the limit, oldest first
    for n in range(3):
        event_id = library.add("d-front", "Front door", "ring", "motion", now - (3 - n) * 3600, SAVED)
        library.update(event_id, size=1000)
    assert library.prune(storage, 0, 2500, now) == 2


def test_stats_and_battery(library):
    now = int(time.time())
    library.add("d-front", "Front door", "ring", "ding", now - 60, SAVED)
    library.add("d-front", "Front door", "ring", "motion", now - 50, SAVED, "human")
    library.add("d-front", "Front door", "ring", "motion", now - 40, SAVED, "other_motion")
    stats = library.stats(7, now)
    assert len(stats["days"]) == 7
    today = stats["days"][-1]
    assert today["ding"] == 1 and today["human"] == 1 and today["motion"] == 1
    assert {row["label"] for row in stats["labels"]} == {"ding", "human", "motion"}
    assert library.add_battery("d-front", now - 7200, 80)
    assert not library.add_battery("d-front", now - 3600, 80.2)  # no change worth a row
    assert library.add_battery("d-front", now - 60, 79)
    assert library.battery_history(now - 3600) == {"d-front": [[now - 3600, 80], [now - 60, 79]]}


# ----------------------------------------------------------------------
# The recorder, against a pretend Home Assistant
# ----------------------------------------------------------------------
class FakeWS:
    def __init__(self, entities=ENTITIES, the_states=None):
        self.entities = entities
        self.states = the_states or states()
        self.handlers: dict[str, list] = {}
        self.calls: list[dict] = []
        self.connected = True
        self.last_error = ""
        self.clip_service = True

    async def call(self, message, timeout=30):
        self.calls.append(message)
        kind = message["type"]
        if kind == "config/entity_registry/list":
            return self.entities
        if kind == "config/device_registry/list":
            return DEVICES
        if kind == "get_states":
            return list(self.states.values())
        if kind == "get_services":
            return {"notify": {"phone": {}}, "ezviz": {"save_clip": {}} if self.clip_service else {}}
        if kind == "call_service" and message["domain"] == "ezviz":
            # The custom EZVIZ integration: the camera's own clip, 4K HEVC in reality
            target = message["service_data"]["filename"]
            Path(target).parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=10", "-t", "2",
                 "-c:v", "libx265", "-preset", "ultrafast", "-pix_fmt", "yuv420p", target],
                check=True,
            )  # fmt: skip
            return {"response": {message["target"]["entity_id"]: {"file": target, "begin": "b", "end": "e"}}}
        return None

    async def subscribe_events(self, event_type, handler):
        self.handlers.setdefault(event_type, []).append(handler)

    def change(self, entity_id, state, attributes=None):
        old = self.states.get(entity_id)
        new = {"entity_id": entity_id, "state": state, "attributes": attributes or (old or {}).get("attributes", {})}
        self.states[entity_id] = new
        for handler in self.handlers.get("state_changed", []):
            handler({"data": {"entity_id": entity_id, "old_state": old, "new_state": new}})

    def services(self, domain=None):
        return [c for c in self.calls if c["type"] == "call_service" and (domain is None or c["domain"] == domain)]


class FakeClient:
    async def get_bytes(self, path, timeout=20):
        return b"\xff\xd8 a jpeg", "image/jpeg"


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat()


async def settle(recorder):
    for _ in range(50):
        if not recorder._tasks:
            return
        await asyncio.gather(*list(recorder._tasks), return_exceptions=True)


@pytest.fixture
def make_recorder(library, tmp_path):
    def make(options=None, **settings_values):
        settings = Settings(storage_path=str(tmp_path / "media" / "rewind"), **settings_values)
        ws = FakeWS()
        notifier = Notifier(ws, lambda: settings)
        recorder = Recorder(ws, FakeClient(), library, lambda: settings, notifier, options or Config())
        return recorder, ws, settings

    return make


@pytest.fixture
async def clip_server(tmp_path):
    """A stand-in for Ring's cloud: serves one short clip."""
    clip = tmp_path / "ring.mp4"
    if HAS_FFMPEG:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=10", "-t", "3",
             "-pix_fmt", "yuv420p", str(clip)],
            check=True,
        )  # fmt: skip
    app = web.Application()

    async def serve(_request):
        return web.FileResponse(clip)

    app.router.add_get("/clip.mp4", serve)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}/clip.mp4"
    await runner.cleanup()


@needs_ffmpeg
async def test_ring_motion_then_ding_then_clip(make_recorder, library, clip_server):
    recorder, ws, settings = make_recorder(notify_service="notify.phone")
    await recorder.connected()
    now = time.time()
    ws.change("event.front_door_motion", iso(now), {"event_type": "human"})
    ws.change("event.front_door_ding", iso(now + 2), {"event_type": "ring"})
    await settle(recorder)
    [event] = library.search()
    assert event["status"] == WAITING and event["kind"] == "ding" and event["label"] == "human"
    # Told on the phone: the person, then the ding (a ding always comes through)
    messages = [c["service_data"]["message"] for c in ws.services("notify")]
    assert messages == ["A person", "Someone rang the doorbell"]
    assert ws.services("notify")[0]["service_data"]["data"]["image"] == "/api/camera_proxy/camera.front_door_live_view"

    ws.change("camera.front_door_last_recording", "idle", {"video_url": clip_server, "last_video_id": 4242})
    await settle(recorder)
    event = library.get(event["id"])
    assert event["status"] == SAVED and event["video_id"] == "4242"
    storage = Path(settings.storage_path)
    assert (storage / event["video"]).stat().st_size > 0
    assert (storage / event["thumb"]).exists() and (storage / event["sprite"]).exists()
    assert 2.5 < event["duration"] < 3.5
    assert event["video"].startswith("front-door/")
    fired = [c["event_type"] for c in ws.calls if c["type"] == "fire_event"]
    assert fired == ["rewind_event", "rewind_saved"]
    # The same recording again (the camera entity updates more often): nothing new
    ws.change("camera.front_door_last_recording", "recording", {"video_url": clip_server, "last_video_id": 4242})
    await settle(recorder)
    assert len(library.search()) == 1
    await recorder.close()


@needs_ffmpeg
async def test_left_out_motion_and_its_recording(make_recorder, library, clip_server):
    recorder, ws, _ = make_recorder(Config(record_events=("ding", "human")))
    await recorder.connected()
    ws.change("event.front_door_motion", iso(time.time()), {"event_type": "motion"})
    ws.change("camera.front_door_last_recording", "idle", {"video_url": clip_server, "last_video_id": 7})
    await settle(recorder)
    assert library.search() == []
    await recorder.close()


async def test_stale_event_and_ignored_camera(make_recorder, library):
    recorder, ws, _ = make_recorder(Config(ignore_cameras=("Hartsmannsdorf Tuin",)))
    await recorder.connected()
    # Back from unavailable with the time of an old event: not a new one
    ws.change("event.front_door_ding", "unavailable")
    ws.change("event.front_door_ding", iso(time.time() - 3600), {"event_type": "ring"})
    ws.change("binary_sensor.tuin_motion", "on")
    await settle(recorder)
    assert library.search() == []


async def test_ezviz_picture_and_label(make_recorder, library):
    recorder, ws, settings = make_recorder()
    await recorder.connected()
    ws.change("sensor.tuin_last_alarm_type_name", "Human Detection")
    ws.change("binary_sensor.tuin_motion", "on")
    ws.change("image.tuin_last_motion_image", iso(time.time()))
    await settle(recorder)
    [event] = library.search()
    assert event["status"] == SNAPSHOT and event["label"] == "human" and event["platform"] == "ezviz"
    assert (Path(settings.storage_path) / event["thumb"]).read_bytes().startswith(b"\xff\xd8")


async def test_missed_and_battery(make_recorder, library):
    recorder, ws, _ = make_recorder(battery_low=20)
    await recorder.connected()
    ws.change("event.front_door_ding", iso(time.time()), {"event_type": "ring"})
    await settle(recorder)
    await recorder.expire(int(time.time()) + 3600)
    [event] = library.search()
    assert event["status"] == MISSED and "Ring Protect" in event["error"]
    ws.change("sensor.front_door_battery", "18")
    await settle(recorder)
    assert any("battery" in p for p in recorder.problems.values())
    assert [c["service"] for c in ws.services("persistent_notification")] == ["create"]


def test_ezviz_label():
    assert ezviz_label("Human Detection") == "human"
    assert ezviz_label("Vehicle detected") == "moving_vehicle"
    assert ezviz_label("Motion Detection") is None
    assert ezviz_label("unknown") is None


def test_media_url():
    assert media_url(Path("/media/rewind"), "front/2026-11-30/a.jpg") == "/media/local/rewind/front/2026-11-30/a.jpg"
    assert media_url(Path("/share/rewind"), "a.jpg") is None


HAS_X265 = (
    HAS_FFMPEG
    and "libx265"
    in subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True, check=False).stdout
)


@pytest.mark.skipif(not HAS_X265, reason="needs ffmpeg with libx265")
async def test_ezviz_clip_for_a_person(make_recorder, library):
    """Clips set to "a person": the camera's HEVC clip is fetched, converted to H.264 and kept."""
    recorder, ws, settings = make_recorder()
    settings.update({"cameras": {"d-garden": {"clips": "person"}}})
    await recorder.connected()
    assert recorder.cameras["d-garden"].clip_service
    ws.change("sensor.tuin_last_alarm_type_name", "Human Detection")
    ws.change("binary_sensor.tuin_motion", "on")
    await settle(recorder)
    [event] = library.search()
    assert event["status"] == SAVED and event["video"].endswith(".mp4")
    storage = Path(settings.storage_path)
    video = storage / event["video"]
    original = video.with_name(video.stem + ".orig.mp4")
    assert original.exists() and (storage / event["thumb"]).exists()
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name,width",
         "-of", "csv=p=0", str(video)],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    assert probe.stdout.strip() == "h264,640"
    [call] = [c for c in ws.calls if c.get("domain") == "ezviz"]
    assert call["target"] == {"entity_id": "camera.tuin"} and call["return_response"]
    # Deleting the event takes the camera's own file too
    library.delete(event["id"], storage)
    assert not original.exists() and not video.exists()
    await recorder.close()


async def test_ezviz_clip_only_when_wanted(make_recorder, library):
    """Off by default, and "a person" leaves plain motion as a picture: no wake-up for it."""
    recorder, ws, settings = make_recorder()
    await recorder.connected()
    ws.change("binary_sensor.tuin_motion", "on")
    await settle(recorder)
    settings.update({"cameras": {"d-garden": {"clips": "person"}}})
    ws.change("binary_sensor.tuin_motion", "off")
    ws.change("sensor.tuin_last_alarm_type_name", "Motion Detection")
    ws.change("binary_sensor.tuin_motion", "on")
    await settle(recorder)
    assert not [c for c in ws.calls if c.get("domain") == "ezviz"]
    # Without the custom integration there is no clip service at all
    ws.clip_service = False
    await recorder.scan()
    assert not recorder.cameras["d-garden"].clip_service
