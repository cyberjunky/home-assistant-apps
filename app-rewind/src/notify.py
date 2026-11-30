"""Notifications: an event (with its picture) through a notify service of your choice, and
problems (disk almost full, a recording that never came, a low battery) also as a persistent
notification in Home Assistant, so they are seen even without a phone."""

import logging
import time
from pathlib import Path

from .ha_client import HAClientError, HAWebSocket

logger = logging.getLogger(__name__)

# The same problem is told at most this often
PROBLEM_REPEAT_S = 12 * 3600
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
        return "/media/local/" + path.relative_to("/media").as_posix()
    except ValueError:
        return None


class Notifier:
    def __init__(self, ws: HAWebSocket, settings):
        self.ws = ws
        self.settings = settings  # a callable returning the current Settings
        self._last_event: dict[str, float] = {}  # camera id -> when it was last told
        self._last_problem: dict[str, float] = {}
        self.last_error = ""

    def _service(self) -> tuple[str, str] | None:
        target = (self.settings().notify_service or "").strip()
        if not target:
            return None
        domain, _, service = target.partition(".")
        return (domain, service) if service else ("notify", domain)

    async def _send(self, title: str, message: str, data: dict | None = None) -> bool:
        target = self._service()
        if not target:
            return False
        domain, service = target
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

    def wants(self, kind: str, label: str | None) -> bool:
        s = self.settings()
        if kind == "ding":
            return s.notify_ding
        if label in ("human", "loitering"):
            return s.notify_person or s.notify_motion
        if label in ("package_delivery", "package_pickup"):
            return s.notify_package or s.notify_motion
        return s.notify_motion

    async def event(self, camera: str, camera_id: str, kind: str, label: str | None, picture: str | None) -> bool:
        """Tell about a ding or motion; picture is a path Home Assistant serves (a camera or image
        proxy, or a file under /media). Motion from one camera is told at most once per cooldown;
        a ding always."""
        if not self.wants(kind, label):
            return False
        now = time.time()
        cooldown = self.settings().notify_cooldown_min * 60
        if kind != "ding" and now - self._last_event.get(camera_id, 0) < cooldown:
            return False
        self._last_event[camera_id] = now
        data = {"tag": f"rewind-{camera_id}", "group": "rewind", "url": "/app/app-rewind"}
        if picture:
            data["image"] = picture
        if kind == "ding":
            data.update({"priority": "high", "ttl": 0})
        return await self._send(camera, describe(kind, label), data)

    async def saved(self, camera: str, camera_id: str, kind: str, label: str | None, thumb: str | None) -> bool:
        if not self.settings().notify_saved:
            return False
        data = {"tag": f"rewind-clip-{camera_id}", "group": "rewind", "url": "/app/app-rewind"}
        if thumb:
            data["image"] = thumb
        return await self._send(camera, f"Clip saved: {describe(kind, label).lower()}", data)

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
