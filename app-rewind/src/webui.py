"""The recorder's pages, served through Home Assistant's ingress.

Only Home Assistant's signed-in ingress proxy is answered: the clips are of your front door.
"""

import asyncio
import contextlib
import logging
import os
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from aiohttp import web

from .config import APP_VERSION, DATA_DIR, STORAGE_ROOTS, Config, Settings
from .donate import DonatePrompt
from .ha_client import HAClientError, HAWebSocket
from .library import Library, original_of
from .notify import Notifier
from .recorder import Recorder

logger = logging.getLogger(__name__)

WEB_DIR = Path(__file__).resolve().parent / "web"
# Home Assistant's ingress proxy
INGRESS_ADDRESS = "172.30.32.2"
FILE_KINDS = ("video", "thumb", "sprite", "original")
# Uploads: at most this big, and what an upload may say it shows
MAX_UPLOAD_BYTES = 8 * 1024**3
MAX_DELETE_IDS = 5000
UPLOAD_LABELS = ("human", "moving_vehicle", "package_delivery", "ding", "motion")
SETTINGS_FILE = DATA_DIR / "settings.json"


class WebUI:
    def __init__(
        self,
        port: int,
        config: Config,
        ws: HAWebSocket,
        library: Library,
        recorder: Recorder,
        notifier: Notifier,
        settings: Settings,
    ):
        self.port = port
        self.config = config
        self.ws = ws
        self.library = library
        self.recorder = recorder
        self.notifier = notifier
        self.settings = settings
        self.app = web.Application(middlewares=[self._ingress_only], client_max_size=256 * 1024)
        r = self.app.router
        r.add_get("/", self._index)
        r.add_get("/api/status", self._status)
        r.add_get("/api/events", self._events)
        r.add_get("/api/events/{id:\\d+}", self._event)
        r.add_post("/api/events/{id:\\d+}", self._change_event)
        r.add_delete("/api/events/{id:\\d+}", self._delete_event)
        r.add_post("/api/events/delete", self._delete_events)
        r.add_get("/api/stats", self._stats)
        r.add_get("/api/battery", self._battery)
        r.add_post("/api/settings", self._save_settings)
        r.add_get("/api/notify-services", self._notify_services)
        r.add_post("/api/notify-test", self._notify_test)
        r.add_post("/api/cameras/{id}/grab", self._grab)
        r.add_post("/api/cameras/{id}/enable-recording", self._enable_recording)
        r.add_post("/api/upload", self._upload)
        r.add_get("/files/{id:\\d+}/{kind}", self._file)
        DonatePrompt(DATA_DIR / "donate_prompt.json").add_routes(self.app)
        r.add_static("/static", WEB_DIR)

    async def start(self) -> None:
        runner = web.AppRunner(self.app, access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", self.port).start()
        logger.info(f"Rewind on port {self.port}")
        try:
            await asyncio.Event().wait()
        finally:
            await runner.cleanup()

    @web.middleware
    async def _ingress_only(self, request: web.Request, handler):
        # REWIND_DEV is only set for development, outside Home Assistant
        in_ha = os.environ.get("SUPERVISOR_TOKEN") and not os.environ.get("REWIND_DEV")
        if in_ha and request.remote != INGRESS_ADDRESS:
            return web.Response(status=403, text="Open Rewind from the Home Assistant sidebar")
        sending = request.content_type
        if request.path == "/api/upload" and sending == "multipart/form-data":
            pass  # a video, streamed to disk
        elif request.method == "DELETE" and not request.body_exists:
            pass  # no body, so no type (aiohttp then says application/octet-stream)
        elif request.method in ("POST", "DELETE") and sending != "application/json":
            return web.Response(status=415, text="Send JSON")
        return await handler(request)

    async def _index(self, _request: web.Request) -> web.Response:
        page = (WEB_DIR / "index.html").read_text().replace("__VERSION__", APP_VERSION)
        return web.Response(text=page, content_type="text/html", headers={"Cache-Control": "no-cache"})

    @staticmethod
    async def _body(request: web.Request) -> dict:
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise web.HTTPBadRequest(text="Send a JSON object")
        return body

    # ------------------------------------------------------------------
    # Status
    # ------------------------------------------------------------------
    async def _status(self, _request: web.Request) -> web.Response:
        summary = await asyncio.to_thread(self.library.camera_summary)
        cameras = []
        for camera in self.recorder.cameras.values():
            own = self.settings.cameras.get(camera.id, {})
            battery_state = self.recorder.states.get(camera.battery or "") or {}
            try:
                battery = float(battery_state.get("state"))
            except (TypeError, ValueError):
                battery = None
            cameras.append(
                {
                    **camera.as_dict(),
                    "name": own.get("name") or camera.name,
                    "ha_name": camera.name,
                    "enabled": self.recorder.watching(camera),
                    "switched_on": self.settings.camera_enabled(camera.id),
                    "ignored": self.config.ignores(camera.name, own.get("name") or ""),
                    "battery_level": battery,
                    "clips_choice": self.settings.camera_clips(camera.id),
                    "summary": summary.get(camera.id),
                }
            )
        # Cameras that have events but are gone from Home Assistant still show in the library
        known = {c["id"] for c in cameras}
        for camera_id, row in summary.items():
            if camera_id not in known and row.get("last"):
                cameras.append(
                    {"id": camera_id, "name": row["last"]["camera"], "platform": row["last"]["platform"],
                     "gone": True, "enabled": False, "summary": row, "triggers": {}, "clips": False}
                )  # fmt: skip
        return web.json_response(
            {
                "version": APP_VERSION,
                "library": self.library.version,
                "connected": self.ws.connected,
                "ha_error": self.ws.last_error,
                "cameras": cameras,
                "problems": list(self.recorder.problems.values()),
                "disk": await asyncio.to_thread(self.recorder.disk),
                "settings": asdict(self.settings),
                "storage_roots": [str(root) for root in STORAGE_ROOTS],
                "record_events": list(self.config.record_events),
                "clip_service": self.recorder.clip_service,
                "ignore_cameras": list(self.config.ignore_cameras),
                "notify_error": self.notifier.last_error,
                "now": int(time.time()),
            }
        )

    # ------------------------------------------------------------------
    # Library
    # ------------------------------------------------------------------
    async def _events(self, request: web.Request) -> web.Response:
        q = request.query

        def number(key: str) -> int | None:
            try:
                return int(q[key]) if q.get(key) else None
            except ValueError as e:
                raise web.HTTPBadRequest(text=f"{key} must be a number") from e

        events = await asyncio.to_thread(
            self.library.search,
            cameras=[c for c in q.get("cameras", "").split(",") if c],
            kinds=[k for k in q.get("kinds", "").split(",") if k],
            text=q.get("q", "")[:100],
            starred=q.get("starred") == "1",
            start=number("from"),
            end=number("to"),
            before=number("before"),
            limit=number("limit") or 60,
            with_clip=q.get("clips") == "1",
        )
        return web.json_response({"events": events})

    async def _event(self, request: web.Request) -> web.Response:
        event_id = int(request.match_info["id"])
        event = await asyncio.to_thread(self.library.get, event_id)
        if not event:
            raise web.HTTPNotFound(text="No such event")
        neighbours = await asyncio.to_thread(self.library.neighbours, event_id)
        original = event.get("video") and (self.recorder.storage / original_of(event["video"])).is_file()
        return web.json_response({"event": {**event, "original": bool(original)}, **neighbours})

    async def _change_event(self, request: web.Request) -> web.Response:
        event_id = int(request.match_info["id"])
        body = await self._body(request)
        fields = {}
        if "starred" in body:
            fields["starred"] = 1 if body["starred"] else 0
        if "note" in body:
            fields["note"] = str(body["note"] or "").strip()[:500] or None
        if not await asyncio.to_thread(self.library.get, event_id):
            raise web.HTTPNotFound(text="No such event")
        await asyncio.to_thread(self.library.update, event_id, **fields)
        return web.json_response({"event": await asyncio.to_thread(self.library.get, event_id)})

    async def _delete_event(self, request: web.Request) -> web.Response:
        event_id = int(request.match_info["id"])
        deleted = await asyncio.to_thread(self.library.delete, event_id, self.recorder.storage)
        return web.json_response({"deleted": deleted})

    async def _delete_events(self, request: web.Request) -> web.Response:
        """Several at once (the Library's selection): {"ids": [...]}, with their files."""
        ids = (await self._body(request)).get("ids")
        if not isinstance(ids, list) or not ids or len(ids) > MAX_DELETE_IDS:
            raise web.HTTPBadRequest(text=f"Send 1 to {MAX_DELETE_IDS} event ids")
        try:
            wanted = sorted({int(i) for i in ids})
        except (TypeError, ValueError) as e:
            raise web.HTTPBadRequest(text="Event ids are numbers") from e
        storage = self.recorder.storage

        def delete_all() -> int:
            return sum(self.library.delete(event_id, storage) for event_id in wanted)

        return web.json_response({"deleted": await asyncio.to_thread(delete_all)})

    async def _file(self, request: web.Request) -> web.StreamResponse:
        kind = request.match_info["kind"]
        if kind not in FILE_KINDS:
            raise web.HTTPNotFound()
        event = await asyncio.to_thread(self.library.get, int(request.match_info["id"]))
        name = original_of(event["video"]) if event and kind == "original" and event.get("video") else None
        name = name or (event.get(kind) if event and kind != "original" else None)
        if not name:
            raise web.HTTPNotFound(text="No such file")
        root = self.recorder.storage.resolve()
        path = (root / name).resolve()
        if root not in path.parents or not path.is_file():
            raise web.HTTPNotFound(text="The file is gone")
        headers = {"Cache-Control": "private, max-age=86400"}
        if request.query.get("download"):
            moment = datetime.fromtimestamp(event["ts"]).strftime("%Y-%m-%d %H.%M.%S")
            what = "ding" if event["kind"] == "ding" else event["label"] or event["kind"]
            extra = " original" if kind == "original" else ""
            name = f"{event['camera']} {moment} {what}{extra}{path.suffix}"
            safe = "".join(ch for ch in name if ch.isalnum() or ch in " -._")
            headers["Content-Disposition"] = f'attachment; filename="{safe}"'
        # FileResponse answers Range requests, so the player can jump through a clip
        return web.FileResponse(path, headers=headers)

    async def _stats(self, request: web.Request) -> web.Response:
        try:
            days = max(1, min(366, int(request.query.get("days", "30"))))
        except ValueError as e:
            raise web.HTTPBadRequest(text="days must be a number") from e
        return web.json_response(await asyncio.to_thread(self.library.stats, days))

    async def _battery(self, request: web.Request) -> web.Response:
        try:
            days = max(1, min(400, int(request.query.get("days", "30"))))
        except ValueError as e:
            raise web.HTTPBadRequest(text="days must be a number") from e
        start = int(time.time()) - days * 86400
        return web.json_response(
            {"start": start, "cameras": await asyncio.to_thread(self.library.battery_history, start)}
        )

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------
    async def _save_settings(self, request: web.Request) -> web.Response:
        body = await self._body(request)
        try:
            self.settings.update(body)
            await asyncio.to_thread(self.settings.save, SETTINGS_FILE)
        except (ValueError, TypeError) as e:
            return web.json_response({"error": str(e)}, status=400)
        except OSError as e:
            return web.json_response({"error": f"Could not save the settings: {e}"}, status=500)
        if "storage_path" in body:
            await self.recorder.housekeeping()
        return web.json_response({"settings": asdict(self.settings)})

    async def _notify_services(self, _request: web.Request) -> web.Response:
        try:
            services = await self.ws.call({"type": "get_services"})
        except HAClientError as e:
            return web.json_response({"services": [], "error": str(e)})
        names = sorted(f"notify.{name}" for name in (services or {}).get("notify", {}) if name != "send_message")
        # The Telegram bot integration: clips as a video, straight to the bot's chat
        if "send_video" in (services or {}).get("telegram_bot", {}):
            names.insert(0, "telegram_bot")
        return web.json_response({"services": names})

    async def _notify_test(self, _request: web.Request) -> web.Response:
        if not self.settings.notify_service:
            return web.json_response({"error": "Pick a notify service first"}, status=400)
        sent = await self.notifier.test()
        return web.json_response({"sent": sent, "error": self.notifier.last_error})

    # ------------------------------------------------------------------
    # Uploads
    # ------------------------------------------------------------------
    def _camera_for_upload(self, camera_id: str) -> tuple[str, str]:
        """The name and platform of a camera an upload is linked to: one Home Assistant has, or
        one that is only in the library any more."""
        camera = self.recorder.cameras.get(camera_id)
        if camera is not None:
            own = self.settings.cameras.get(camera.id, {})
            return own.get("name") or camera.name, camera.platform
        last = (self.library.camera_summary().get(camera_id) or {}).get("last")
        if last:
            return last["camera"], last["platform"]
        raise web.HTTPBadRequest(text="Pick one of the cameras")

    async def _upload(self, request: web.Request) -> web.Response:
        """A video file with the camera it belongs to: fields first, the file last."""
        try:
            reader = await request.multipart()
        except (AssertionError, ValueError) as e:
            raise web.HTTPBadRequest(text="Send the video as a form") from e
        fields: dict[str, str] = {}
        folder = self.recorder.upload_folder
        target = None
        try:
            async for part in reader:
                if part.name != "file":
                    fields[part.name or ""] = (await part.text())[:600]
                    continue
                await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
                target = folder / f"{os.urandom(6).hex()}.part"
                written, check_at = 0, 0
                with target.open("wb") as handle:
                    while chunk := await part.read_chunk(1024 * 1024):
                        written += len(chunk)
                        if written > MAX_UPLOAD_BYTES:
                            raise web.HTTPRequestEntityTooLarge(max_size=MAX_UPLOAD_BYTES, actual_size=written)
                        # Every 64 MB: is there still room on the disk?
                        if written >= check_at:
                            check_at = written + 64 * 1024 * 1024
                            if not await asyncio.to_thread(self.recorder.has_room):
                                raise web.HTTPInsufficientStorage(text=f"No room left in {self.recorder.storage}")
                        await asyncio.to_thread(handle.write, chunk)
                break
            if target is None or not target.stat().st_size:
                raise web.HTTPBadRequest(text="Pick a video file")
            name, platform = await asyncio.to_thread(self._camera_for_upload, fields.get("camera_id", ""))
            try:
                ts = int(fields["ts"]) if fields.get("ts") else None
                modified = int(fields["modified"]) if fields.get("modified") else None
            except ValueError as e:
                raise web.HTTPBadRequest(text="ts and modified must be numbers") from e
            if ts is not None and not 0 < ts <= time.time() + 86400:
                raise web.HTTPBadRequest(text="That date is in the future")
            if modified is not None and not 946684800 <= modified <= time.time() + 86400:
                modified = None
            label = fields.get("label") if fields.get("label") in UPLOAD_LABELS else None
            source, target = target, None  # add_upload removes it from here on
            event_id = await self.recorder.add_upload(
                source,
                fields["camera_id"],
                name,
                platform,
                ts=ts,
                label=label,
                note=fields.get("note", "").strip()[:500],
                starred=fields.get("starred", "1") == "1",
                modified=modified,
            )
        except ValueError as e:
            return web.json_response({"error": str(e)}, status=400)
        except web.HTTPException as e:
            return web.json_response({"error": e.text or e.reason}, status=e.status)
        finally:
            if target is not None:
                target.unlink(missing_ok=True)
        return web.json_response({"event": await asyncio.to_thread(self.library.get, event_id)})

    async def _grab(self, request: web.Request) -> web.Response:
        result = await self.recorder.grab_last(request.match_info["id"])
        return web.json_response({"result": result})

    async def _enable_recording(self, request: web.Request) -> web.Response:
        try:
            await self.recorder.enable_recording(request.match_info["id"])
        except HAClientError as e:
            return web.json_response({"error": str(e)}, status=400)
        with contextlib.suppress(Exception):
            await self.recorder.scan()
        return web.json_response(
            {"result": "Enabled. Home Assistant reloads the Ring integration in about 30 seconds."}
        )
