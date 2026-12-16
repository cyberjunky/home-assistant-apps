"""Capcode import from p2000.bommel.net.

Fetches P2000 capcode data from the bommel.net CSV export.
"""

import csv
import logging
import threading
import urllib.request
from typing import Any

from . import default_data
from .message_fields import normalize_capcode

logger = logging.getLogger(__name__)

# URL for full capcode CSV export
BOMMEL_CSV_URL = "https://p2000.bommel.net/cap2csv.php"

COLUMNS = ("capcode", "discipline", "region", "location", "description", "remark")

# Global progress tracking
_import_progress: dict[str, Any] = {
    "running": False,
    "imported": 0,
    "total_estimated": 10000,
    "percent": 0,
    "status": "idle",
}
_start_lock = threading.Lock()


def get_import_progress() -> dict[str, Any]:
    """Get current import progress."""
    return _import_progress.copy()


def reset_progress() -> None:
    """Reset progress state - call before starting import thread."""
    global _import_progress
    _import_progress = {
        "running": True,
        "imported": 0,
        "total_estimated": 10000,
        "percent": 0,
        "status": "Downloading capcodes from bommel.net...",
    }


def try_start_import() -> bool:
    """Atomically check that no import is running and mark one as started.

    Call this before starting the import thread. Returns False if an import
    is already running.
    """
    with _start_lock:
        if _import_progress.get("running"):
            return False
        reset_progress()
        return True


def import_all_capcodes(database) -> dict[str, Any]:
    """
    Import all capcodes from bommel.net CSV export.
    This downloads a single CSV file with all ~9600 capcodes. src/defaults/capcode_names.csv
    adds capcodes the list lacks and better names for some it has.
    """
    global _import_progress

    _import_progress = {
        "running": True,
        "imported": 0,
        "total_estimated": 10000,
        "percent": 0,
        "status": "Downloading capcodes from bommel.net...",
    }

    total_imported = 0
    total_skipped = 0

    try:
        # Download CSV
        logger.info(f"Fetching capcodes from {BOMMEL_CSV_URL}")
        req = urllib.request.Request(BOMMEL_CSV_URL, headers={"User-Agent": "P2000-Studio/2.1"})

        with urllib.request.urlopen(req, timeout=60) as response:
            csv_data = response.read().decode("utf-8", errors="replace")

        # Parse CSV (semicolon separated, quoted)
        # Format: "capcode";"discipline";"region";"location";"description";"remark"
        lines = csv_data.strip().split("\n")
        total_lines = len(lines)

        _import_progress.update({"total_estimated": total_lines, "status": f"Processing {total_lines} capcodes..."})

        rows = []
        for line in lines:
            if not line.strip():
                continue
            row = next(csv.reader([line], delimiter=";", quotechar='"'), [])
            values = [value.strip() for value in row[:6]]
            if len(values) < 5 or not values[0][:1].isdigit():
                total_skipped += 1
                continue
            values += [""] * (6 - len(values))
            rows.append(dict(zip(COLUMNS, [normalize_capcode(values[0]), *values[1:]], strict=True)))

        total_imported = database.import_capcode_list(rows, default_data.read("capcode_names"))

        _import_progress.update(
            {
                "running": False,
                "imported": total_imported,
                "percent": 100,
                "status": f"Complete! {total_imported} capcodes imported",
            }
        )

        logger.info(f"Capcode import complete: {total_imported} added or updated, {total_skipped} skipped")
        vehicles = database.learn_vehicles_from_capcodes()
        if vehicles:
            logger.info(f"Vehicles named in the capcode list: {vehicles} added")

    except Exception as e:
        logger.error(f"Capcode import failed: {e}")
        _import_progress.update({"running": False, "status": f"Error: {e}"})

    return {
        "imported": total_imported,
        "skipped": total_skipped,
        "regions": 26,  # All Dutch regions
    }
