"""A stand-in Home Assistant for development: the Supervisor's Core proxy, a websocket that sends
mobile_app.share events, an AI Task entity that answers with a plausible sort, and the states API.
For the browser extension: Core's own websocket at /core/api/websocket with the ingress commands,
and ingress at /core/api/hassio_ingress/<token>/ in front of the app (MOCK_APP_PORT, default 18124),
which wants the session as its cookie, as the Supervisor does.

    python3 -m tools.mock_ha            # port 18123
    curl -X POST localhost:18123/mock/share -d '{"url": "https://example.com", "caller": "com.android.chrome"}'

MOCK_NO_AI=1 runs it without an AI Task entity.
"""

import datetime as dt
import json
import os
import re
import uuid

from aiohttp import ClientSession, WSMsgType, web

subscribers: list[tuple[web.WebSocketResponse, int]] = []
states: dict[str, dict] = {}
AI = not os.environ.get("MOCK_NO_AI")
DEVICE = "d3v1c3"
# A Local Calendar named MyBrain (MOCK_NO_CALENDAR=1: none)
CALENDAR = None if os.environ.get("MOCK_NO_CALENDAR") else "calendar.mybrain"
events: dict[str, dict] = {}
# Ingress: the app's slug, its address and the sessions handed out
SLUG = "a0d7b954_app-mybrain"
INGRESS_TOKEN = "Zm9vYmFyX2luZ3Jlc3M"
APP_PORT = int(os.environ.get("MOCK_APP_PORT", "18124"))
sessions: set[str] = set()


def supervisor_command(data: dict) -> dict:
    """The websocket commands the extension sends to upload files through ingress."""
    kind = data["type"]
    if kind == "supervisor/api" and data.get("endpoint") == "/addons":
        return {
            "success": True,
            "result": {
                "addons": [{"slug": "core_mosquitto", "name": "Mosquitto broker"}, {"slug": SLUG, "name": "MyBrain"}]
            },
        }
    if kind == "supervisor/ingress/info" and data.get("slug") == SLUG:
        return {
            "success": True,
            "result": {
                "name": "MyBrain",
                "slug": SLUG,
                "version": "0.1.10",
                "state": "started",
                "ingress_url": f"/api/hassio_ingress/{INGRESS_TOKEN}/",
            },
        }
    if kind == "supervisor/ingress/session" and data.get("slug") == SLUG:
        session = uuid.uuid4().hex
        sessions.add(session)
        return {"success": True, "result": {"session": session}}
    return {"success": False, "error": {"code": "unknown_error", "message": "not known to the mock"}}


def calendar_command(data: dict) -> dict:
    kind = data["type"]
    if data.get("entity_id") != CALENDAR:
        return {"success": False, "error": {"code": "not_found", "message": "Entity not found"}}
    if kind == "calendar/event/create":
        uid = uuid.uuid4().hex
        events[uid] = {"uid": uid, **data["event"]}
    elif kind == "calendar/event/update":
        if data["uid"] not in events:
            return {"success": False, "error": {"code": "failed", "message": "no such event"}}
        events[data["uid"]] = {"uid": data["uid"], **data["event"]}
    elif kind == "calendar/event/delete":
        events.pop(data["uid"], None)
    return {"success": True, "result": None}


def as_api(event: dict) -> dict:
    def when(value: str) -> dict:
        if len(value) == 10:
            return {"date": value}
        return {"dateTime": dt.datetime.fromisoformat(value).astimezone().isoformat()}

    return {
        "uid": event["uid"],
        "summary": event["summary"],
        "description": event.get("description", ""),
        "start": when(event["dtstart"]),
        "end": when(event["dtend"]),
    }


