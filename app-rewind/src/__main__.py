"""Rewind - Main entry point."""

import asyncio
import contextlib
import logging
import signal
import sys

from .config import APP_VERSION, DATA_DIR, WEB_PORT, Config, Settings
from .ha_client import HAClient, HAWebSocket
from .library import Library
from .notify import Notifier
from .recorder import Recorder
from .webui import SETTINGS_FILE, WebUI

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
logger = logging.getLogger(__name__)


async def main() -> int:
    """Main application entry point. Returns the process exit code."""
    logger.info(f"Rewind {APP_VERSION} starting...")
    try:
        config = Config.from_options_file()
    except ValueError as e:
        logger.error(f"{e} - fix the app configuration and restart")
        return 1
    if config.log_level in ("debug", "warning", "error"):
        logging.getLogger().setLevel(config.log_level.upper())

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    settings = Settings.load(SETTINGS_FILE)
    library = Library(DATA_DIR / "rewind.db")
    client = HAClient()
    recorder: Recorder

    async def connected() -> None:
        await recorder.connected()

    ws = HAWebSocket(client, connected)
    notifier = Notifier(ws, lambda: settings)
    recorder = Recorder(ws, client, library, lambda: settings, notifier, config)
    webui = WebUI(WEB_PORT, config, ws, library, recorder, notifier, settings)
    logger.info(
        f"Clips in {settings.storage_path}, kept {settings.keep_days or 'forever'} days"
        f" and at most {settings.max_gb or 'any'} GB; recording {', '.join(config.record_events) or 'nothing'}"
    )
    services = [
        asyncio.create_task(webui.start(), name="webui"),
        asyncio.create_task(recorder.run(), name="recorder"),
    ]
    if client.available:
        services.append(asyncio.create_task(ws.run(), name="websocket"))
    else:
        # Development outside Home Assistant: the library and its pages only
        logger.warning("No Supervisor token: not connecting to Home Assistant")

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    stopper = asyncio.create_task(stop.wait(), name="stop")

    done, _ = await asyncio.wait([*services, stopper], return_when=asyncio.FIRST_COMPLETED)
    exit_code = 0
    for task in done:
        if task is not stopper and not task.cancelled() and task.exception():
            logger.error(f"{task.get_name()} failed: {task.exception()!r}")
            exit_code = 1
    for task in [*services, stopper]:
        task.cancel()
    for task in [*services, stopper]:
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task
    await client.close()
    library.close()
    logger.info("Rewind stopped")
    return exit_code


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
