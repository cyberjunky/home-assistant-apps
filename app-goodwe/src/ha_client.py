"""Home Assistant and Supervisor REST API client."""

import asyncio
import json
import logging
import os
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import aiohttp

logger = logging.getLogger(__name__)

SUPERVISOR_URL = "http://supervisor"
CORE_API_URL = f"{SUPERVISOR_URL}/core/api"
WEBSOCKET_URL = f"{SUPERVISOR_URL}/core/websocket"


def _changed_at(state: dict) -> int:
    """When: Home Assistant leaves out the time of the last update when it is that of the last change."""
    return int(state.get("lu") or state.get("lc") or time.time())


def _history(text: str) -> dict[str, list[tuple[int, str]]]:
    out: dict[str, list[tuple[int, str]]] = {}
    for states in json.loads(text):
        # Only the first of each entity carries its id
        if states and states[0].get("entity_id"):
            out[states[0]["entity_id"]] = [
                (int(datetime.fromisoformat(s["last_changed"]).timestamp()), str(s.get("state"))) for s in states
            ]
    return out


class HAClientError(Exception):
    """Home Assistant API request failed (unreachable, auth or server error)."""


class HAClient:
    """Talks to Home Assistant Core (through the Supervisor proxy) and to the Supervisor itself."""

    def __init__(self):
        self._token = os.environ.get("SUPERVISOR_TOKEN", "")
        self._session: aiohttp.ClientSession | None = None

    @property
    def available(self) -> bool:
        """Whether the app runs under the Supervisor."""
        return bool(self._token)

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                headers={"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"},
                timeout=aiohttp.ClientTimeout(total=30),
            )
        return self._session

    async def _get(self, url: str) -> Any:
        """GET a JSON resource, raising HAClientError on anything but a 200 answer."""
        try:
            session = await self._get_session()
            async with session.get(url) as resp:
                if resp.status != 200:
                    # The Supervisor explains itself in a short JSON message
                    detail = (await resp.text())[:200].strip()
                    raise HAClientError(f"HTTP {resp.status} for {url}: {detail}")
                return await resp.json()
        except HAClientError:
            raise
        except Exception as e:
            raise HAClientError(f"{type(e).__name__}: {e}") from e

    async def get_home_location(self) -> tuple[float, float] | None:
        """Home Assistant's home coordinates (for the solar forecast), None when unavailable."""
        try:
            body = await self._get(f"{CORE_API_URL}/config")
            return float(body["latitude"]), float(body["longitude"])
        except (HAClientError, KeyError, TypeError, ValueError) as e:
            logger.info(f"Home location not available from Home Assistant ({e})")
            return None

    async def get_state(self, entity_id: str) -> dict:
        """One entity's state object ({"state": ..., "attributes": {...}}); raises HAClientError."""
        body = await self._get(f"{CORE_API_URL}/states/{entity_id}")
        if not isinstance(body, dict):
            raise HAClientError(f"Unexpected answer for {entity_id}")
        return body

    async def render_template(self, template: str) -> Any:
        """The JSON a template of Home Assistant gives; raises HAClientError."""
        try:
            session = await self._get_session()
            async with session.post(f"{CORE_API_URL}/template", json={"template": template}) as resp:
                text = await resp.text()
                if resp.status != 200:
                    raise HAClientError(f"HTTP {resp.status} for a template: {text[:200].strip()}")
                return json.loads(text)
        except HAClientError:
            raise
        except Exception as e:
            raise HAClientError(f"{type(e).__name__}: {e}") from e

    async def get_history(self, entities: list[str], start: int, end: int) -> dict[str, list[tuple[int, str]]]:
        """The recorded states of these entities as (time, state), with the one at `start` first; raises
        HAClientError."""
        times = [datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%dT%H:%M:%SZ") for ts in (start, end)]
        params = {
            "end_time": times[1],
            "filter_entity_id": ",".join(entities),
            "minimal_response": "1",
            "no_attributes": "1",
            "significant_changes_only": "0",
        }
        try:
            session = await self._get_session()
            url = f"{CORE_API_URL}/history/period/{times[0]}"
            async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=120)) as resp:
                text = await resp.text()
                if resp.status != 200:
                    raise HAClientError(f"HTTP {resp.status} for the history: {text[:200].strip()}")
            return await asyncio.to_thread(_history, text)
        except HAClientError:
            raise
        except Exception as e:
            raise HAClientError(f"{type(e).__name__}: {e}") from e

    async def watch(self, entities: list[str], changed: Callable[[str, str, dict, int], None]) -> None:
        """Follow just these entities: changed(entity, state, attributes, time) for how each is now, and at
        every change. Goes on until the connection ends; raises HAClientError when that is by a fault."""
        states: dict[str, dict] = {}
        try:
            session = await self._get_session()
            async with session.ws_connect(WEBSOCKET_URL, heartbeat=30, max_msg_size=0) as ws:
                await ws.receive_json(timeout=10)  # auth_required
                await ws.send_json({"type": "auth", "access_token": self._token})
                if (await ws.receive_json(timeout=10)).get("type") != "auth_ok":
                    raise HAClientError("Home Assistant refused the connection")
                await ws.send_json({"id": 1, "type": "subscribe_entities", "entity_ids": entities})
                async for message in ws:
                    if message.type != aiohttp.WSMsgType.TEXT:
                        break
                    data = json.loads(message.data)
                    if data.get("type") == "result" and not data.get("success"):
                        raise HAClientError(str((data.get("error") or {}).get("message") or "not allowed"))
                    event = data.get("event") or {}
                    for entity, state in (event.get("a") or {}).items():
                        states[entity] = {"s": state.get("s"), "a": dict(state.get("a") or {})}
                        changed(entity, str(state.get("s")), states[entity]["a"], _changed_at(state))
                    for entity, change in (event.get("c") or {}).items():
                        state = states.setdefault(entity, {"s": None, "a": {}})
                        new = change.get("+") or {}
                        state["s"] = new.get("s", state["s"])
                        for name in (change.get("-") or {}).get("a") or []:
                            state["a"].pop(name, None)
                        state["a"].update(new.get("a") or {})
                        changed(entity, str(state["s"]), state["a"], _changed_at(new))
        except HAClientError:
            raise
        except Exception as e:
            raise HAClientError(f"{type(e).__name__}: {e}") from e

    async def call_service(self, domain: str, service: str, entity_id: str) -> None:
        """Call a service on one entity (switch.turn_on, ...); raises HAClientError."""
        url = f"{CORE_API_URL}/services/{domain}/{service}"
        try:
            session = await self._get_session()
            async with session.post(url, json={"entity_id": entity_id}) as resp:
                if resp.status != 200:
                    detail = (await resp.text())[:200].strip()
                    raise HAClientError(f"HTTP {resp.status} for {domain}.{service}: {detail}")
        except HAClientError:
            raise
        except Exception as e:
            raise HAClientError(f"{type(e).__name__}: {e}") from e

    async def get_mqtt_service(self) -> dict | None:
        """The broker of Home Assistant's MQTT service (Mosquitto broker app), None when there is none."""
        try:
            body = await self._get(f"{SUPERVISOR_URL}/services/mqtt")
        except HAClientError as e:
            # Usually: no app provides the MQTT service (Mosquitto not installed or not running)
            logger.debug(f"MQTT: Home Assistant has no MQTT broker to offer ({e})")
            return None
        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, dict) or not data.get("host"):
            logger.debug("MQTT: Home Assistant's MQTT service gave no broker address")
            return None
        return data

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None
