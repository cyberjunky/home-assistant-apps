"""Home Assistant, reached through the Supervisor: the disk health sensor and the event when a disk gets worse.

Without a Supervisor token (development) nothing is sent. PROXMOX_SUPERVISOR_URL points at a stand-in.
"""

import logging
import os
from typing import Any

import aiohttp

logger = logging.getLogger(__name__)

SUPERVISOR_URL = os.environ.get("PROXMOX_SUPERVISOR_URL", "http://supervisor").rstrip("/")
TIMEOUT = aiohttp.ClientTimeout(total=20, connect=6)


class HomeAssistant:
    def __init__(self):
        self.token = os.environ.get("SUPERVISOR_TOKEN", "")
        self._session: aiohttp.ClientSession | None = None
        self.error = ""

    @property
    def available(self) -> bool:
        return bool(self.token) or "PROXMOX_SUPERVISOR_URL" in os.environ

    async def _post(self, path: str, payload: Any) -> bool:
        if not self.available:
            return False
        if self._session is None or self._session.closed:
            headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
            self._session = aiohttp.ClientSession(headers=headers, timeout=TIMEOUT)
        try:
            async with self._session.post(f"{SUPERVISOR_URL}/core/api{path}", json=payload) as response:
                if response.status >= 300:
                    raise aiohttp.ClientError(f"{response.status} {(await response.text())[:200]}")
            if self.error:
                logger.info("Home Assistant answers again")
            self.error = ""
            return True
        except (aiohttp.ClientError, TimeoutError, OSError) as e:
            message = f"Home Assistant: {path}: {e or type(e).__name__}"
            if message != self.error:
                logger.warning(message)
            self.error = message
            return False

    async def set_state(self, entity_id: str, state: Any, attributes: dict) -> bool:
        return await self._post(f"/states/{entity_id}", {"state": state, "attributes": attributes})

    async def fire(self, event_type: str, data: dict) -> bool:
        return await self._post(f"/events/{event_type}", data)

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
