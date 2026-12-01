#!/usr/bin/env python3
"""A stand-in Supervisor + Home Assistant with two Ring cameras and an EZVIZ camera.

For development without Home Assistant (see DOCS.md, Development). Serves just enough of the
websocket API (auth, the device and entity registries, the states, state_changed events,
call_service, get_services, fire_event, enabling an entity) and the image proxy. Ring's cloud is
played too: a few seconds after an event the "Last recording" camera points at a clip.

    python3 tools/mock_ha.py                       # listens on 8125
    REWIND_SUPERVISOR_URL=http://127.0.0.1:8125 SUPERVISOR_TOKEN=mock-token REWIND_DEV=1 python3 -m src

Then GET /mock/ding, /mock/motion?label=human or /mock/garden to make something happen.
"""

import asyncio
import contextlib
import logging
import os
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

from aiohttp import WSMsgType, web

logger = logging.getLogger("mock_ha")
TOKEN = "mock-token"
PORT = int(os.environ.get("REWIND_MOCK_PORT", "8125"))
WORK = Path(os.environ.get("REWIND_MOCK_DIR", "/tmp/rewind-mock"))

DEVICES = [
    {"id": "dev-front", "name": "Front door", "model": "Battery Doorbell Pro", "manufacturer": "Ring"},
    {"id": "dev-drive", "name": "Driveway", "model": "Spotlight Cam Plus", "manufacturer": "Ring"},
    {"id": "dev-garden", "name": "Garden", "model": "BC1C", "manufacturer": "EZVIZ"},
]


def _entity(entity_id, platform, device, key=None, disabled=None):
    return {
        "entity_id": entity_id,
        "platform": platform,
        "device_id": device,
        "translation_key": key,
        "disabled_by": disabled,
    }


ENTITIES = [
    _entity("event.front_door_ding", "ring", "dev-front", "ding"),
    _entity("event.front_door_motion", "ring", "dev-front", "motion"),
    _entity("camera.front_door_live_view", "ring", "dev-front", "live_view"),
    _entity("camera.front_door_last_recording", "ring", "dev-front", "last_recording"),
    _entity("sensor.front_door_battery", "ring", "dev-front"),
    _entity("event.driveway_motion", "ring", "dev-drive", "motion"),
    _entity("camera.driveway_live_view", "ring", "dev-drive", "live_view"),
    # Disabled, as Home Assistant has it by default: the app offers to enable it
    _entity("camera.driveway_last_recording", "ring", "dev-drive", "last_recording", "integration"),
    _entity("binary_sensor.garden_motion", "ezviz", "dev-garden"),
    _entity("image.garden_last_motion_image", "ezviz", "dev-garden", "last_motion_image"),
    _entity("sensor.garden_last_alarm_type_name", "ezviz", "dev-garden", "last_alarm_type_name"),
    _entity("sensor.garden_battery", "ezviz", "dev-garden", "battery_level"),
    _entity("camera.garden", "ezviz", "dev-garden"),
]

# REWIND_MOCK_GARDEN=1: the same cameras as garden cameras (for screenshots made from a garden
# video): other names and no doorbell button
if os.environ.get("REWIND_MOCK_GARDEN"):
    for device, name in zip(DEVICES, ("Bird feeder", "Back yard", "Garden"), strict=True):
        device["name"] = name
    ENTITIES[:] = [e for e in ENTITIES if e["translation_key"] != "ding"]


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat()


