"""Which cameras there are, and which of their entities tell about an event, hold the recording,
the picture and the battery level. Found in Home Assistant's device and entity registries, so
nothing needs to be typed in: a Ring doorbell or an EZVIZ camera shows up by itself.

Ring (the built-in integration, or the custom python-ring one): the ding and motion event
entities fire, and the "Last recording" camera's `video_url` points at the clip in Ring's cloud
(with Ring Protect) once it is ready. That camera is disabled by default in Home Assistant.

EZVIZ: the motion binary sensor fires and the "Last motion image" image entity holds the picture.
The clip is on the camera itself; the custom EZVIZ integration (cyberjunky/home-assistant-ezviz)
fetches it with its ezviz.save_clip service. Without it EZVIZ events are kept as pictures.
"""

from dataclasses import asdict, dataclass, field

PLATFORMS = ("ring", "ezviz")
RING_TRIGGERS = {"ding": "ding", "motion": "motion"}


@dataclass
class Camera:
    id: str  # Home Assistant device id
    name: str
    platform: str
    model: str = ""
    # entity id -> what it tells: ding or motion
    triggers: dict[str, str] = field(default_factory=dict)
    recording: str | None = None  # Ring's "Last recording" camera
    recording_disabled: bool = False  # it exists but is disabled in Home Assistant
    image: str | None = None  # EZVIZ's "Last motion image"
    live: str | None = None  # the live camera entity, for a picture now
    battery: str | None = None  # battery level sensor (%)
    label_sensor: str | None = None  # EZVIZ's "Last alarm type" sensor
    clip_service: bool = False  # EZVIZ: ezviz.save_clip is there to fetch the clip from the camera

    @property
    def clips(self) -> bool:
        """Whether events of this camera can get a clip (not only a picture)."""
        return bool(self.recording) and not self.recording_disabled

    def as_dict(self) -> dict:
        return {**asdict(self), "clips": self.clips}


def _attrs(states: dict[str, dict], entity_id: str) -> dict:
    return (states.get(entity_id) or {}).get("attributes") or {}


def find_cameras(entities: list[dict], devices: list[dict], states: dict[str, dict]) -> list[Camera]:
    """The Ring and EZVIZ cameras in the registries. entities and devices are the answers of
    config/entity_registry/list and config/device_registry/list; states maps entity id to its state."""
    names = {d["id"]: d.get("name_by_user") or d.get("name") or "Camera" for d in devices}
    models = {d["id"]: d.get("model") or "" for d in devices}
    cameras: dict[str, Camera] = {}
    for entry in entities:
        platform, device_id = entry.get("platform"), entry.get("device_id")
        if platform not in PLATFORMS or not device_id:
            continue
        entity_id = entry["entity_id"]
        domain = entity_id.split(".", 1)[0]
        key = entry.get("translation_key") or ""
        attrs = _attrs(states, entity_id)
        disabled = bool(entry.get("disabled_by"))
        camera = cameras.get(device_id) or Camera(
            id=device_id, name=names.get(device_id, "Camera"), platform=platform, model=models.get(device_id, "")
        )
        if (
            domain == "sensor"
            and not disabled
            and (attrs.get("device_class") == "battery" or key.startswith("battery"))
        ):
            # A doorbell with two batteries has battery and battery_2: the first one is enough
            camera.battery = camera.battery or entity_id
        elif platform == "ring":
            if domain == "event" and key in RING_TRIGGERS and not disabled:
                camera.triggers[entity_id] = RING_TRIGGERS[key]
            elif domain == "camera" and key == "last_recording":
                camera.recording, camera.recording_disabled = entity_id, disabled
            elif domain == "camera" and key == "live_view" and not disabled:
                camera.live = entity_id
        elif platform == "ezviz" and not disabled:
            if domain == "binary_sensor" and attrs.get("device_class") == "motion":
                camera.triggers[entity_id] = "motion"
            elif domain == "image" and key == "last_motion_image":
                camera.image = entity_id
            elif domain == "sensor" and key == "last_alarm_type_name":
                camera.label_sensor = entity_id
            elif domain == "camera":
                camera.live = entity_id
        cameras[device_id] = camera
    # A device without anything that fires (a chime, an intercom without events) isn't a camera here
    return sorted((c for c in cameras.values() if c.triggers), key=lambda c: c.name.lower())
