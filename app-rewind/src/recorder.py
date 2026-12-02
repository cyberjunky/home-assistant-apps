"""The recorder: watches the cameras' events in Home Assistant and keeps a clip or picture of each.

A ding or motion becomes an event straight away (status waiting). For a Ring camera with Ring
Protect the "Last recording" camera then gets a new `video_url`; that clip is downloaded and the
event saved. For an EZVIZ camera the "Last motion image" changes; that picture is kept. Whatever
doesn't come within the wait is marked missed. A recording that arrives without an event (Home
Assistant was restarting, say) is kept as its own event.
"""

import asyncio
import contextlib
import logging
import os
import re
import shutil
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import aiohttp

from . import media
from .config import Config, Settings
from .ha_client import HAClient, HAClientError, HAWebSocket
from .library import FAILED, MISSED, SAVED, SNAPSHOT, WAITING, Library, original_of
from .notify import Notifier, media_url
from .sources import Camera, find_cameras

logger = logging.getLogger(__name__)

# Triggers this close together from one camera are one event (a ding comes with motion)
MERGE_S = 30
# How long an event waits for its recording or picture
RECORDING_WAIT_S = 15 * 60
PICTURE_WAIT_S = 3 * 60
# A recording belongs to the event that came at most this long before it
MATCH_BEFORE_S = 10 * 60
HOUSEKEEPING_S = 3600
# An event entity whose time is older than this when it changes is coming back, not firing
STALE_EVENT_S = 120
# EZVIZ clips: the recording may begin before the alarm reached Home Assistant (it polls every
# 30 seconds); the integration waits for the recording to finish; the call includes the download
CLIP_EARLY_S = 45
CLIP_WAIT_S = 90
CLIP_CALL_TIMEOUT_S = 420
MIN_FREE_BYTES = 500 * 1024 * 1024
DOWNLOAD_TIMEOUT_S = 300
GONE = ("unavailable", "unknown", "", None)


def ezviz_label(text) -> str | None:
    """EZVIZ's alarm type name in the words Ring uses: a person, a vehicle, or plain motion (None)."""
    if text in GONE:
        return None
    text = str(text).lower()
    if any(word in text for word in ("human", "person", "people", "body", "face")):
        return "human"
    if any(word in text for word in ("vehicle", "car")):
        return "moving_vehicle"
    return None


def recorded_at(text: str | None) -> int | None:
    """A file's own creation time (ISO, from its tags) as unix seconds, when it has a sensible one."""
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    ts = int(moment.timestamp())
    # Some cameras write 1970 or 1904 when their clock was never set
    return ts if 946684800 <= ts <= time.time() + 86400 else None


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "camera"


