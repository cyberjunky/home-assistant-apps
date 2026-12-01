"""The library: one row per event (a ding, a motion), with the clip, thumbnail and preview it got.

The files live in the storage folder (Settings); this index lives in /data, so it is in Home
Assistant's backups while the clips themselves need not be. Paths are kept relative to the
storage folder, so moving that folder only means moving the files.
"""

import sqlite3
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

# What an event is waiting for, or how it ended
WAITING = "waiting"  # the trigger came; the recording is not there yet
SAVED = "saved"  # the clip is in the library
SNAPSHOT = "snapshot"  # only a picture: the camera's integration offers no clip
MISSED = "missed"  # no recording came within the wait
FAILED = "failed"  # the recording came but could not be saved
STATUSES = (WAITING, SAVED, SNAPSHOT, MISSED, FAILED)

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    camera_id TEXT NOT NULL,          -- Home Assistant device id
    camera TEXT NOT NULL,             -- its name when the event came
    platform TEXT NOT NULL,           -- ring, ezviz, camera
    kind TEXT NOT NULL,               -- ding, motion, recording
    label TEXT,                       -- what the camera saw: human, vehicle, package_delivery, ...
    ts INTEGER NOT NULL,              -- when it happened (unix seconds)
    status TEXT NOT NULL,
    video TEXT,                       -- relative to the storage folder
    thumb TEXT,
    sprite TEXT,                      -- preview frames side by side, for scrubbing a thumbnail
    duration REAL,
    size INTEGER NOT NULL DEFAULT 0,  -- bytes on disk, all files together
    video_id TEXT,                    -- the recording's id at the camera's cloud
    starred INTEGER NOT NULL DEFAULT 0,
    note TEXT,
    error TEXT,
    updated INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