async def websocket(request: web.Request) -> web.WebSocketResponse:
    ws = web.WebSocketResponse()
    await ws.prepare(request)
    await ws.send_json({"type": "auth_required", "ha_version": "2026.11.3"})
    async for message in ws:
        if message.type != WSMsgType.TEXT:
            continue
        data = json.loads(message.data)
        if data.get("type") == "auth":
            await ws.send_json({"type": "auth_ok", "ha_version": "2026.11.3"})
        elif data.get("type") == "subscribe_events":
            subscribers.append((ws, data["id"]))
            await ws.send_json({"id": data["id"], "type": "result", "success": True, "result": None})
        elif str(data.get("type", "")).startswith("calendar/event/"):
            await ws.send_json({"id": data["id"], "type": "result", **calendar_command(data)})
        elif str(data.get("type", "")).startswith("supervisor/"):
            await ws.send_json({"id": data["id"], "type": "result", **supervisor_command(data)})
        else:
            await ws.send_json({"id": data.get("id"), "type": "result", "success": False, "error": {"code": "unknown"}})
    return ws


# Two people, as person entities linked to Home Assistant users
PEOPLE = {"u-ron": "Ron", "u-anne": "Anne"}


async def share(request: web.Request) -> web.Response:
    """A share from a phone; {"user": "u-anne", ...} shares as Anne (default Ron)."""
    data = await request.json()
    data.setdefault("device_id", DEVICE)
    user = data.pop("user", "u-ron")
    sent = 0
    for ws, sub_id in list(subscribers):
        if ws.closed:
            subscribers.remove((ws, sub_id))
            continue
        event = {"event_type": "mobile_app.share", "data": data, "context": {"id": "c", "user_id": user}}
        await ws.send_json({"id": sub_id, "type": "event", "event": event})
        sent += 1
    return web.json_response({"sent": sent})


async def get_states(request: web.Request) -> web.Response:
    listed = list(states.values())
    listed += [
        {"entity_id": f"person.{name.lower()}", "state": "home", "attributes": {"friendly_name": name, "user_id": uid}}
        for uid, name in PEOPLE.items()
    ]
    if AI:
        listed.append({"entity_id": "ai_task.mock_ai", "state": "unknown", "attributes": {"friendly_name": "Mock AI"}})
    return web.json_response(listed)


async def get_state(request: web.Request) -> web.Response:
    entity = request.match_info["entity"]
    if entity == CALENDAR:
        return web.json_response({"entity_id": entity, "state": "off", "attributes": {"friendly_name": "MyBrain"}})
    if entity in states:
        return web.json_response(states[entity])
    return web.json_response({"message": "Entity not found."}, status=404)


async def get_calendar(request: web.Request) -> web.Response:
    if request.match_info["entity"] != CALENDAR:
        return web.json_response({"message": "Entity not found"}, status=404)
    return web.json_response([as_api(e) for e in events.values()])


async def set_state(request: web.Request) -> web.Response:
    body = await request.json()
    entity = request.match_info["entity"]
    states[entity] = {"entity_id": entity, **body}
    return web.json_response(states[entity])


GUESSES = [
    (r"home assistant|esphome|zigbee|mqtt|hacs|ai task", "Home Assistant", ["home-assistant", "smart-home"]),
    (r"bitcoin|crypto|mining|bitaxe|freqtrade", "Crypto & Finance", ["bitcoin", "mining"]),
    (r"recipe|recept|pasta|soup|sourdough|risotto|bake|cook", "Recipes & Food", ["recipe", "cooking"]),
    (r"solar|heat pump|garden|diy|energy", "Home & DIY", ["energy", "solar"]),
    (r"python|linux|docker|github|proxmox|rust|server|raspberry|asyncio|self-host|selfhosted", "Tech", ["selfhosted"]),
    (r"lisbon|lofoten|travel|hotel|flight|camping|starship|mars", "Travel", ["travel"]),
    (r"marathon|running|fitness", "Health & Sport", ["running"]),
    (r"rick astley|video|music|movie", "Entertainment", ["music"]),
    (r"gift|mom|anne|birthday", "Personal", ["family"]),
]


