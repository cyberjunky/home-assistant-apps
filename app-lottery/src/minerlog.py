"""A miner's live log, passed on to the dashboard.

AxeOS and both NerdQAxe lines send every log line over a web socket at /api/ws. They serve one listener at
a time, the newest, so this connects only while a page shows the log, and opening it here closes the log
in the miner's own web page (and the other way round).

To the page this sends JSON messages: {"type": "status", "state": "connecting" | "open" | "closed" |
"error", "text": ...} and {"type": "lines", "lines": [...]}, the lines without their terminal colours.
"""

import asyncio
import contextlib
import logging
import re

import aiohttp
from aiohttp import web

from .miner import Miner

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT = 10
# ESP-IDF colours its log lines with terminal escapes
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
# Lines sent to the page in one message at most
BATCH = 200


def clean_lines(text: str) -> list[str]:
    """The log lines in one web socket message, without colours and empty lines."""
    return [line for line in ANSI.sub("", text).replace("\r", "").split("\n") if line.strip()]


def log_url(miner: Miner) -> str:
    return "ws" + miner.config.url.removeprefix("http") + "/api/ws"


async def _status(page: web.WebSocketResponse, state: str, text: str = "") -> None:
    with contextlib.suppress(ConnectionError, RuntimeError):
        await page.send_json({"type": "status", "state": state, "text": text})


async def relay(miner: Miner, page: web.WebSocketResponse, session: aiohttp.ClientSession | None = None) -> None:
    """Pass the miner's log lines to the page until either side closes."""
    own = session is None
    session = session or aiohttp.ClientSession()
    try:
        await _status(page, "connecting", miner.config.host)
        try:
            async with asyncio.timeout(CONNECT_TIMEOUT):
                source = await session.ws_connect(log_url(miner), heartbeat=30, autoping=True)
        except aiohttp.WSServerHandshakeError as e:
            miner.log_supported = False
            await _status(page, "error", f"this firmware has no live log (HTTP {e.status})")
            return
        except (aiohttp.ClientError, TimeoutError, OSError) as e:
            await _status(page, "error", f"cannot reach {miner.config.host}: {e or type(e).__name__}")
            return
        miner.log_supported = True
        logger.info(f"{miner.name}: live log opened")
        await _status(page, "open", miner.config.host)
        async with source:
            reading = asyncio.create_task(_from_miner(source, page))
            watching = asyncio.create_task(_from_page(page))
            done, pending = await asyncio.wait({reading, watching}, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            if reading in done and not page.closed:
                await _status(page, "closed", "the miner closed the log (restarted, or its own page opened it)")
        logger.info(f"{miner.name}: live log closed")
    finally:
        if own:
            await session.close()


async def _from_miner(source: aiohttp.ClientWebSocketResponse, page: web.WebSocketResponse) -> None:
    async for message in source:
        if message.type == aiohttp.WSMsgType.TEXT:
            text = message.data
        elif message.type == aiohttp.WSMsgType.BINARY:
            text = message.data.decode("utf-8", "replace")
        else:
            break
        lines = clean_lines(text)
        for start in range(0, len(lines), BATCH):
            if page.closed:
                return
            await page.send_json({"type": "lines", "lines": lines[start : start + BATCH]})


async def _from_page(page: web.WebSocketResponse) -> None:
    # The page sends nothing; this ends when it closes
    async for _ in page:
        pass
