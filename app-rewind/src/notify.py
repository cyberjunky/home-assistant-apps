"""Notifications: an event (with its picture) through a notify service of your choice, and
problems (disk almost full, a recording that never came, a low battery) also as a persistent
notification in Home Assistant, so they are seen even without a phone.

The companion app takes a picture path and a link inside Home Assistant. Telegram takes neither:
it gets the file itself (the clip, else the picture; Home Assistant reads it from /media, which it
allows by default) and a button with Home Assistant's full https address. That goes through the
Telegram bot integration (telegram_bot) or the older telegram notify platform (notify.telegram*).
"""

import logging
import time
from pathlib import Path

from .ha_client import HAClientError, HAWebSocket

logger = logging.getLogger(__name__)

# The same problem is told at most this often
PROBLEM_REPEAT_S = 12 * 3600
# Telegram takes files up to 50 MB from a bot
TELEGRAM_MAX_BYTES = 49 * 1024 * 1024
# Home Assistant's media folder: its files are served, and readable for Telegram
MEDIA_ROOT = Path("/media")
# How long Home Assistant's address is remembered
ADDRESS_TTL_S = 600
LABELS = {
    "ding": "Someone rang the doorbell",
    "motion": "Motion",
    "human": "A person",
    "moving_vehicle": "A vehicle",
    "package_delivery": "A package was delivered",
    "package_pickup": "A package was picked up",
    "loitering": "Someone is loitering",
    "other_motion": "Motion",
    "recording": "New recording",
}


def describe(kind: str, label: str | None) -> str:
    if kind == "ding":
        # Whatever the camera saw as well, the doorbell is what matters
        return LABELS["ding"]
    return LABELS.get(label or "") or LABELS.get(kind, kind.capitalize())


def media_url(storage: Path, relative: str | None) -> str | None:
    """Where Home Assistant serves a file of the library, when it is under /media (the
    media browser's "local" folder); the companion app fetches it signed in."""
    if not relative:
        return None
    path = Path(storage) / relative
    try:
        return "/media/local/" + path.relative_to(MEDIA_ROOT).as_posix()
    except ValueError:
        return None