async def generate_data(request: web.Request) -> web.Response:
    if not AI:
        return web.json_response({"message": "Service ai_task.generate_data not found"}, status=400)
    body = await request.json()
    text = body.get("instructions", "")
    title = re.search(r"^Title: (.*)$", text, re.MULTILINE)
    # What is known about the item, not the list of existing tags above it
    lower = text.split("Existing tags:", 1)[-1].split("\n", 1)[-1].lower()
    category, tags = "Other", ["misc"]
    # The title says the most; the rest only when the title says nothing
    for where in (title.group(1).lower() if title else "", lower):
        for pattern, cat, cat_tags in GUESSES:
            if re.search(pattern, where):
                category, tags = cat, cat_tags
                break
        if category != "Other":
            break
    purpose = "watch" if "youtube" in lower else "read"
    # A plausible summary: the first sentence of the page's description, else the note
    found = re.search(r"^(?:Description|Their own note): (.*)$", text, re.MULTILINE)
    summary = re.split(r"(?<=[.!?])\s", found.group(1).strip())[0][:220] if found else ""
    if not summary:
        summary = f"About {title.group(1)[:80]}." if title else "A note to self."
    return web.json_response(
        {
            "changed_states": [],
            "service_response": {
                "conversation_id": "x",
                "data": {
                    "category": category,
                    "tags": tags,
                    "purpose": purpose,
                    "priority": "normal",
                    "summary": summary,
                },
            },
        }
    )


async def render_template(request: web.Request) -> web.Response:
    """The two templates the app renders: the person entities, and one device's name."""
    template = (await request.json()).get("template", "")
    if "states.person" in template:
        return web.Response(text=json.dumps([[uid, name] for uid, name in PEOPLE.items()]))
    if "device_attr" in template:
        return web.Response(text="Pixel 9" if DEVICE in template else "")
    return web.json_response({"message": "template not known to the mock"}, status=400)


async def fire_event(request: web.Request) -> web.Response:
    """POST /api/events/<type>, as a long-lived token of Ron's would: the event carries his user."""
    data = await request.json()
    for ws, sub_id in list(subscribers):
        if not ws.closed:
            event = {
                "event_type": request.match_info["event_type"],
                "data": data,
                "context": {"id": "c", "user_id": "u-ron"},
            }
            await ws.send_json({"id": sub_id, "type": "event", "event": event})
    return web.json_response({"message": f"Event {request.match_info['event_type']} fired."})


async def api_root(request: web.Request) -> web.Response:
    """GET /api/: what the browser extension's connection test asks."""
    return web.json_response({"message": "API running."})


async def ingress(request: web.Request) -> web.StreamResponse:
    """Ingress in front of the app: only with a session cookie handed out above; the app hears who."""
    if request.match_info["token"] != INGRESS_TOKEN:
        raise web.HTTPNotFound()
    if request.cookies.get("ingress_session") not in sessions:
        raise web.HTTPUnauthorized()
    headers = {k: v for k, v in request.headers.items() if k.lower() in ("content-type", "x-mybrain-upload")}
    headers.update({"X-Remote-User-Id": "u-ron", "X-Remote-User-Name": "ron", "X-Remote-User-Display-Name": "Ron"})
    url = f"http://127.0.0.1:{APP_PORT}/{request.match_info['tail']}"
    async with (
        ClientSession() as session,
        session.request(
            request.method,
            url,
            params=request.query,
            headers=headers,
            data=request.content if request.can_read_body else None,
        ) as answer,
    ):
        body = await answer.read()
        return web.Response(body=body, status=answer.status, content_type=answer.content_type)


def make_app() -> web.Application:
    app = web.Application()
    app.router.add_get("/core/websocket", websocket)
    app.router.add_get("/core/api/websocket", websocket)
    app.router.add_route("*", "/core/api/hassio_ingress/{token}/{tail:.*}", ingress)
    app.router.add_post("/mock/share", share)
    app.router.add_get("/core/api/states", get_states)
    app.router.add_post("/core/api/template", render_template)
    app.router.add_get("/core/api/", api_root)
    app.router.add_post("/core/api/events/{event_type}", fire_event)
    app.router.add_get("/core/api/states/{entity}", get_state)
    app.router.add_post("/core/api/states/{entity}", set_state)
    app.router.add_get("/core/api/calendars/{entity}", get_calendar)
    app.router.add_post("/core/api/services/ai_task/generate_data", generate_data)
    return app


if __name__ == "__main__":
    web.run_app(make_app(), port=int(os.environ.get("MOCK_PORT", "18123")))
