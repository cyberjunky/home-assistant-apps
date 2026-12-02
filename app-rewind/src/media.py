"""What ffmpeg makes from a clip: its length, a thumbnail and a preview strip for scrubbing."""

import asyncio
import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

THUMB_WIDTH = 480
# The preview strip: this many frames side by side, each this wide
SPRITE_FRAMES = 10
SPRITE_WIDTH = 160
FFMPEG_TIMEOUT = 120


async def _run(*args: str, timeout: float = FFMPEG_TIMEOUT) -> tuple[int, bytes, bytes]:
    proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        return -1, b"", b"timed out"
    return proc.returncode or 0, out, err


async def duration(video: Path) -> float | None:
    """The clip's length in seconds, or None when ffprobe can't read it."""
    code, out, _err = await _run(
        "ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(video), timeout=30
    )
    if code != 0:
        return None
    try:
        return float(json.loads(out)["format"]["duration"])
    except (KeyError, TypeError, ValueError):
        return None


async def thumbnail(video: Path, target: Path, at: float) -> bool:
    """A still from the clip at `at` seconds."""
    code, _out, err = await _run(
        "ffmpeg", "-y", "-v", "error", "-ss", f"{max(0.0, at):.2f}", "-i", str(video),
        "-frames:v", "1", "-vf", f"scale={THUMB_WIDTH}:-2", "-q:v", "4", str(target),
    )  # fmt: skip
    if code != 0 or not target.exists():
        logger.warning(f"No thumbnail for {video.name}: {err.decode(errors='replace')[-200:]}")
        return False
    return True


async def sprite(video: Path, target: Path, length: float) -> bool:
    """SPRITE_FRAMES frames spread over the clip, side by side in one picture."""
    every = max(0.2, length / SPRITE_FRAMES)
    code, _out, err = await _run(
        "ffmpeg", "-y", "-v", "error", "-i", str(video),
        "-vf", f"fps=1/{every:.3f},scale={SPRITE_WIDTH}:-2,tile={SPRITE_FRAMES}x1",
        "-frames:v", "1", "-q:v", "5", str(target),
    )  # fmt: skip
    if code != 0 or not target.exists():
        logger.warning(f"No preview strip for {video.name}: {err.decode(errors='replace')[-200:]}")
        return False
    return True


async def process(video: Path) -> dict:
    """Length, thumbnail and preview strip for a clip that was just saved. The pictures go next to
    it with the same name. Returns the fields for the library (paths are absolute here)."""
    length = await duration(video)
    thumb = video.with_suffix(".jpg")
    strip = video.with_name(video.stem + ".strip.jpg")
    # A second in: a doorbell clip's very first frame is often still dark or blurred
    has_thumb = await thumbnail(video, thumb, min(1.0, (length or 0) / 3))
    has_strip = bool(length) and await sprite(video, strip, length or 0)
    size = video.stat().st_size + sum(p.stat().st_size for p in (thumb, strip) if p.exists())
    return {
        "duration": length,
        "thumb": thumb if has_thumb else None,
        "sprite": strip if has_strip else None,
        "size": size,
    }


TRANSCODE_TIMEOUT = 900


async def transcode(source: Path, target: Path, width: int) -> bool:
    """An H.264 copy at most `width` wide that every browser plays: a camera's 4K HEVC isn't.
    Audio goes to AAC; the index goes first so the player can start and seek straight away."""
    part = target.with_name(target.stem + ".part.mp4")
    code, _out, err = await _run(
        "ffmpeg", "-y", "-v", "error", "-i", str(source),
        "-vf", f"scale='min({width},iw)':-2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(part),
        timeout=TRANSCODE_TIMEOUT,
    )  # fmt: skip
    if code != 0 or not part.exists():
        part.unlink(missing_ok=True)
        logger.warning(f"Could not convert {source.name}: {err.decode(errors='replace')[-300:]}")
        return False
    part.replace(target)
    return True


async def probe(video: Path) -> dict | None:
    """What an uploaded file holds: its video codec, container and when it was recorded (if the
    file says). None when it is not a video ffprobe can read."""
    code, out, _err = await _run(
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=codec_name:format=format_name:format_tags=creation_time",
        "-of", "json", str(video), timeout=60,
    )  # fmt: skip
    if code != 0:
        return None
    try:
        data = json.loads(out)
    except ValueError:
        return None
    streams = data.get("streams") or []
    if not streams:
        return None
    fmt = data.get("format") or {}
    return {
        "codec": streams[0].get("codec_name"),
        "format": fmt.get("format_name") or "",
        "created": (fmt.get("tags") or {}).get("creation_time"),
    }


async def remux(source: Path, target: Path) -> bool:
    """The same streams in an MP4 with its index first, so the player starts at once: for an
    H.264 file that only needs a new box around it. Audio goes to AAC (a phone may record PCM)."""
    part = target.with_name(target.stem + ".part.mp4")
    code, _out, err = await _run(
        "ffmpeg", "-y", "-v", "error", "-i", str(source), "-map", "0:v:0", "-map", "0:a:0?",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(part),
        timeout=TRANSCODE_TIMEOUT,
    )  # fmt: skip
    if code != 0 or not part.exists():
        part.unlink(missing_ok=True)
        logger.warning(f"Could not repack {source.name}: {err.decode(errors='replace')[-300:]}")
        return False
    part.replace(target)
    return True