class MockHA:
    def __init__(self):
        now = time.time()
        self.states = {
            "event.front_door_ding": {"state": iso(now - 7200), "attributes": {"event_type": "ring"}},
            "event.front_door_motion": {"state": iso(now - 3600), "attributes": {"event_type": "motion"}},
            "event.driveway_motion": {"state": iso(now - 3600), "attributes": {"event_type": "motion"}},
            "camera.front_door_live_view": {"state": "idle", "attributes": {}},
            "camera.front_door_last_recording": {
                "state": "idle",
                "attributes": {"video_url": None, "last_video_id": None},
            },
            "camera.driveway_live_view": {"state": "idle", "attributes": {}},
            "sensor.front_door_battery": {
                "state": "47",
                "attributes": {"device_class": "battery", "unit_of_measurement": "%"},
            },
            "binary_sensor.garden_motion": {"state": "off", "attributes": {"device_class": "motion"}},
            "image.garden_last_motion_image": {"state": iso(now - 5000), "attributes": {}},
            "sensor.garden_last_alarm_type_name": {"state": "Motion Detection", "attributes": {}},
            "sensor.garden_battery": {
                "state": "17",
                "attributes": {"device_class": "battery", "unit_of_measurement": "%"},
            },
        }
        self.clients: list[tuple[web.WebSocketResponse, dict[int, str]]] = []
        self.video_id = 900000
        self.port = PORT

    async def set_state(self, entity_id: str, state: str, **attributes) -> None:
        old = {"entity_id": entity_id, **self.states.get(entity_id, {"state": None, "attributes": {}})}
        new = {"entity_id": entity_id, "state": state, "attributes": {**old.get("attributes", {}), **attributes}}
        self.states[entity_id] = {"state": state, "attributes": new["attributes"]}
        await self._broadcast("state_changed", {"entity_id": entity_id, "old_state": old, "new_state": new})

    async def _broadcast(self, event_type: str, data: dict) -> None:
        for ws, subs in list(self.clients):
            for sub_id, kind in subs.items():
                if kind == event_type:
                    with contextlib.suppress(Exception):
                        await ws.send_json({"id": sub_id, "type": "event", "event": {"event_type": kind, "data": data}})

    async def _recording_later(self, camera: str) -> None:
        await asyncio.sleep(6)
        self.video_id += 1
        await self.set_state(
            f"camera.{camera}_last_recording", "idle",
            video_url=f"http://127.0.0.1:{self.port}/mock/clip.mp4?id={self.video_id}", last_video_id=self.video_id,
        )  # fmt: skip

    async def _websocket(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        await ws.send_json({"type": "auth_required", "ha_version": "2026.11.3"})
        auth = await ws.receive_json()
        if auth.get("access_token") != TOKEN:
            await ws.send_json({"type": "auth_invalid", "message": "Invalid access token"})
            await ws.close()
            return ws
        await ws.send_json({"type": "auth_ok", "ha_version": "2026.11.3"})
        subs: dict[int, str] = {}
        self.clients.append((ws, subs))
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                await self._handle(ws, subs, msg.json())
        finally:
            self.clients.remove((ws, subs))
        return ws

    async def _handle(self, ws, subs: dict, message: dict) -> None:
        kind, msg_id = message.get("type"), message.get("id")
        result = None
        if kind == "subscribe_events":
            subs[msg_id] = message.get("event_type")
        elif kind == "config/entity_registry/list":
            result = ENTITIES
        elif kind == "config/device_registry/list":
            result = DEVICES
        elif kind == "get_states":
            result = [{"entity_id": k, **v} for k, v in self.states.items()]
        elif kind == "get_services":
            result = {
                "notify": {"mobile_app_ron_phone": {}, "send_message": {}},
                "persistent_notification": {"create": {}},
                # The custom EZVIZ integration (home-assistant-ezviz)
                "ezviz": {"wake_device": {}, "save_clip": {}},
            }
        elif kind == "config/entity_registry/update":
            for entry in ENTITIES:
                if entry["entity_id"] == message.get("entity_id"):
                    entry["disabled_by"] = message.get("disabled_by")
            await self._broadcast(
                "entity_registry_updated", {"action": "update", "entity_id": message.get("entity_id")}
            )
        elif kind == "call_service" and message.get("domain") == "ezviz" and message.get("service") == "save_clip":
            # Like the camera: the recording comes through the relay after a while
            asyncio.get_running_loop().create_task(self._save_clip(ws, msg_id, message))
            return
        elif kind in ("call_service", "fire_event"):
            logger.info(
                f"{kind}: {message.get('domain', '')}.{message.get('service', message.get('event_type'))} {message.get('service_data') or message.get('event_data')}"
            )
        await ws.send_json({"id": msg_id, "type": "result", "success": True, "result": result})

    async def _save_clip(self, ws, msg_id: int, message: dict) -> None:
        """ezviz.save_clip: a 4K HEVC clip, as an EZVIZ camera records, written where asked."""
        target = Path(message["service_data"]["filename"])
        entity_id = message["target"]["entity_id"]
        await asyncio.sleep(3)
        target.parent.mkdir(parents=True, exist_ok=True)
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=3840x2160:rate=15", "-t", "6",
            "-c:v", "libx265", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-tag:v", "hvc1", str(target),
        )  # fmt: skip
        await proc.wait()
        logger.info(f"ezviz.save_clip: {target}")
        now = time.time()
        answer = {
            "file": str(target), "begin": iso(now - 20), "end": iso(now - 14), "duration": 6.0,
            "bytes": target.stat().st_size, "woken": False,
        }  # fmt: skip
        with contextlib.suppress(Exception):
            await ws.send_json(
                {
                    "id": msg_id,
                    "type": "result",
                    "success": True,
                    "result": {"context": {}, "response": {entity_id: answer}},
                }
            )

    # ---------- Making things happen ----------
    async def _ding(self, _request: web.Request) -> web.Response:
        await self.set_state("event.front_door_motion", iso(time.time()), event_type="human")
        await self.set_state("event.front_door_ding", iso(time.time()), event_type="ring")
        asyncio.get_running_loop().create_task(self._recording_later("front_door"))
        return web.Response(text="ding\n")

    async def _motion(self, request: web.Request) -> web.Response:
        camera = request.query.get("camera", "front_door")
        await self.set_state(
            f"event.{camera}_motion", iso(time.time()), event_type=request.query.get("label", "motion")
        )
        asyncio.get_running_loop().create_task(self._recording_later(camera))
        return web.Response(text="motion\n")

    async def _garden(self, _request: web.Request) -> web.Response:
        await self.set_state("sensor.garden_last_alarm_type_name", "Human Detection")
        await self.set_state("binary_sensor.garden_motion", "on")
        await asyncio.sleep(2)
        await self.set_state("image.garden_last_motion_image", iso(time.time()))
        await self.set_state("binary_sensor.garden_motion", "off")
        return web.Response(text="garden\n")

    async def _battery(self, request: web.Request) -> web.Response:
        await self.set_state(
            f"sensor.{request.query.get('camera', 'front_door')}_battery", request.query.get("level", "15")
        )
        return web.Response(text="battery\n")

    def _clip(self) -> Path:
        clip = WORK / "clip.mp4"
        if not clip.exists():
            WORK.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=15", "-t", "10",
                 "-pix_fmt", "yuv420p", str(clip)],
                check=True,
            )  # fmt: skip
        return clip

    async def _serve_clip(self, _request: web.Request) -> web.FileResponse:
        return web.FileResponse(self._clip())

    async def _image(self, _request: web.Request) -> web.Response:
        still = WORK / "still.jpg"
        if not still.exists():
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-i", str(self._clip()), "-frames:v", "1", str(still)], check=True
            )
        return web.Response(body=still.read_bytes(), content_type="image/jpeg")

    def app(self) -> web.Application:
        app = web.Application()
        r = app.router
        r.add_get("/core/websocket", self._websocket)
        r.add_get("/core/api/image_proxy/{entity_id}", self._image)
        r.add_get("/core/api/camera_proxy/{entity_id}", self._image)
        r.add_get("/mock/ding", self._ding)
        r.add_get("/mock/motion", self._motion)
        r.add_get("/mock/garden", self._garden)
        r.add_get("/mock/battery", self._battery)
        r.add_get("/mock/clip.mp4", self._serve_clip)
        return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
    web.run_app(MockHA().app(), host="127.0.0.1", port=PORT)
