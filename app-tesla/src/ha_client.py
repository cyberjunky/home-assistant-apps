"""Home Assistant and Supervisor REST API client."""

import logging
import os
from typing import Any
from urllib.parse import quote, urlencode

import aiohttp

logger = logging.getLogger(__name__)

SUPERVISOR_URL = "http://supervisor"
CORE_API_URL = f"{SUPERVISOR_URL}/core/api"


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

    async def _post(self, url: str, body: dict) -> Any:
        """POST JSON, raising HAClientError on anything but a 200 or 201 answer."""
        try:
            session = await self._get_session()
            async with session.post(url, json=body) as resp:
                if resp.status not in (200, 201):
                    detail = (await resp.text())[:200].strip()
                    raise HAClientError(f"HTTP {resp.status}: {detail}" if detail else f"HTTP {resp.status}")
                return await resp.json(content_type=None)
        except HAClientError:
            raise
        except Exception as e:
            raise HAClientError(f"{type(e).__name__}: {e}") from e

    async def call_service(self, domain: str, service: str, data: dict) -> None:
        """Call a Home Assistant action, e.g. notify.mobile_app_phone."""
        await self._post(f"{CORE_API_URL}/services/{domain}/{service}", data)

    async def get_notify_services(self) -> list[str]:
        """Home Assistant's notify actions that take a title and message, e.g. notify.mobile_app_phone, sorted."""
        domains = await self._get(f"{CORE_API_URL}/services")
        for entry in domains if isinstance(domains, list) else []:
            if isinstance(entry, dict) and entry.get("domain") == "notify":
                services = entry.get("services")
                # send_message is for notify entities: it needs an entity_id, not a title and message
                return sorted(
                    f"notify.{name}"
                    for name in (services if isinstance(services, dict) else {})
                    if name != "send_message"
                )
        return []

    async def fire_event(self, event_type: str, data: dict) -> None:
        """Fire an event on Home Assistant's event bus, for automations."""
        await self._post(f"{CORE_API_URL}/events/{event_type}", data)

    async def get_state(self, entity_id: str) -> dict | None:
        """One entity's state and attributes, None when Home Assistant has no such entity."""
        try:
            return await self._get(f"{CORE_API_URL}/states/{entity_id}")
        except HAClientError as e:
            if str(e).startswith("HTTP 404"):
                return None
            raise

    async def get_history(self, entity_id: str, start: str, end: str) -> list[dict]:
        """The states one entity had between two moments (ISO 8601, UTC), as far back as the recorder has them."""
        query = urlencode({"filter_entity_id": entity_id, "end_time": end})
        answer = await self._get(f"{CORE_API_URL}/history/period/{quote(start)}?{query}&minimal_response&no_attributes")
        rows = answer[0] if isinstance(answer, list) and answer else []
        return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []

    async def get_hourly_statistics(self, entity_id: str, start: str, end: str) -> list[dict]:
        """One entity's long-term statistics per hour (start, end and mean or state)."""
        answer = await self._post(
            f"{CORE_API_URL}/services/recorder/get_statistics?return_response",
            {
                "start_time": start,
                "end_time": end,
                "statistic_ids": [entity_id],
                "period": "hour",
                "types": ["mean", "state"],
            },
        )
        response = answer.get("service_response") if isinstance(answer, dict) else None
        statistics = response.get("statistics") if isinstance(response, dict) else None
        rows = statistics.get(entity_id) if isinstance(statistics, dict) else None
        return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []

    async def get_price_sensors(self) -> list[str]:
        """The sensors with a price per kWh or MWh, to choose one from."""
        template = (
            "{{ states.sensor | selectattr('attributes.unit_of_measurement', 'defined')"
            " | selectattr('attributes.unit_of_measurement', 'search', '/ ?[kM]Wh$')"
            " | map(attribute='entity_id') | sort | list | to_json }}"
        )
        answer = await self._post(f"{CORE_API_URL}/template", {"template": template})
        return [str(entity) for entity in answer] if isinstance(answer, list) else []

    async def get_zones(self) -> list[dict]:
        """Home Assistant's zones (home, work, ...) as name, lat, lon and radius in metres."""
        states = await self._get(f"{CORE_API_URL}/states")
        zones = []
        for state in states:
            if not str(state.get("entity_id", "")).startswith("zone."):
                continue
            attributes = state.get("attributes") or {}
            if attributes.get("passive"):
                continue
            try:
                zones.append(
                    {
                        "name": attributes.get("friendly_name") or state["entity_id"].split(".", 1)[1],
                        "lat": float(attributes["latitude"]),
                        "lon": float(attributes["longitude"]),
                        "radius": float(attributes.get("radius") or 100),
                    }
                )
            except (KeyError, TypeError, ValueError):
                continue
        return zones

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

    async def get_map_tile(self, z: int, x: int, y: int) -> bytes:
        """An OpenStreetMap raster tile from Home Assistant's map_tiles proxy."""
        try:
            session = await self._get_session()
            async with session.get(f"{CORE_API_URL}/map_tiles/raster/{z}/{x}/{y}.png") as resp:
                status, body = resp.status, await resp.read()
        except Exception as e:
            raise HAClientError(f"{type(e).__name__}: {e}") from e
        if status != 200:
            raise HAClientError(f"HA API error {status} for map tile {z}/{x}/{y}")
        return body

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None
