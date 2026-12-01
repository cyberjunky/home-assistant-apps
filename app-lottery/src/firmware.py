"""The newest firmware release of the Bitaxe and NerdQAxe firmware, from GitHub.

Only for miners whose firmware is known for sure: the NerdQAxe lines (they report a deviceModel), the C++
ESP-Miner-NerdQAxePlus and its Rust successor NerdOS, and Bitaxe boards (numbered board versions like 601).
Other makers' forks, like Lucky Miner's, have their own releases, so they get no firmware entity rather
than a wrong one. The app only tells; installing stays in AxeOS.
"""

import asyncio
import logging

import aiohttp

from .miner import AXEOS, NERDOS, NERDQAXE, firmware_kind

logger = logging.getLogger(__name__)

REPO_ESP_MINER = "bitaxeorg/ESP-Miner"
REPO_NERDQAXE = "shufps/ESP-Miner-NerdQAxePlus"
REPO_NERDOS = "shufps/nerd-os-rs"
REPOS = {AXEOS: REPO_ESP_MINER, NERDQAXE: REPO_NERDQAXE, NERDOS: REPO_NERDOS}
REFRESH_SECONDS = 6 * 3600
RETRY_SECONDS = 1800
API = "https://api.github.com/repos"
HEADERS = {"Accept": "application/vnd.github+json"}


def repo_for(info: dict) -> str | None:
    return REPOS.get(firmware_kind(info))


def _release(data) -> dict | None:
    if not isinstance(data, dict) or not data.get("tag_name"):
        return None
    return {
        "version": str(data["tag_name"]),
        "url": data.get("html_url"),
        "notes": str(data.get("body") or "")[:20000],
    }


class Firmware:
    def __init__(self, enabled: bool):
        self.enabled = enabled
        self.releases: dict[str, dict] = {}

    def latest(self, repo: str | None) -> dict | None:
        return self.releases.get(repo) if repo else None

    @staticmethod
    async def _get(session: aiohttp.ClientSession, url: str):
        async with asyncio.timeout(15), session.get(url, headers=HEADERS) as r:
            if r.status == 404:
                return None
            r.raise_for_status()
            return await r.json()

    async def fetch(self, session: aiohttp.ClientSession, repo: str) -> dict | None:
        """The newest release; while a repository has only pre-releases (NerdOS before 2.0.0), the newest of those."""
        release = _release(await self._get(session, f"{API}/{repo}/releases/latest"))
        if release is None:
            listed = await self._get(session, f"{API}/{repo}/releases?per_page=10")
            for data in listed if isinstance(listed, list) else []:
                if isinstance(data, dict) and not data.get("draft") and (release := _release(data)):
                    break
        return release

    async def run(self, session: aiohttp.ClientSession) -> None:
        if not self.enabled:
            return
        while True:
            failed = False
            for repo in REPOS.values():
                try:
                    if release := await self.fetch(session, repo):
                        self.releases[repo] = release
                except (aiohttp.ClientError, TimeoutError, ValueError) as e:
                    logger.debug(f"GitHub {repo}: {e}")
                    failed = True
            await asyncio.sleep(RETRY_SECONDS if failed else REFRESH_SECONDS)