class Recorder:
    def __init__(
        self,
        ws: HAWebSocket,
        client: HAClient,
        library: Library,
        settings: Callable[[], Settings],
        notifier: Notifier,
        config: Config | None = None,
    ):
        self.config = config or Config()
        self.ws = ws
        self.client = client
        self.library = library
        self.settings = settings
        self.notifier = notifier
        self.cameras: dict[str, Camera] = {}
        self._roles: dict[str, tuple[str, str]] = {}  # entity id -> (camera id, role)
        self.states: dict[str, dict] = {}
        self.problems: dict[str, str] = {}  # key -> text, shown in the app
        self.scanned_at: float | None = None
        self._tasks: set[asyncio.Task] = set()
        self._downloads: set[str] = set()  # video ids being fetched
        self._rescan: asyncio.TimerHandle | None = None
        self._web: aiohttp.ClientSession | None = None
        # camera id -> when its last trigger was left out (record_events), so its recording is too
        self._skipped: dict[str, int] = {}
        # EZVIZ clips: fetched one at a time per camera, each event once
        self._clip_locks: dict[str, asyncio.Lock] = {}
        self._clip_events: set[int] = set()
        self.clip_service = False

    # ------------------------------------------------------------------
    # Home Assistant
    # ------------------------------------------------------------------
    @property
    def storage(self) -> Path:
        return Path(self.settings().storage_path)

    async def connected(self) -> None:
        """After every (re)connect: find the cameras and follow their entities."""
        if self.notifier.app_path is None:
            slug_ = await self.client.app_slug()
            # Where a notification opens Rewind; without the Supervisor (development) nowhere
            self.notifier.app_path = f"/hassio/ingress/{slug_}" if slug_ else None
        await self.ws.subscribe_events("state_changed", self._on_state_changed)
        await self.ws.subscribe_events("entity_registry_updated", lambda _e: self._schedule_scan())
        await self.scan()
        # What came while the connection was down
        for camera in self.cameras.values():
            if camera.clips and self.watching(camera):
                self._check_recording(camera, self.states.get(camera.recording or ""), quiet=True)

    async def scan(self) -> None:
        entities = await self.ws.call({"type": "config/entity_registry/list"}, timeout=60)
        devices = await self.ws.call({"type": "config/device_registry/list"}, timeout=60)
        states = await self.ws.call({"type": "get_states"}, timeout=60)
        self.states = {s["entity_id"]: s for s in states or []}
        try:
            services = await self.ws.call({"type": "get_services"}, timeout=60)
        except HAClientError:
            services = {}
        # The custom EZVIZ integration's service that fetches a clip from the camera itself
        self.clip_service = "save_clip" in ((services or {}).get("ezviz") or {})
        cameras = find_cameras(entities or [], devices or [], self.states)
        for camera in cameras:
            camera.clip_service = camera.platform == "ezviz" and self.clip_service and bool(camera.live)
        self.cameras = {c.id: c for c in cameras}
        self._roles = {}
        for camera in cameras:
            for entity_id in camera.triggers:
                self._roles[entity_id] = (camera.id, "trigger")
            for role in ("recording", "image", "battery", "label_sensor"):
                entity_id = getattr(camera, role)
                if entity_id:
                    self._roles[entity_id] = (camera.id, role)
            if camera.battery:
                self._battery(camera, self.states.get(camera.battery))
        self.scanned_at = time.time()
        self._update_camera_problems()
        logger.info(
            "Cameras: "
            + (
                ", ".join(f"{c.name} ({c.platform}, {'clips' if c.clips else 'pictures'})" for c in cameras)
                or "none found"
            )
        )

    def _schedule_scan(self) -> None:
        if self._rescan:
            self._rescan.cancel()
        self._rescan = asyncio.get_running_loop().call_later(5, lambda: self._spawn(self.scan()))

    def _update_camera_problems(self) -> None:
        for key in [k for k in self.problems if k.startswith("recording_off:")]:
            del self.problems[key]
        for camera in self.cameras.values():
            if camera.platform == "ring" and camera.recording_disabled:
                self.problems[f"recording_off:{camera.id}"] = (
                    f"{camera.name}: the Last recording camera is disabled in Home Assistant, so no clips are saved."
                    " Enable it here under Settings, or in Home Assistant."
                )

    def watching(self, camera: Camera) -> bool:
        """Not switched off under Settings, nor named in the ignore_cameras option."""
        return self.settings().camera_enabled(camera.id) and not self.config.ignores(
            camera.name, self.camera_name(camera)
        )

    def camera_name(self, camera: Camera) -> str:
        return self.settings().cameras.get(camera.id, {}).get("name") or camera.name

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._done)

    def _done(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception():
            logger.error("Recorder task failed", exc_info=task.exception())

    def _on_state_changed(self, event: dict) -> None:
        data = event.get("data") or {}
        entity_id = data.get("entity_id")
        new = data.get("new_state")
        if entity_id:
            if new is None:
                self.states.pop(entity_id, None)
            else:
                self.states[entity_id] = new
        role = self._roles.get(entity_id or "")
        if not role or new is None:
            return
        camera = self.cameras.get(role[0])
        if camera is None or not self.watching(camera):
            return
        old = data.get("old_state") or {}
        if role[1] == "trigger":
            self._trigger(camera, entity_id, old, new)
        elif role[1] == "recording":
            self._check_recording(camera, new)
        elif role[1] == "image" and new.get("state") not in GONE and new.get("state") != old.get("state"):
            self._spawn(self._picture(camera))
        elif role[1] == "battery":
            self._battery(camera, new)

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------
    def _trigger(self, camera: Camera, entity_id: str, old: dict, new: dict) -> None:
        state = new.get("state")
        if state in GONE:
            return
        if entity_id.startswith("event."):
            # An event entity's state is the time of its last event: a new, recent time is a new
            # event. After a reload it comes back from unavailable with its old time: not new.
            if state == old.get("state"):
                return
            try:
                happened = datetime.fromisoformat(str(state)).timestamp()
            except ValueError:
                return
            if time.time() - happened > STALE_EVENT_S:
                return
            event_type = (new.get("attributes") or {}).get("event_type") or ""
            label = None if event_type in ("ring", "ding", "motion", "") else event_type
        else:
            if state != "on" or old.get("state") == "on":
                return
            label = None
        kind = camera.triggers[entity_id]
        if camera.label_sensor and not label:
            label = ezviz_label((self.states.get(camera.label_sensor) or {}).get("state"))
        if not self.config.records(kind, label):
            logger.debug(f"{camera.name}: {label or kind} left out (record_events)")
            self._skipped[camera.id] = int(time.time())
            return
        event_id = self.record_trigger(camera, kind, label, int(time.time()))
        if self.wants_clip(camera, label):
            self._spawn(self.fetch_clip(camera, event_id))

    def record_trigger(self, camera: Camera, kind: str, label: str | None, ts: int) -> int:
        """A ding or motion: a new event, or folded into the one that came just before."""
        for event in reversed(self.library.waiting(camera.id)):
            if ts - event["ts"] <= MERGE_S:
                fields = {}
                if kind == "ding" and event["kind"] != "ding":
                    fields["kind"] = "ding"
                if label and not event["label"]:
                    fields["label"] = label
                self.library.update(event["id"], **fields)
                if fields.get("kind") == "ding":
                    self._spawn(self._tell(camera, "ding", label or event["label"]))
                return event["id"]
        event_id = self.library.add(camera.id, self.camera_name(camera), camera.platform, kind, ts, WAITING, label)
        logger.info(f"{self.camera_name(camera)}: {label or kind}")
        self._spawn(self._tell(camera, kind, label))
        self._spawn(self._fire("rewind_event", camera, event_id))
        return event_id

    async def _tell(self, camera: Camera, kind: str, label: str | None) -> None:
        # The live picture for a doorbell; EZVIZ's last motion picture (it updates with the event)
        picture = None
        if camera.live and camera.platform == "ring":
            picture = f"/api/camera_proxy/{camera.live}"
        elif camera.image:
            picture = f"/api/image_proxy/{camera.image}"
        picture_file = None
        if picture and self.notifier.telegram and self.notifier.wants_event(camera.id, kind, label):
            picture_file = await self._notify_picture(camera, picture)
        await self.notifier.event(self.camera_name(camera), camera.id, kind, label, picture, picture_file)

    async def _notify_picture(self, camera: Camera, picture: str) -> Path | None:
        """The camera's picture as a file for Telegram, which can't fetch it from Home Assistant
        itself: under /media, where Home Assistant may read it. One per camera, overwritten."""
        if not media_url(self.storage, "picture.jpg"):
            return None
        target = self.storage / ".notify" / f"{slug(camera.name)}.jpg"
        try:
            body, _kind = await self.client.get_bytes(picture.removeprefix("/api"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
        except (HAClientError, OSError) as e:
            logger.debug(f"No picture for the notification: {e}")
            return None
        return target

    async def _fire(self, event_type: str, camera: Camera, event_id: int) -> None:
        """An event on Home Assistant's bus, for automations: rewind_event when something happens,
        rewind_saved when its clip or picture is in the library."""
        event = self.library.get(event_id)
        if not event:
            return
        storage = self.storage
        data = {
            "id": event_id,
            "camera": event["camera"],
            "device_id": camera.id,
            "kind": event["kind"],
            "label": event["label"],
            "status": event["status"],
        }
        if event["video"]:
            data["video"] = str(storage / event["video"])
            data["video_url"] = media_url(storage, event["video"])
        if event["thumb"]:
            data["picture"] = str(storage / event["thumb"])
            data["picture_url"] = media_url(storage, event["thumb"])
        with contextlib.suppress(HAClientError):
            await self.ws.call({"type": "fire_event", "event_type": event_type, "event_data": data})

    # ------------------------------------------------------------------
    # Ring: the recording
    # ------------------------------------------------------------------
    def _check_recording(self, camera: Camera, state: dict | None, quiet: bool = False) -> None:
        attrs = (state or {}).get("attributes") or {}
        url, video_id = attrs.get("video_url"), attrs.get("last_video_id")
        if not url or not video_id:
            return
        video_id = str(video_id)
        if video_id in self._downloads or self.library.by_video_id(camera.id, video_id):
            return
        if quiet and not self.library.waiting(camera.id):
            # At start-up: the last recording is from before, unless an event is waiting for it
            return
        self._spawn(self._download(camera, video_id, url))

    def _match(self, camera: Camera, now: int) -> dict | None:
        """The event a recording that arrives now belongs to: the newest still waiting."""
        candidates = [e for e in self.library.waiting(camera.id) if now - e["ts"] <= MATCH_BEFORE_S]
        return candidates[-1] if candidates else None

    def _target(self, camera: Camera, event: dict, suffix: str) -> Path:
        moment = datetime.fromtimestamp(event["ts"])
        folder = self.storage / slug(camera.name) / moment.strftime("%Y-%m-%d")
        what = "ding" if event["kind"] == "ding" else event["label"] or event["kind"]
        name = f"{moment.strftime('%H%M%S')}-{slug(what)}-{event['id']}{suffix}"
        return folder / name

    async def _download(self, camera: Camera, video_id: str, url: str) -> None:
        self._downloads.add(video_id)
        try:
            now = int(time.time())
            event = self._match(camera, now)
            if event is None:
                # A recording of an event that was left out on purpose, or one without an event
                # while plain motion isn't wanted: not kept
                skipped = self._skipped.get(camera.id, 0)
                if now - skipped <= MATCH_BEFORE_S or not self.config.records("motion", None):
                    logger.debug(f"{camera.name}: recording {video_id} left out")
                    return
                event_id = self.library.add(
                    camera.id, self.camera_name(camera), camera.platform, "recording", now, WAITING
                )
                event = self.library.get(event_id)
            self.library.update(event["id"], video_id=video_id)
            target = self._target(camera, event, ".mp4")
            try:
                if not self.has_room():
                    raise OSError("the disk is full")
                await self._fetch(url, target)
                info = await media.process(target)
            except (OSError, aiohttp.ClientError, TimeoutError) as e:
                self.library.update(event["id"], status=FAILED, error=f"Could not save the clip: {e}")
                await self.notifier.problem(
                    "save_failed", "A clip could not be saved", f"{self.camera_name(camera)}: {e}"
                )
                return
            self.notifier.solved("save_failed")
            self.library.update(
                event["id"],
                status=SAVED,
                video=self._relative(target),
                thumb=self._relative(info["thumb"]),
                sprite=self._relative(info["sprite"]),
                duration=info["duration"],
                size=info["size"],
                error=None,
            )
            logger.info(f"{self.camera_name(camera)}: clip saved ({target.name})")
            saved = self.library.get(event["id"]) or event
            await self.notifier.saved(self.camera_name(camera), camera.id, saved, self.storage)
            await self._fire("rewind_saved", camera, event["id"])
        finally:
            self._downloads.discard(video_id)

    async def _fetch(self, url: str, target: Path) -> None:
        """Download a clip from the camera's cloud. Never with Home Assistant's token: it's another host."""
        if self._web is None or self._web.closed:
            self._web = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=DOWNLOAD_TIMEOUT_S))
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_suffix(".part")
        try:
            async with self._web.get(url) as resp:
                resp.raise_for_status()
                with part.open("wb") as handle:
                    async for chunk in resp.content.iter_chunked(256 * 1024):
                        handle.write(chunk)
            part.replace(target)
        finally:
            part.unlink(missing_ok=True)

    def _relative(self, path: Path | None) -> str | None:
        return path.relative_to(self.storage).as_posix() if path else None

    async def grab_last(self, camera_id: str) -> str:
        """Save the camera's last recording now (Settings). Returns what happened."""
        camera = self.cameras.get(camera_id)
        if camera is None or not camera.recording:
            return "This camera has no recordings in Home Assistant"
        if camera.recording_disabled:
            return "Enable the Last recording camera first"
        attrs = (self.states.get(camera.recording) or {}).get("attributes") or {}
        if not attrs.get("video_url"):
            return "Ring offers no recording right now (is Ring Protect active?)"
        video_id = str(attrs.get("last_video_id"))
        if self.library.by_video_id(camera.id, video_id):
            return "The last recording is already in the library"
        await self._download(camera, video_id, attrs["video_url"])
        return "Saved"

    async def enable_recording(self, camera_id: str) -> None:
        """Enable Ring's Last recording camera in Home Assistant (it is disabled by default)."""
        camera = self.cameras.get(camera_id)
        if camera is None or not camera.recording:
            raise HAClientError("This camera has no Last recording camera")
        await self.ws.call(
            {"type": "config/entity_registry/update", "entity_id": camera.recording, "disabled_by": None}
        )
        # Home Assistant reloads the integration after about 30 seconds; the registry event rescans

    # ------------------------------------------------------------------
    # EZVIZ: the clip, from the camera itself
    # ------------------------------------------------------------------
    def wants_clip(self, camera: Camera, label: str | None) -> bool:
        """Whether to fetch this EZVIZ event's clip: the setting per camera, off by default,
        because a battery camera stays awake for the minute a clip takes."""
        if not camera.clip_service:
            return False
        choice = self.settings().camera_clips(camera.id)
        return choice == "all" or (choice == "person" and label in ("human", "loitering"))

    async def fetch_clip(self, camera: Camera, event_id: int) -> None:
        """Have the EZVIZ integration save the event's recording, convert it for the browser,
        and make the event a clip."""
        if event_id in self._clip_events:
            return
        self._clip_events.add(event_id)
        lock = self._clip_locks.setdefault(camera.id, asyncio.Lock())
        async with lock:
            event = self.library.get(event_id)
            if not event:
                return
            original = self._target(camera, event, ".orig.mp4")
            if not self.has_room():
                await self.notifier.problem("disk_full", "Disk full", f"No room for clips in {self.storage}")
                return
            since = datetime.fromtimestamp(event["ts"] - CLIP_EARLY_S, UTC).isoformat()
            try:
                answer = await self.ws.call(
                    {
                        "type": "call_service",
                        "domain": "ezviz",
                        "service": "save_clip",
                        "target": {"entity_id": camera.live},
                        "service_data": {"filename": str(original), "since": since, "wait": CLIP_WAIT_S},
                        "return_response": True,
                    },
                    timeout=CLIP_CALL_TIMEOUT_S,
                )
            except HAClientError as e:
                self.library.update(event_id, error=f"No clip from the camera: {e}")
                logger.warning(f"{self.camera_name(camera)}: no clip ({e})")
                return
            clip = ((answer or {}).get("response") or {}).get(camera.live) or {}
            if not original.exists():
                self.library.update(event_id, error="No clip from the camera: the file is not there")
                return
            await self._finish_clip(camera, event_id, original, clip)

    async def _finish_clip(self, camera: Camera, event_id: int, original: Path, clip: dict) -> None:
        settings = self.settings()
        video = original.with_name(original.name.replace(".orig.mp4", ".mp4"))
        # The camera's own file is 4K HEVC, which browsers mostly can't play: an H.264 copy
        converted = bool(settings.clip_width) and await media.transcode(original, video, settings.clip_width)
        if not converted:
            original.replace(video)
        elif not settings.keep_original:
            original.unlink(missing_ok=True)
        info = await media.process(video)
        extra = original.stat().st_size if original.exists() else 0
        self.library.update(
            event_id,
            status=SAVED,
            video=self._relative(video),
            thumb=self._relative(info["thumb"]),
            sprite=self._relative(info["sprite"]),
            duration=info["duration"],
            size=info["size"] + extra,
            video_id=str(clip.get("begin") or ""),
            error=None,
        )
        logger.info(f"{self.camera_name(camera)}: clip saved ({video.name})")
        saved = self.library.get(event_id) or {}
        await self.notifier.saved(self.camera_name(camera), camera.id, saved, self.storage)
        await self._fire("rewind_saved", camera, event_id)

    # ------------------------------------------------------------------
    # Uploads: a video from elsewhere (a phone, the camera's own app), kept with a camera
    # ------------------------------------------------------------------
    @property
    def upload_folder(self) -> Path:
        """Where an upload lands while it comes in: on the same disk as the clips."""
        return self.storage / ".uploads"

    async def add_upload(
        self,
        source: Path,
        camera_id: str,
        camera_name: str,
        platform: str,
        ts: int | None = None,
        label: str | None = None,
        note: str | None = None,
        starred: bool = True,
        modified: int | None = None,
    ) -> int:
        """Make an uploaded file an event of this camera: an MP4 the browser plays, with its
        thumbnail and preview. Without a time it is when the file says it was recorded, else the
        file's own date (modified). The file is moved or removed either way. Raises ValueError
        when it can't be used."""
        try:
            info = await media.probe(source)
            if info is None:
                raise ValueError("This is not a video Rewind can read")
            if ts is None:
                ts = recorded_at(info.get("created")) or modified or int(time.time())
            moment = datetime.fromtimestamp(ts)
            folder = self.storage / slug(camera_name) / moment.strftime("%Y-%m-%d")
            folder.mkdir(parents=True, exist_ok=True)
            video = folder / f"{moment.strftime('%H%M%S')}-upload-{os.urandom(3).hex()}.mp4"
            settings = self.settings()
            mp4 = "mp4" in info["format"] or "mov" in info["format"]
            # H.264 only needs a new box around it; anything else (HEVC from a 4K camera) is converted
            ready = info["codec"] == "h264" and await media.remux(source, video)
            if not ready and not await media.transcode(source, video, settings.clip_width or 1920):
                raise ValueError("Could not convert this video for the browser")
            original = Path(original_of(video.as_posix()))
            if not ready and settings.keep_original and mp4:
                source.replace(original)
        finally:
            source.unlink(missing_ok=True)
        clip = await media.process(video)
        extra = original.stat().st_size if original.exists() else 0
        event_id = self.library.add(camera_id, camera_name, platform, "upload", ts, SAVED, label or None)
        self.library.update(
            event_id,
            video=self._relative(video),
            thumb=self._relative(clip["thumb"]),
            sprite=self._relative(clip["sprite"]),
            duration=clip["duration"],
            size=clip["size"] + extra,
            starred=1 if starred else 0,
            note=note or None,
        )
        logger.info(f"{camera_name}: upload saved ({video.name})")
        return event_id

    # ------------------------------------------------------------------
    # EZVIZ: the picture
    # ------------------------------------------------------------------
    async def _picture(self, camera: Camera) -> None:
        waiting = [e for e in self.library.waiting(camera.id) if time.time() - e["ts"] <= PICTURE_WAIT_S]
        if not waiting or not camera.image:
            return
        event = waiting[-1]
        target = self._target(camera, event, ".jpg")
        try:
            body, _kind = await self.client.get_bytes(f"/image_proxy/{camera.image}")
            if not self.has_room():
                raise OSError("the disk is full")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
        except (HAClientError, OSError) as e:
            self.library.update(event["id"], status=FAILED, error=f"Could not save the picture: {e}")
            return
        self.library.update(event["id"], status=SNAPSHOT, thumb=self._relative(target), size=len(body), error=None)
        await self._fire("rewind_saved", camera, event["id"])

    # ------------------------------------------------------------------
    # Battery
    # ------------------------------------------------------------------
    def _battery(self, camera: Camera, state: dict | None) -> None:
        try:
            level = float((state or {}).get("state"))
        except (TypeError, ValueError):
            return
        if not 0 <= level <= 100:
            return
        self.library.add_battery(camera.id, int(time.time()), level)
        low = self.settings().battery_low
        key = f"battery:{camera.id}"
        if level <= low:
            self.problems[key] = f"{self.camera_name(camera)}: battery at {level:.0f}%"
            self._spawn(
                self.notifier.problem(
                    key, "Battery low", f"The battery of {self.camera_name(camera)} is at {level:.0f}%."
                )
            )
        elif level > low + 5:
            self.problems.pop(key, None)
            self.notifier.solved(key)

    # ------------------------------------------------------------------
    # Housekeeping
    # ------------------------------------------------------------------
    def has_room(self) -> bool:
        try:
            self.storage.mkdir(parents=True, exist_ok=True)
            return shutil.disk_usage(self.storage).free >= MIN_FREE_BYTES
        except OSError:
            return False

    def disk(self) -> dict | None:
        """The disk the clips are on: total, used and free bytes."""
        try:
            self.storage.mkdir(parents=True, exist_ok=True)
            usage = shutil.disk_usage(self.storage)
        except OSError as e:
            return {"error": str(e)}
        return {
            "total": usage.total,
            "used": usage.used,
            "free": usage.free,
            "writable": os.access(self.storage, os.W_OK),
        }

    async def expire(self, now: int | None = None) -> None:
        """Events that waited too long: missed."""
        now = int(now or time.time())
        for event in self.library.waiting():
            camera = self.cameras.get(event["camera_id"])
            wait = RECORDING_WAIT_S if camera is None or camera.clips else PICTURE_WAIT_S
            if now - event["ts"] < wait:
                continue
            if camera is not None and camera.platform == "ring" and not camera.clips:
                reason = "No clip: enable the Last recording camera (Settings)"
            elif camera is not None and camera.platform == "ring":
                reason = "No recording came from Ring (is Ring Protect active?)"
            else:
                reason = "No picture came from the camera"
            self.library.update(event["id"], status=MISSED, error=reason)

    async def housekeeping(self) -> None:
        s = self.settings()
        deleted = await asyncio.to_thread(self.library.prune, self.storage, s.keep_days, int(s.max_gb * 1024**3))
        if deleted:
            logger.info(f"Clean-up: {deleted} old events deleted")
        # What is left of uploads that broke off (the app stopped halfway)
        with contextlib.suppress(OSError):
            for part in self.upload_folder.glob("*.part"):
                if time.time() - part.stat().st_mtime > 86400:
                    part.unlink(missing_ok=True)
        disk = self.disk() or {}
        if disk.get("error") or not disk.get("writable", True):
            text = f"The folder {self.storage} can't be written: {disk.get('error') or 'no permission'}"
            self.problems["storage"] = text
            await self.notifier.problem("storage", "Storage folder not usable", text)
            return
        self.problems.pop("storage", None)
        if disk.get("total"):
            used = disk["used"] / disk["total"] * 100
            if used >= s.disk_warn_pct or disk["free"] < MIN_FREE_BYTES:
                text = f"The disk with {self.storage} is {used:.0f}% full ({disk['free'] / 1024**3:.1f} GB free)."
                self.problems["disk"] = text
                await self.notifier.problem("disk", "Disk almost full", text)
            else:
                self.problems.pop("disk", None)
                self.notifier.solved("disk")

    async def run(self) -> None:
        """Expire waiting events and clean up, until cancelled."""
        last_housekeeping = 0.0
        try:
            while True:
                await self.expire()
                if time.monotonic() - last_housekeeping >= HOUSEKEEPING_S:
                    last_housekeeping = time.monotonic()
                    try:
                        await self.housekeeping()
                    except Exception:
                        logger.exception("Clean-up failed")
                await asyncio.sleep(30)
        finally:
            await self.close()

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        if self._web and not self._web.closed:
            await self._web.close()
