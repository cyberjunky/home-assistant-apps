"""Configuration: the app options (log level) and the settings changed in the app itself."""

import json
import logging
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

# App storage: options.json, the settings and the library index live here.
# The REWIND_* environment variables are for development only; the app itself never sets them.
DATA_DIR = Path(os.environ.get("REWIND_DATA_DIR", "/data"))
OPTIONS_FILE = Path(os.environ.get("REWIND_OPTIONS", str(DATA_DIR / "options.json")))
WEB_PORT = int(os.environ.get("REWIND_PORT", "8099"))
# Where clips may be kept: the folders Home Assistant shares with the app
STORAGE_ROOTS = tuple(Path(p) for p in os.environ.get("REWIND_STORAGE_ROOTS", "/media:/share").split(":") if p.strip())
DEFAULT_STORAGE = STORAGE_ROOTS[0] / "rewind" if STORAGE_ROOTS else Path("/media/rewind")


def app_version() -> str:
    """The app version from config.yaml (copied next to the sources in the image)."""
    for path in (Path("/app/config.yaml"), Path(__file__).resolve().parent.parent / "config.yaml"):
        try:
            for line in path.read_text().splitlines():
                if line.startswith("version:"):
                    return line.split(":", 1)[1].strip().strip("\"'")
        except OSError:
            continue
    return "dev"


APP_VERSION = app_version()


# What a camera can tell about an event. "motion" is motion it can't tell more about.
EVENT_TYPES = ("ding", "motion", "human", "moving_vehicle", "package_delivery", "package_pickup", "loitering")
DEFAULT_EVENTS = EVENT_TYPES


@dataclass
class Config:
    """The app options from Home Assistant's app page."""

    log_level: str = "info"
    record_events: tuple[str, ...] = DEFAULT_EVENTS
    ignore_cameras: tuple[str, ...] = ()

    def records(self, kind: str, label: str | None) -> bool:
        """Whether an event of this kind (ding, motion) and label (human, ...) is recorded."""
        if kind == "ding":
            return "ding" in self.record_events
        if label in EVENT_TYPES:
            return label in self.record_events
        # Plain motion, or a label this app doesn't know (Ring's other_motion, an EZVIZ alarm name)
        return "motion" in self.record_events

    def ignores(self, *names: str) -> bool:
        wanted = {n.strip().lower() for n in self.ignore_cameras if n.strip()}
        return any(name and name.strip().lower() in wanted for name in names)

    @classmethod
    def from_options_file(cls, path: Path = OPTIONS_FILE) -> "Config":
        """Read the options. Raises ValueError when they can't be used."""
        try:
            options = json.loads(path.read_text())
        except FileNotFoundError:
            options = {}
        except OSError as e:
            raise ValueError(f"Cannot read the options file {path}: {e}") from e
        except json.JSONDecodeError as e:
            raise ValueError(f"The options file {path} is not valid JSON: {e}") from e
        events = options.get("record_events")
        if events is None:
            events = list(DEFAULT_EVENTS)
        if not isinstance(events, list) or any(e not in EVENT_TYPES for e in events):
            raise ValueError(f"record_events can hold: {', '.join(EVENT_TYPES)}")
        ignore = options.get("ignore_cameras") or []
        if not isinstance(ignore, list):
            raise ValueError("ignore_cameras is a list of camera names")
        return cls(
            log_level=str(options.get("log_level") or "info"),
            record_events=tuple(events),
            ignore_cameras=tuple(str(n) for n in ignore),
        )


def storage_path_error(value: str) -> str | None:
    """Why a folder can't hold the clips, or None when it can."""
    if not value or not value.startswith("/"):
        return "Give a full path, like /media/rewind"
    path = Path(os.path.normpath(value))
    if ".." in Path(value).parts:
        return "The path may not contain .."
    if not any(path == root or root in path.parents for root in STORAGE_ROOTS):
        roots = " or ".join(str(root) for root in STORAGE_ROOTS)
        return f"Clips can only be kept under {roots}: the folders Home Assistant shares with the app"
    if any(path == root for root in STORAGE_ROOTS):
        return f"Use a folder inside {path}, like {path / 'rewind'}"
    return None


# Width of the converted clips; 0 keeps the camera's own file only
CLIP_WIDTHS = (0, 640, 960, 1280, 1920)
CLIP_CHOICES = ("off", "person", "all")


