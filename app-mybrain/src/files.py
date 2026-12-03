"""Files saved to MyBrain: a photo from the phone, a PDF, a piece of code.

A file is kept under a random name in the data folder; its item remembers the real name, the type
and the size. The page shows it from the same address as Home Assistant itself, so what a browser
would run (HTML, SVG, scripts) is only ever handed over as plain text or as a download.
"""

import mimetypes
import re
import unicodedata
from pathlib import Path

# One file at most this big; they are part of every Home Assistant backup of the app
MAX_FILE_BYTES = 100 * 1024 * 1024
# Text up to this size is kept in the database too, so it can be searched
MAX_TEXT_BYTES = 1024 * 1024
MAX_TEXT_CHARS = 200_000
# Pictures up to this size get a thumbnail
MAX_PICTURE_BYTES = 40 * 1024 * 1024

STORED_NAME = re.compile(r"^[0-9a-f]{24}(\.[a-z0-9]{1,8})?$")

# Shown in the browser as they are
INLINE_TYPES = {
    "image/png",
    "image/jpeg",
    "image/gif",
    "image/webp",
    "image/avif",
    "image/bmp",
    "application/pdf",
    "video/mp4",
    "video/webm",
    "video/quicktime",
    "audio/mpeg",
    "audio/mp4",
    "audio/aac",
    "audio/ogg",
    "audio/wav",
    "audio/webm",
    "audio/flac",
}
# Text and code without a text/ type of their own
TEXT_EXTENSIONS = {
    "txt", "md", "markdown", "csv", "tsv", "log", "json", "yaml", "yml", "toml", "ini", "cfg", "conf", "env",
    "xml", "html", "htm", "css", "js", "mjs", "ts", "tsx", "jsx", "py", "rb", "go", "rs", "java", "kt", "c",
    "h", "cpp", "hpp", "cs", "php", "pl", "lua", "sh", "bash", "zsh", "ps1", "bat", "sql", "svg", "vue",
    "swift", "dart", "r", "jinja", "j2", "tex", "srt", "vtt", "diff", "patch",
}  # fmt: skip


def clean_name(name: str) -> str:
    """The name a file was sent with, safe to show and to offer as a download name."""
    name = unicodedata.normalize("NFC", str(name or ""))
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(c for c in name if c.isprintable() and c not in '<>:"|?*')
    name = name.strip(" .")
    if len(name) > 150:
        stem, dot, ext = name.rpartition(".")
        name = (stem[: 150 - len(ext) - 1] + dot + ext) if dot and len(ext) <= 8 else name[:150]
    return name or "file"


def extension(name: str) -> str:
    """The extension of a name, lower case, without the dot; empty when there is none worth keeping."""
    ext = name.rpartition(".")[2].lower() if "." in name else ""
    return ext if re.fullmatch(r"[a-z0-9]{1,8}", ext) else ""


def type_of(name: str, sent: str = "") -> str:
    """The media type: from the name first (a phone often sends application/octet-stream), then what was sent."""
    guessed, _ = mimetypes.guess_type(name, strict=False)
    if guessed:
        return guessed.lower()
    sent = (sent or "").split(";", 1)[0].strip().lower()
    if re.fullmatch(r"[a-z]+/[a-z0-9.+-]+", sent) and sent != "application/octet-stream":
        return sent
    return "text/plain" if extension(name) in TEXT_EXTENSIONS else "application/octet-stream"


def is_text(name: str, media_type: str) -> bool:
    return (
        media_type.startswith("text/")
        or media_type in ("application/json", "application/xml", "application/javascript", "image/svg+xml")
        or media_type.endswith(("+json", "+xml"))
        or extension(name) in TEXT_EXTENSIONS
    )


def read_text(path: Path) -> str:
    """A text file's words for the search, or empty when it is too big or not text after all."""
    if path.stat().st_size > MAX_TEXT_BYTES:
        return ""
    body = path.read_bytes()
    if b"\x00" in body[:8192]:
        return ""  # binary after all
    return body.decode("utf-8", errors="replace")[:MAX_TEXT_CHARS]


def how_to_send(name: str, media_type: str) -> tuple[str, bool]:
    """(Content-Type, inline) for showing a saved file. Anything a browser would run is sent as plain
    text, and anything else unknown as a download."""
    if media_type in INLINE_TYPES:
        return media_type, True
    if is_text(name, media_type):
        return "text/plain; charset=utf-8", True
    return "application/octet-stream", False