CREATE INDEX IF NOT EXISTS events_camera_ts ON events(camera_id, ts);
CREATE INDEX IF NOT EXISTS events_video_id ON events(camera_id, video_id);
-- A camera's battery level each time it changed
CREATE TABLE IF NOT EXISTS battery (
    camera_id TEXT NOT NULL,
    ts INTEGER NOT NULL,
    level REAL NOT NULL,
    PRIMARY KEY (camera_id, ts)
) WITHOUT ROWID;
"""
COLUMNS = (
    "id, camera_id, camera, platform, kind, label, ts, status, video, thumb, sprite, duration, size,"
    " video_id, starred, note, error, updated"
)
FILE_COLUMNS = ("video", "thumb", "sprite")


class Library:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(SCHEMA)
        # Bumped on every change, so the browser knows when to look again
        self.version = int(time.time() * 1000)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _query(self, sql: str, params: tuple | dict = ()) -> list[dict]:
        with self._lock:
            return [dict(row) for row in self._conn.execute(sql, params).fetchall()]

    def _execute(self, sql: str, params: tuple | dict = ()) -> int:
        with self._lock:
            cursor = self._conn.execute(sql, params)
            self.version += 1
            return cursor.lastrowid if sql.lstrip().upper().startswith("INSERT") else cursor.rowcount

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------
    def add(
        self,
        camera_id: str,
        camera: str,
        platform: str,
        kind: str,
        ts: int,
        status: str = WAITING,
        label: str | None = None,
        video_id: str | None = None,
    ) -> int:
        return self._execute(
            "INSERT INTO events (camera_id, camera, platform, kind, label, ts, status, video_id, updated)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (camera_id, camera, platform, kind, label, int(ts), status, video_id, int(time.time())),
        )

    def update(self, event_id: int, **fields) -> None:
        allowed = set(COLUMNS.replace(" ", "").split(",")) - {"id", "updated"}
        fields = {k: v for k, v in fields.items() if k in allowed}
        if not fields:
            return
        sets = ", ".join(f"{k} = :{k}" for k in fields)
        self._execute(
            f"UPDATE events SET {sets}, updated = :updated WHERE id = :id",
            {**fields, "updated": int(time.time()), "id": event_id},
        )

    def get(self, event_id: int) -> dict | None:
        rows = self._query(f"SELECT {COLUMNS} FROM events WHERE id = ?", (event_id,))
        return rows[0] if rows else None

    def by_video_id(self, camera_id: str, video_id: str) -> dict | None:
        rows = self._query(
            f"SELECT {COLUMNS} FROM events WHERE camera_id = ? AND video_id = ? LIMIT 1", (camera_id, str(video_id))
        )
        return rows[0] if rows else None

    def waiting(self, camera_id: str | None = None) -> list[dict]:
        """The events still waiting for their recording, oldest first."""
        if camera_id is None:
            return self._query(f"SELECT {COLUMNS} FROM events WHERE status = ? ORDER BY ts", (WAITING,))
        return self._query(
            f"SELECT {COLUMNS} FROM events WHERE status = ? AND camera_id = ? ORDER BY ts", (WAITING, camera_id)
        )

    def search(
        self,
        cameras: list[str] | None = None,
        kinds: list[str] | None = None,
        text: str = "",
        starred: bool = False,
        start: int | None = None,
        end: int | None = None,
        before: int | None = None,
        limit: int = 60,
        with_clip: bool = False,
    ) -> list[dict]:
        """Events newest first. kinds holds ding/motion/recording or a label (human, vehicle, ...);
        text is matched against the camera, kind, label and note; before pages on from an event id."""
        where, params = ["1 = 1"], []
        if cameras:
            where.append(f"camera_id IN ({', '.join('?' * len(cameras))})")
            params += cameras
        if kinds:
            marks = ", ".join("?" * len(kinds))
            where.append(f"(kind IN ({marks}) OR label IN ({marks}))")
            params += kinds + kinds
        for word in text.split():
            like = f"%{word.lower()}%"
            where.append(
                "(LOWER(camera) LIKE ? OR kind LIKE ? OR LOWER(COALESCE(label, '')) LIKE ?"
                " OR LOWER(COALESCE(note, '')) LIKE ?)"
            )
            params += [like] * 4
        if starred:
            where.append("starred = 1")
        if with_clip:
            where.append("video IS NOT NULL")
        if start is not None:
            where.append("ts >= ?")
            params.append(int(start))
        if end is not None:
            where.append("ts < ?")
            params.append(int(end))
        if before is not None:
            where.append(
                "(ts < (SELECT ts FROM events WHERE id = ?) OR (ts = (SELECT ts FROM events WHERE id = ?) AND id < ?))"
            )
            params += [before, before, before]
        params.append(max(1, min(500, int(limit))))
        return self._query(
            f"SELECT {COLUMNS} FROM events WHERE {' AND '.join(where)} ORDER BY ts DESC, id DESC LIMIT ?", params
        )

    def neighbours(self, event_id: int) -> dict:
        """The event before and after this one (all cameras), for previous/next in the player."""
        event = self.get(event_id)
        if not event:
            return {"previous": None, "next": None}
        older = self._query(
            "SELECT id FROM events WHERE ts < ? OR (ts = ? AND id < ?) ORDER BY ts DESC, id DESC LIMIT 1",
            (event["ts"], event["ts"], event_id),
        )
        newer = self._query(
            "SELECT id FROM events WHERE ts > ? OR (ts = ? AND id > ?) ORDER BY ts, id LIMIT 1",
            (event["ts"], event["ts"], event_id),
        )
        return {"previous": older[0]["id"] if older else None, "next": newer[0]["id"] if newer else None}

    def delete(self, event_id: int, storage: Path) -> bool:
        event = self.get(event_id)
        if not event:
            return False
        remove_files(event, storage)
        self._execute("DELETE FROM events WHERE id = ?", (event_id,))
        return True

    # ------------------------------------------------------------------
    # Charts
    # ------------------------------------------------------------------
    def stats(self, days: int, now: int | None = None) -> dict:
        """Events per day by kind, per weekday and hour, per camera and per label, over the last days."""
        now = int(now or time.time())
        first_day = (datetime.fromtimestamp(now) - timedelta(days=days - 1)).date()
        start = int(datetime.combine(first_day, datetime.min.time()).timestamp())
        per_day = self._query(
            "SELECT date(ts, 'unixepoch', 'localtime') AS day,"
            " CASE WHEN kind = 'ding' THEN 'ding' WHEN label = 'other_motion' THEN 'motion' ELSE COALESCE(label, kind) END AS kind, COUNT(*) AS n"
            " FROM events WHERE ts >= ? GROUP BY 1, 2",
            (start,),
        )
        grid = self._query(
            "SELECT (CAST(strftime('%w', ts, 'unixepoch', 'localtime') AS INTEGER) + 6) % 7 AS weekday,"
            " CAST(strftime('%H', ts, 'unixepoch', 'localtime') AS INTEGER) AS hour, COUNT(*) AS n"
            " FROM events WHERE ts >= ? GROUP BY 1, 2",
            (start,),
        )
        cameras = self._query(
            "SELECT camera_id, MAX(camera) AS camera, COUNT(*) AS n,"
            " SUM(CASE WHEN kind = 'ding' THEN 1 ELSE 0 END) AS dings FROM events WHERE ts >= ?"
            " GROUP BY camera_id ORDER BY n DESC",
            (start,),
        )
        labels = self._query(
            "SELECT CASE WHEN kind = 'ding' THEN 'ding' WHEN label = 'other_motion' THEN 'motion' ELSE COALESCE(label, kind) END AS label, COUNT(*) AS n"
            " FROM events WHERE ts >= ? GROUP BY 1 ORDER BY n DESC",
            (start,),
        )
        days_out = []
        by_day: dict[str, dict] = {}
        for row in per_day:
            by_day.setdefault(row["day"], {})[row["kind"]] = row["n"]
        for i in range(days):
            day = (first_day + timedelta(days=i)).isoformat()
            days_out.append({"day": day, **by_day.get(day, {})})
        totals = self._query(
            "SELECT COUNT(*) AS events, COALESCE(SUM(size), 0) AS size, MIN(ts) AS oldest,"
            " SUM(CASE WHEN video IS NOT NULL THEN 1 ELSE 0 END) AS clips,"
            " SUM(CASE WHEN starred = 1 THEN 1 ELSE 0 END) AS starred FROM events"
        )[0]
        today = int(datetime.combine(datetime.fromtimestamp(now).date(), datetime.min.time()).timestamp())
        recent = self._query(
            "SELECT SUM(CASE WHEN ts >= ? THEN 1 ELSE 0 END) AS today,"
            " SUM(CASE WHEN ts >= ? THEN 1 ELSE 0 END) AS week,"
            " SUM(CASE WHEN ts >= ? THEN 1 ELSE 0 END) AS month FROM events",
            (today, now - 7 * 86400, now - 30 * 86400),
        )[0]
        return {
            "days": days_out,
            "grid": grid,
            "cameras": cameras,
            "labels": labels,
            "totals": totals,
            "recent": {k: v or 0 for k, v in recent.items()},
        }

    def camera_summary(self, now: int | None = None) -> dict[str, dict]:
        """Per camera: its newest event and how many came today."""
        now = int(now or time.time())
        today = int(datetime.combine(datetime.fromtimestamp(now).date(), datetime.min.time()).timestamp())
        rows = self._query(
            "SELECT camera_id, COUNT(*) AS total, SUM(CASE WHEN ts >= ? THEN 1 ELSE 0 END) AS today,"
            " MAX(ts) AS last_ts FROM events GROUP BY camera_id",
            (today,),
        )
        result = {row["camera_id"]: row for row in rows}
        for camera_id, row in result.items():
            last = self._query(
                f"SELECT {COLUMNS} FROM events WHERE camera_id = ? ORDER BY ts DESC, id DESC LIMIT 1", (camera_id,)
            )
            row["last"] = last[0] if last else None
        return result

    # ------------------------------------------------------------------
    # Battery
    # ------------------------------------------------------------------
    def add_battery(self, camera_id: str, ts: int, level: float) -> bool:
        """Note a battery reading when it differs from the last one. Returns whether it was new."""
        last = self._query("SELECT level FROM battery WHERE camera_id = ? ORDER BY ts DESC LIMIT 1", (camera_id,))
        if last and abs(last[0]["level"] - level) < 0.5:
            return False
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO battery (camera_id, ts, level) VALUES (?, ?, ?)", (camera_id, int(ts), level)
            )
        return True

    def battery_history(self, start: int) -> dict[str, list[list]]:
        """Per camera: [ts, level] from start on, with the reading just before start so a line begins there."""
        result: dict[str, list[list]] = {}
        for row in self._query(
            "SELECT b.camera_id, b.ts, b.level FROM battery b WHERE b.ts >= ?"
            " OR b.ts = (SELECT MAX(ts) FROM battery WHERE camera_id = b.camera_id AND ts < ?) ORDER BY b.ts",
            (start, start),
        ):
            result.setdefault(row["camera_id"], []).append([max(row["ts"], start), row["level"]])
        return result

    # ------------------------------------------------------------------
    # Clean-up
    # ------------------------------------------------------------------
    def prune(self, storage: Path, keep_days: int, max_bytes: int, now: int | None = None) -> int:
        """Delete events older than keep_days, then the oldest until the files fit in max_bytes.
        Starred events stay. Returns how many were deleted."""
        now = int(now or time.time())
        deleted = 0
        with self._lock:
            self._conn.execute("DELETE FROM battery WHERE ts < ?", (now - 400 * 86400,))
        if keep_days > 0:
            for event in self._query(
                f"SELECT {COLUMNS} FROM events WHERE starred = 0 AND status != ? AND ts < ? ORDER BY ts",
                (WAITING, now - keep_days * 86400),
            ):
                deleted += self.delete(event["id"], storage)
        if max_bytes > 0:
            total = self._query("SELECT COALESCE(SUM(size), 0) AS size FROM events")[0]["size"]
            if total > max_bytes:
                for event in self._query(
                    f"SELECT {COLUMNS} FROM events WHERE starred = 0 AND size > 0 AND status != ? ORDER BY ts",
                    (WAITING,),
                ):
                    if total <= max_bytes:
                        break
                    total -= event["size"]
                    deleted += self.delete(event["id"], storage)
        return deleted


def original_of(video: str) -> str:
    """Where the camera's own file is kept next to a converted clip (EZVIZ's 4K HEVC)."""
    path = Path(video)
    return path.with_name(path.stem + ".orig" + path.suffix).as_posix()


def remove_files(event: dict, storage: Path) -> None:
    """Delete an event's files; a file that is already gone is fine."""
    root = Path(storage).resolve()
    names = [event[column] for column in FILE_COLUMNS if event.get(column)]
    if event.get("video"):
        names.append(original_of(event["video"]))
    for name in names:
        path = (root / name).resolve()
        # Only files inside the storage folder, whatever the index says
        if root in path.parents:
            path.unlink(missing_ok=True)