@dataclass
class Settings:
    """What is changed under Settings in the app; kept in /data/settings.json."""

    storage_path: str = str(DEFAULT_STORAGE)
    keep_days: int = 30
    max_gb: float = 20.0
    # Per camera (its Home Assistant device id): {"enabled": bool, "name": str}
    cameras: dict[str, dict] = field(default_factory=dict)
    # Notifications: a notify service (notify.mobile_app_phone, or just mobile_app_phone)
    notify_service: str = ""
    notify_ding: bool = True
    notify_person: bool = True
    notify_package: bool = True
    notify_motion: bool = False
    notify_saved: bool = False
    notify_problems: bool = True
    notify_cooldown_min: int = 2
    # Warn below this battery level (%) and above this share of the disk in use (%)
    battery_low: int = 20
    disk_warn_pct: int = 90
    # Clips are converted to H.264 this wide for the browser (an EZVIZ camera records 4K HEVC,
    # which browsers mostly can't play); the camera's own file is kept beside it if wanted
    clip_width: int = 1280
    keep_original: bool = True

    @classmethod
    def load(cls, path: Path) -> "Settings":
        try:
            data = json.loads(path.read_text())
        except FileNotFoundError:
            return cls()
        except (OSError, ValueError) as e:
            logger.warning(f"Could not read {path} ({e}), using the default settings")
            return cls()
        settings = cls()
        settings.update(data if isinstance(data, dict) else {})
        return settings

    def update(self, data: dict) -> None:
        """Take over the valid values in data. Raises ValueError for a value that can't be used."""
        if "storage_path" in data:
            value = str(data["storage_path"]).strip().rstrip("/")
            error = storage_path_error(value)
            if error:
                raise ValueError(error)
            self.storage_path = os.path.normpath(value)
        if "keep_days" in data:
            days = int(data["keep_days"])
            if not 0 <= days <= 3650:
                raise ValueError("Keep clips for 0 (forever) to 3650 days")
            self.keep_days = days
        if "max_gb" in data:
            size = float(data["max_gb"])
            if not 0 <= size <= 100000:
                raise ValueError("The size limit is 0 (none) to 100000 GB")
            self.max_gb = size
        if "notify_service" in data:
            value = str(data["notify_service"] or "").strip()
            if value and not all(part.replace("_", "").isalnum() for part in value.split(".")):
                raise ValueError("A notify service looks like notify.mobile_app_phone")
            self.notify_service = value
        if "clip_width" in data:
            width = int(data["clip_width"])
            if width not in CLIP_WIDTHS:
                raise ValueError(f"The clip width is one of {', '.join(str(w) for w in CLIP_WIDTHS)}")
            self.clip_width = width
        for key in (
            "notify_ding",
            "notify_person",
            "notify_package",
            "notify_motion",
            "notify_saved",
            "notify_problems",
            "keep_original",
        ):
            if key in data:
                setattr(self, key, bool(data[key]))
        for key, low, high in (("notify_cooldown_min", 0, 1440), ("battery_low", 0, 100), ("disk_warn_pct", 50, 100)):
            if key in data:
                value = int(data[key])
                if not low <= value <= high:
                    raise ValueError(f"{key.replace('_', ' ')} must be {low} to {high}")
                setattr(self, key, value)
        if isinstance(data.get("cameras"), dict):
            for key, value in data["cameras"].items():
                if isinstance(value, dict):
                    entry = self.cameras.setdefault(str(key), {})
                    if "enabled" in value:
                        entry["enabled"] = bool(value["enabled"])
                    if "name" in value:
                        entry["name"] = str(value["name"] or "").strip()[:60]
                    if "clips" in value:
                        if value["clips"] not in CLIP_CHOICES:
                            raise ValueError(f"Clips is one of {', '.join(CLIP_CHOICES)}")
                        entry["clips"] = value["clips"]

    def camera_enabled(self, device_id: str) -> bool:
        return self.cameras.get(device_id, {}).get("enabled", True)

    def camera_clips(self, device_id: str) -> str:
        """For a camera whose clip must be fetched (EZVIZ): off, person or all. Off by default:
        a battery camera stays awake for the minute a clip takes."""
        return self.cameras.get(device_id, {}).get("clips", "off")

    def save(self, path: Path) -> None:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=1))
        tmp.replace(path)