class Notifier:
    def __init__(self, ws: HAWebSocket, settings):
        self.ws = ws
        self.settings = settings  # a callable returning the current Settings
        self._last_event: dict[str, float] = {}  # camera id -> when it was last told
        self._last_problem: dict[str, float] = {}
        self.last_error = ""
        # The app's page inside Home Assistant (/app/<slug>), once the Supervisor told
        self.app_path: str | None = None
        self._address: tuple[float, str | None] = (0.0, None)

    def _service(self) -> tuple[str, str] | None:
        target = (self.settings().notify_service or "").strip()
        if not target:
            return None
        if target == "telegram_bot":
            return "telegram_bot", ""  # which send_ service depends on what is sent
        domain, _, service = target.partition(".")
        return (domain, service) if service else ("notify", domain)

    @property
    def telegram(self) -> str | None:
        """Which Telegram: "bot" (the Telegram bot integration), "notify" (the older notify platform) or None."""
        target = self._service()
        if not target:
            return None
        if target[0] == "telegram_bot":
            return "bot"
        return "notify" if target[0] == "notify" and "telegram" in target[1] else None

    async def address(self) -> str | None:
        """Home Assistant's https address from outside: its external URL, else Nabu Casa's remote
        address, else the internal URL. Telegram only makes a button of an https link."""
        when, known = self._address
        if when and time.monotonic() - when < ADDRESS_TTL_S:
            return known
        found = None
        try:
            config = await self.ws.call({"type": "get_config"}) or {}
            candidates = [config.get("external_url")]
            try:
                cloud = await self.ws.call({"type": "cloud/status"}) or {}
                if cloud.get("remote_enabled") and cloud.get("remote_domain"):
                    candidates.append(f"https://{cloud['remote_domain']}")
            except HAClientError:
                pass  # no Home Assistant Cloud
            candidates.append(config.get("internal_url"))
            found = next((str(url).rstrip("/") for url in candidates if str(url or "").startswith("https://")), None)
        except HAClientError as e:
            logger.debug(f"No address for Home Assistant: {e}")
        self._address = (time.monotonic(), found)
        return found

    def link(self, event_id: int | None = None) -> str | None:
        """Where a tap opens Rewind: the app's page, or straight at one event (the app panel hands
        the path after /app/<slug> to the page)."""
        if not self.app_path:
            return None
        return f"{self.app_path}/recorder/{event_id}" if event_id else self.app_path

    async def _send(
        self,
        title: str,
        message: str,
        data: dict | None = None,
        video: Path | None = None,
        picture: Path | None = None,
        link: str | None = None,
    ) -> bool:
        """Send a notification. data is for the companion app; video and picture are files under
        /media, which Telegram gets instead (the clip when it isn't too big, else the picture)."""
        target = self._service()
        if not target:
            return False
        domain, service = target
        telegram = self.telegram
        if telegram:
            domain, service, payload = await self._telegram(
                telegram, service, title, message, video, picture, link or self.link()
            )
        else:
            payload = {"title": title, "message": message}
            if data:
                payload["data"] = data
        try:
            await self.ws.call({"type": "call_service", "domain": domain, "service": service, "service_data": payload})
            self.last_error = ""
            return True
        except HAClientError as e:
            self.last_error = f"{domain}.{service}: {e}"
            logger.warning(f"Notification through {domain}.{service} failed: {e}")
            return False

    async def _telegram(
        self,
        how: str,
        service: str,
        title: str,
        message: str,
        video: Path | None,
        picture: Path | None,
        link: str | None,
    ) -> tuple[str, str, dict]:
        """The call for Telegram: the clip or picture as a file, the text as its caption, and an
        Open Rewind button when Home Assistant has an https address."""
        sending, file = "message", None
        if video and video.is_file() and video.stat().st_size <= TELEGRAM_MAX_BYTES:
            sending, file = "video", video
        elif picture and picture.is_file() and picture.stat().st_size <= TELEGRAM_MAX_BYTES:
            sending, file = "photo", picture
        address = await self.address()
        keyboard = [f"Open Rewind:{address}{link}"] if address and link else None
        text = f"{title}\n{message}"
        if how == "bot":
            payload: dict = {"message": message, "title": title} if not file else {"file": str(file), "caption": text}
            if keyboard:
                payload["inline_keyboard"] = keyboard
            return "telegram_bot", f"send_{sending}", payload
        # The older notify platform passes photo/video on to the bot's send_photo/send_video
        payload = {"title": title, "message": message}
        data: dict = {}
        if file:
            data[sending] = {"file": str(file), "caption": text}
        if keyboard:
            data["inline_keyboard"] = keyboard
        if data:
            payload["data"] = data
        return "notify", service, payload

    def wants(self, kind: str, label: str | None) -> bool:
        s = self.settings()
        if kind == "ding":
            return s.notify_ding
        if label in ("human", "loitering"):
            return s.notify_person or s.notify_motion
        if label in ("package_delivery", "package_pickup"):
            return s.notify_package or s.notify_motion
        return s.notify_motion

    def wants_event(self, camera_id: str, kind: str, label: str | None) -> bool:
        """Whether event() would send this now (so the picture for Telegram is only fetched then)."""
        if not self.wants(kind, label):
            return False
        cooldown = self.settings().notify_cooldown_min * 60
        return kind == "ding" or time.time() - self._last_event.get(camera_id, 0) >= cooldown

    async def event(
        self,
        camera: str,
        camera_id: str,
        kind: str,
        label: str | None,
        picture: str | None,
        picture_file: Path | None = None,
    ) -> bool:
        """Tell about a ding or motion; picture is a path Home Assistant serves (a camera or image
        proxy, or a file under /media), picture_file the same picture on disk for Telegram.
        Motion from one camera is told at most once per cooldown; a ding always."""
        if not self.wants(kind, label):
            return False
        now = time.time()
        cooldown = self.settings().notify_cooldown_min * 60
        if kind != "ding" and now - self._last_event.get(camera_id, 0) < cooldown:
            return False
        self._last_event[camera_id] = now
        data = self._phone_data(f"rewind-{camera_id}", self.link())
        if picture:
            data["image"] = picture
        if kind == "ding":
            data.update({"priority": "high", "ttl": 0})
        return await self._send(camera, describe(kind, label), data, picture=picture_file)

    def _phone_data(self, tag: str, link: str | None) -> dict:
        """For the companion app: one notification per tag, and a tap opens Rewind."""
        data = {"tag": tag, "group": "rewind"}
        if link:
            data["url"] = link
            data["clickAction"] = link  # Android
        return data

    async def saved(self, camera: str, camera_id: str, event: dict, storage: Path) -> bool:
        """The clip (or picture) of an event is in the library."""
        if not self.settings().notify_saved:
            return False
        link = self.link(event.get("id"))
        data = self._phone_data(f"rewind-clip-{camera_id}", link)
        thumb = media_url(storage, event.get("thumb"))
        if thumb:
            data["image"] = thumb
        files = {}
        # Only files Home Assistant may read: under /media
        for key in ("video", "thumb"):
            if event.get(key) and media_url(storage, event[key]):
                files[key] = Path(storage) / event[key]
        what = describe(event.get("kind") or "motion", event.get("label")).lower()
        return await self._send(
            camera, f"Clip saved: {what}", data, video=files.get("video"), picture=files.get("thumb"), link=link
        )

    async def problem(self, key: str, title: str, message: str) -> bool:
        """A problem, told once per PROBLEM_REPEAT_S: in Home Assistant's notifications and, if
        set, through the notify service too."""
        now = time.time()
        if now - self._last_problem.get(key, 0) < PROBLEM_REPEAT_S:
            return False
        self._last_problem[key] = now
        logger.warning(f"{title}: {message}")
        if not self.settings().notify_problems:
            return False
        try:
            await self.ws.call(
                {
                    "type": "call_service",
                    "domain": "persistent_notification",
                    "service": "create",
                    "service_data": {
                        "title": f"Rewind: {title}",
                        "message": message,
                        "notification_id": "rewind_" + key.replace(":", "_"),
                    },
                }
            )
        except HAClientError as e:
            logger.warning(f"Could not create a notification in Home Assistant: {e}")
        await self._send(f"Rewind: {title}", message)
        return True

    def solved(self, key: str) -> None:
        """The problem is gone: it may be told again when it comes back."""
        self._last_problem.pop(key, None)

    async def test(self) -> bool:
        return await self._send("Rewind", "This is how Rewind's notifications look.")
