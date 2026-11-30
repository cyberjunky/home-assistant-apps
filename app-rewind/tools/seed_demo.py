#!/usr/bin/env python3
"""Fill a library with invented events, for developing and screenshotting the pages.

    REWIND_DATA_DIR=/tmp/rewind REWIND_STORAGE_ROOTS=/tmp/rewind-media python3 tools/seed_demo.py [days]

Makes a few short test clips with ffmpeg (its built-in test patterns), then about a month of
dings and motion on three cameras, each event with its own copy of a clip, thumbnail and
preview strip, and battery levels. Refuses a library that already has events.
"""

import asyncio
import random
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import media
from src.config import DATA_DIR, STORAGE_ROOTS
from src.library import MISSED, SAVED, SNAPSHOT, Library
from src.recorder import slug

CAMERAS = [
    ("dev-front", "Front door", "ring", 1.0),
    ("dev-drive", "Driveway", "ring", 0.7),
    ("dev-garden", "Garden", "ezviz", 0.5),
]
PATTERNS = ["testsrc2", "smptehdbars", "mandelbrot", "rgbtestsrc", "testsrc", "cellauto"]


def make_clips(folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    clips = []
    for i, pattern in enumerate(PATTERNS):
        target = folder / f"pattern-{i}.mp4"
        if not target.exists():
            source = f"{pattern}=size=640x360:rate=15" if pattern != "cellauto" else "cellauto=s=640x360:rate=15"
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", source, "-t", str(6 + i * 2),
                 "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast", str(target)],
                check=True,
            )  # fmt: skip
        clips.append(target)
    return clips


async def main() -> None:
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    random.seed(11)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    storage = STORAGE_ROOTS[0] / "rewind"
    library = Library(DATA_DIR / "rewind.db")
    if library.search(limit=1):
        sys.exit(f"{library.path} already has events - not adding demo data")
    clips = make_clips(DATA_DIR / "patterns")
    now = int(time.time())
    count = 0
    for day in range(days, -1, -1):
        for camera_id, name, platform, busy in CAMERAS:
            for _ in range(int(random.gauss(5, 2) * busy) + (1 if day == 0 else 0)):
                # Busy around 8, 17 and 19 o'clock, quiet at night
                hour = random.choice([7, 8, 8, 12, 16, 17, 17, 18, 19, 19, 20, 21, 2])
                ts = now - day * 86400 + (hour - datetime.fromtimestamp(now).hour) * 3600 + random.randint(-1800, 1800)
                if ts > now:
                    continue
                if platform == "ring" and camera_id == "dev-front" and random.random() < 0.3:
                    kind, label = "ding", None
                else:
                    kind = "motion"
                    label = random.choice(
                        [None, None, "human", "human", "moving_vehicle", "package_delivery", "other_motion"]
                    )
                    if platform == "ezviz":
                        label = random.choice([None, "human"])
                event_id = library.add(camera_id, name, platform, kind, ts, SAVED, label)
                event = library.get(event_id)
                folder = storage / slug(name) / datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
                folder.mkdir(parents=True, exist_ok=True)
                base = f"{datetime.fromtimestamp(ts).strftime('%H%M%S')}-{slug(label or kind)}-{event_id}"
                if platform == "ezviz" or random.random() < 0.04:
                    video = folder / f"{base}.mp4"
                    shutil.copy(random.choice(clips), video)
                    info = await media.process(video)
                    video.unlink()
                    still = folder / f"{base}.jpg"
                    if platform != "ezviz":
                        library.update(event_id, status=MISSED, thumb=None, error="No recording came from Ring")
                        still.unlink(missing_ok=True)
                        Path(info["sprite"]).unlink(missing_ok=True)
                        continue
                    Path(info["sprite"]).unlink(missing_ok=True)
                    library.update(
                        event_id,
                        status=SNAPSHOT,
                        thumb=still.relative_to(storage).as_posix(),
                        size=still.stat().st_size,
                    )
                    continue
                video = folder / f"{base}.mp4"
                shutil.copy(random.choice(clips), video)
                info = await media.process(video)
                library.update(
                    event_id,
                    video=video.relative_to(storage).as_posix(),
                    thumb=Path(info["thumb"]).relative_to(storage).as_posix() if info["thumb"] else None,
                    sprite=Path(info["sprite"]).relative_to(storage).as_posix() if info["sprite"] else None,
                    duration=info["duration"],
                    size=info["size"],
                    video_id=str(1_000_000 + event_id),
                    starred=1 if random.random() < 0.05 else 0,
                    note="The postman" if label == "package_delivery" and random.random() < 0.5 else None,
                )
                count += 1 if event else 0
    # Batteries: slowly down, a charge halfway
    for camera_id, level, drain in (("dev-front", 92.0, 1.1), ("dev-garden", 64.0, 1.6)):
        for day in range(days, -1, -1):
            if camera_id == "dev-front" and day == days // 2:
                level = 100.0
            level = max(3.0, level - drain * random.uniform(0.6, 1.4))
            library.add_battery(camera_id, now - day * 86400 - 3600, round(level))
    print(f"Seeded {library.path}: {count} clips in {storage}")
    library.close()


if __name__ == "__main__":
    asyncio.run(main())
