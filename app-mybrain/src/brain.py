"""What happens to something that comes in: saved at once, then its page read, then sorted.

Saving never waits for a site or an AI: the item is in the database the moment it is shared, and
a worker fills in the rest. After a restart the worker picks up whatever was still waiting.
"""

import asyncio
import contextlib
import logging
import os
import re
import shutil
import time
from pathlib import Path
from typing import TYPE_CHECKING

from . import classify, dates, files, urls
from .config import Config
from .fetch import Fetcher, FetchError
from .ha import HA, HAError
from .store import STATUSES, Store

if TYPE_CHECKING:
    from .agenda import Agenda

logger = logging.getLogger(__name__)

_DATE_NAMES = {"due": "due", "happens_on": "on"}

WORKERS = 3
# After an AI Task failure (rate limit, out of credit, the integration down) the items wait for the
# AI, and it is tried again after 30 s, then 1, 2, 4 ... minutes, at most every 15 minutes
AI_RETRY_FIRST = 30.0
AI_RETRY_MAX = 900.0


class Brain:
    def __init__(self, config: Config, store: Store, ha: HA, fetcher: Fetcher, files_dir: Path | None = None):
        self.config = config
        self.store = store
        self.ha = ha
        self.fetcher = fetcher
        # Saved files, next to the thumbnails
        self.files_dir = files_dir or fetcher.thumb_dir.parent / "files"
        self.queue: asyncio.Queue[tuple[int, bool]] = asyncio.Queue()
        self._queued: set[int] = set()
        self._ai_lock = asyncio.Lock()
        self._sensor_dirty = asyncio.Event()
        self.ai = {"error": "", "error_at": 0.0, "answers": 0, "retry_at": 0.0, "delay": 0.0}
        # Items waiting for the AI to answer again, and a nudge for the loop that hands them back
        self._ai_waiting: set[int] = set()
        self._ai_wake = asyncio.Event()
        self.last_share: dict = {}
        self.agenda: Agenda | None = None
        # Home Assistant user id → name: from the person entities, and from who opened the page
        self.users: dict[str, str] = {}

    # ------------------------------------------------------------------
    # Coming in
    # ------------------------------------------------------------------
    async def on_share(self, data: dict, user: str = "") -> None:
        """A mobile_app.share event: {url, text, subject, caller, device_id} on Android, {entered} on iOS.

        It becomes an item of the user the phone is signed in as."""
        url = str(data.get("url") or "").strip()
        text = str(data.get("text") or data.get("entered") or "").strip()
        subject = str(data.get("subject") or "").strip()
        caller = str(data.get("caller") or "").strip()
        device = ""
        if data.get("device_id"):
            try:
                device = await self.ha.device_name(str(data["device_id"]))
            except HAError as e:
                logger.debug(f"Device name: {e}")
        if user and user not in self.users:
            await self.refresh_people()
        ids = await self.add(url=url, text=text, subject=subject, via="share", caller=caller, device=device, owner=user)
        self.last_share = {"at": time.time(), "caller": caller, "device": device, "items": ids, "owner": user}
        logger.info(f"Shared from {caller or 'the phone'}: saved as {', '.join(map(str, ids)) or 'nothing'}")

    async def add(
        self,
        url: str = "",
        text: str = "",
        subject: str = "",
        via: str = "add",
        caller: str = "",
        device: str = "",
        owner: str = "",
    ) -> list[int]:
        """Save what was shared or typed. Every link becomes an item; text without a link becomes a note.

        Returns the item ids (an item saved before is not saved twice: it comes back to the inbox).
        """
        links = urls.find_urls(url) or []
        for found in urls.find_urls(text):
            if found not in links:
                links.append(found)
        if links:
            note = text
            for link in links:
                note = note.replace(link, " ")
            note = re.sub(r"[ \t]+", " ", note)
            note = re.sub(r"\n\s*\n+", "\n\n", note).strip(" \n-\u2013\u2014|:")
        else:
            # Only text: kept as it was typed, so code keeps its indentation
            note = text.strip("\n").rstrip()
        extra = {k: v for k, v in (("subject", subject), ("device", device)) if v}
        # Only for whoever saved it, until they share it (unless the household shares by default)
        private = 0 if self.config.share_by_default or not owner else 1

        if not links:
            if not note and not subject:
                return []
            body = note or subject
            item_id = await asyncio.to_thread(
                self.store.add,
                {
                    "kind": "note",
                    "title": _title_of(body),
                    "note": body,
                    "source": urls.source_of(None, caller),
                    "via": via,
                    "caller": caller,
                    "fetch_state": "skipped",
                    "extra": extra,
                    "owner": owner,
                    "private": private,
                },
            )
            self._enqueue(item_id)
            return [item_id]

        ids = []
        for n, link in enumerate(links[:20]):
            key = urls.normalize(link)
            existing = await asyncio.to_thread(self.store.by_url_key, key, owner)
            if existing:
                await self._shared_again(existing, note if n == 0 else "")
                ids.append(existing["id"])
                continue
            item_id = await asyncio.to_thread(
                self.store.add,
                {
                    "kind": "link",
                    "url": link,
                    "url_key": key,
                    "title": subject if n == 0 and subject and not urls.find_urls(subject) else "",
                    "note": note if n == 0 else "",
                    "source": urls.source_of(link, caller),
                    "site": urls.host_of(link),
                    "via": via,
                    "caller": caller,
                    "fetch_state": "waiting" if self.config.fetch_pages else "skipped",
                    "extra": extra,
                    "owner": owner,
                    "private": private,
                },
            )
            self._enqueue(item_id)
            ids.append(item_id)
        return ids

    async def add_file(
        self, upload: Path, name: str, sent_type: str = "", note: str = "", via: str = "upload", owner: str = ""
    ) -> int:
        """Keep an uploaded file (moved away from `upload`) as an item: the name as its title, a
        thumbnail for a picture, the words of a text file for the search."""
        name = files.clean_name(name)
        media_type = files.type_of(name, sent_type)
        ext = files.extension(name)
        stored = os.urandom(12).hex() + (f".{ext}" if ext else "")
        await asyncio.to_thread(self.files_dir.mkdir, parents=True, exist_ok=True)
        target = self.files_dir / stored
        await asyncio.to_thread(shutil.move, upload, target)
        size = target.stat().st_size
        text = ""
        if files.is_text(name, media_type):
            text = await asyncio.to_thread(files.read_text, target)
        note = (note or "").strip("\n").rstrip()
        try:
            item_id = await asyncio.to_thread(
                self.store.add,
                {
                    "kind": "file",
                    "title": name,
                    "note": note,
                    "text": text,
                    "source": "file",
                    "detail": f"{ext.upper()} file" if ext else "File",
                    "via": via,
                    "fetch_state": "skipped",
                    "extra": {"file": stored, "file_name": name, "file_type": media_type, "file_size": size},
                    "owner": owner,
                    "private": 0 if self.config.share_by_default or not owner else 1,
                },
            )
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        if media_type.startswith("image/") and size <= files.MAX_PICTURE_BYTES:
            thumb = await self.fetcher.thumbnail_of(target, f"{item_id}-{int(time.time())}")
            if thumb:
                await asyncio.to_thread(self.store.update, item_id, {"image": thumb}, False)
        self._enqueue(item_id)
        return item_id

    def file_path(self, item: dict) -> Path | None:
        """Where an item's file is on disk, or None."""
        stored = (item.get("extra") or {}).get("file") or ""
        if item.get("kind") != "file" or not files.STORED_NAME.match(stored):
            return None
        path = self.files_dir / stored
        return path if path.is_file() else None

    def _remove_file(self, item: dict) -> None:
        stored = (item.get("extra") or {}).get("file") or ""
        if files.STORED_NAME.match(stored):
            (self.files_dir / stored).unlink(missing_ok=True)

    async def _shared_again(self, item: dict, note: str) -> None:
        """Saving something again says it still matters: count it, bring it back, keep a new note."""
        fields: dict = {"shares": int(item.get("shares") or 1) + 1}
        if item["status"] in ("done", "archived"):
            fields["status"] = "inbox"
            fields["done_at"] = None
        if note and note not in (item.get("note") or ""):
            fields["note"] = f"{item['note']}\n\n{note}".strip() if item.get("note") else note
        await asyncio.to_thread(self.store.update, item["id"], fields)
        await asyncio.to_thread(self.store.log, item["id"], "shared again", f"{fields['shares']} times")
        self._sensor_dirty.set()

    def _enqueue(self, item_id: int, fetch: bool = True) -> None:
        self._sensor_dirty.set()
        if item_id not in self._queued:
            self._queued.add(item_id)
            self.queue.put_nowait((item_id, fetch))

    # ------------------------------------------------------------------
    # Workers
    # ------------------------------------------------------------------
    async def run(self) -> None:
        """Work through the queue, keep the sensor current, and listen for shares."""
        for item_id in await asyncio.to_thread(self.store.waiting):
            self._enqueue(item_id)
        await self.refresh_people()
        tasks = [asyncio.create_task(self._worker(n), name=f"worker-{n}") for n in range(WORKERS)]
        tasks.append(asyncio.create_task(self._sensor_loop(), name="sensor"))
        tasks.append(asyncio.create_task(self._ai_retry_loop(), name="ai-retry"))
        if self.config.listen_shares and self.ha.available:
            tasks.append(asyncio.create_task(self.ha.listen(self.on_share), name="shares"))
        try:
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()

    async def _worker(self, n: int) -> None:
        while True:
            item_id, fetch = await self.queue.get()
            try:
                await self.process(item_id, fetch)
            except Exception:
                logger.exception(f"Item {item_id} could not be processed")
            finally:
                self._queued.discard(item_id)
                self.queue.task_done()
                self._sensor_dirty.set()

    async def process(self, item_id: int, fetch: bool = True) -> None:
        item = await asyncio.to_thread(self.store.get, item_id)
        if not item:
            return
        if fetch and item["kind"] == "link" and item["url"] and item["fetch_state"] in ("waiting", "again"):
            item = await self._read_page(item)
            if item is None:
                return  # it turned out to be one already saved
        if item.get("sorted_by") in ("", "again"):
            await self._sort(item)

    async def _read_page(self, item: dict) -> dict | None:
        try:
            page = await self.fetcher.read(item["url"])
        except FetchError as e:
            state = "dead" if e.dead else "failed"
            await asyncio.to_thread(
                self.store.update, item["id"], {"fetch_state": state, "fetch_error": str(e), "fetched_at": time.time()}
            )
            logger.info(f"Item {item['id']}: {item['url']}: {e}")
            return await asyncio.to_thread(self.store.get, item["id"])

        final_key = urls.normalize(page.url)
        if final_key != item["url_key"]:
            other = await asyncio.to_thread(self.store.by_url_key, final_key, item.get("owner") or "", item["id"])
            if other:
                # A short link (t.co, reddit's /s/, bit.ly) to something already saved: one item, not two
                await asyncio.to_thread(self.store.delete, item["id"])
                await self._shared_again(other, item.get("note") or "")
                logger.info(f"Item {item['id']} is item {other['id']} again; merged")
                return None

        fields: dict = {
            "url_key": final_key,
            "fetch_state": "ok",
            "fetch_error": "",
            "fetched_at": time.time(),
            "description": page.description[:2000],
            "text": page.text,
            "author": page.author[:200],
            "detail": page.detail[:200],
            "page_kind": page.kind,
            "site": urls.host_of(page.url) or item["site"],
        }
        # A short link is replaced by where it leads; any other link stays as it was shared
        if page.url != item["url"] and urls.is_short_link(item["url"]):
            fields["url"] = page.url
        # The page's title on the first read; a title changed by hand survives reading it again
        if page.title and (not item["title"] or item["fetch_state"] == "waiting"):
            fields["title"] = page.title[:500]
        source = urls.source_of(page.url, item.get("caller") or "")
        if source != "web" or item["source"] in ("web", "note"):
            fields["source"] = source
        extra = dict(item.get("extra") or {})
        extra.update({k: v for k, v in page.extra.items() if v is not None})
        if page.site_name:
            extra["site_name"] = page.site_name[:100]
        if page.published:
            extra["published"] = page.published[:40]
        fields["extra"] = extra
        # A shared text that only repeats the page title is not a note
        note = (item.get("note") or "").strip()
        if note and page.title and _same_text(note, page.title):
            fields["note"] = ""
        if page.image:
            thumb = await self.fetcher.thumbnail(page.image, f"{item['id']}-{int(time.time())}")
            if thumb:
                fields["image"] = thumb
                self._remove_thumb(item.get("image"))
        await asyncio.to_thread(self.store.update, item["id"], fields)
        return await asyncio.to_thread(self.store.get, item["id"])

    def _remove_thumb(self, name: str | None) -> None:
        if name:
            (self.fetcher.thumb_dir / name).unlink(missing_ok=True)

    # ------------------------------------------------------------------
    # Sorting
    # ------------------------------------------------------------------
    def ai_entity(self) -> str | None:
        """The AI Task entity set in the options. None: the rules sort."""
        entity = self.config.ai_task_entity
        if not entity or not self.ha.available:
            return None
        return entity

    def _ai_paused(self) -> bool:
        return self.ai["retry_at"] > time.time()

    def _wait_for_ai(self, item_id: int) -> None:
        self._ai_waiting.add(item_id)
        self._ai_wake.set()

    async def _ai_retry_loop(self) -> None:
        """Hand the waiting items back to the workers when the pause is over. The first of them tries
        the AI; if it fails again, the others go back to waiting without asking it."""
        while True:
            await self._ai_wake.wait()
            self._ai_wake.clear()
            while self._ai_waiting:
                while (pause := self.ai["retry_at"] - time.time()) > 0:
                    await asyncio.sleep(pause)
                waiting, self._ai_waiting = sorted(self._ai_waiting), set()
                for item_id in waiting:
                    self._enqueue(item_id, False)
                await asyncio.sleep(1)

    async def _sort(self, item: dict) -> None:
        rules = classify.by_rules(item, self.config.categories)
        result = rules
        entity = self.ai_entity()
        if entity:
            if self._ai_paused():
                self._wait_for_ai(item["id"])
                return
            known = await asyncio.to_thread(self.store.known_tags, item.get("owner") or "")
            async with self._ai_lock:
                if self._ai_paused():  # it failed for another item while this one waited for its turn
                    self._wait_for_ai(item["id"])
                    return
                try:
                    answer = await self.ha.generate_data(
                        entity, classify.ai_instructions(item, known), classify.ai_structure(self.config.categories)
                    )
                except HAError as e:
                    delay = min(max(self.ai["delay"] * 2, AI_RETRY_FIRST), AI_RETRY_MAX)
                    self.ai.update(error=str(e), error_at=time.time(), delay=delay, retry_at=time.time() + delay)
                    logger.warning(f"AI Task {entity}: {e}; trying again in {delay:.0f} s, the items wait")
                    self._wait_for_ai(item["id"])
                    return
                result = classify.from_ai(answer, self.config.categories, rules)
                self.ai.update(answers=self.ai["answers"] + 1, error="", error_at=0.0, delay=0.0, retry_at=0.0)
        fields = {
            "category": result.category,
            "tags": result.tags,
            "purpose": result.purpose,
            "summary": result.summary or item.get("summary") or "",
            "sorted_by": result.by,
        }
        # What was set by hand stays
        if item.get("sorted_by") != "you":
            fields["priority"] = result.priority
        # A date the AI found in the content, when the item has none yet
        for key in dates.KINDS:
            value = getattr(result, key)
            if value and not item.get(key):
                fields[key] = value
                await asyncio.to_thread(self.store.log, item["id"], "dated", f"{_DATE_NAMES[key]} {value} · found")
        await asyncio.to_thread(self.store.update, item["id"], fields, False)
        await asyncio.to_thread(self.store.log, item["id"], "sorted", f"{result.category} · by {result.by}")

    # ------------------------------------------------------------------
    # Changes from the page
    # ------------------------------------------------------------------
    async def _own(self, item_id: int, user: str) -> dict:
        """The item, when this user may change it. Raises LookupError or PermissionError."""
        item = await asyncio.to_thread(self.store.get, item_id)
        if not item or not Store.visible(item, user):
            raise LookupError("No such item")
        if not Store.owns(item, user):
            raise PermissionError(f"This is {self.name_of(item['owner'])}'s; save it to yours to change it")
        return item

    async def edit(self, item_id: int, changes: dict, user: str = "") -> dict:
        item = await self._own(item_id, user)
        fields: dict = {}
        if "private" in changes:
            fields["private"] = 1 if changes["private"] else 0
        if "status" in changes:
            status = str(changes["status"])
            if status not in STATUSES:
                raise ValueError(f"status must be one of {', '.join(STATUSES)}")
            if status != item["status"]:
                fields["status"] = status
                fields["done_at"] = time.time() if status in ("done", "archived") else None
        if "priority" in changes:
            try:
                priority = int(changes["priority"])
            except (TypeError, ValueError) as e:
                raise ValueError("priority must be 0, 1 or 2") from e
            if priority not in (0, 1, 2):
                raise ValueError("priority must be 0, 1 or 2")
            fields["priority"] = priority
        if "category" in changes:
            category = str(changes["category"])
            if category not in self.config.categories:
                raise ValueError("Unknown category")
            fields["category"] = category
        if "purpose" in changes:
            purpose = str(changes["purpose"])
            if purpose not in classify.PURPOSES:
                raise ValueError("Unknown purpose")
            fields["purpose"] = purpose
        if "tags" in changes:
            raw = changes["tags"]
            if isinstance(raw, str):
                raw = re.split(r"[,\s]+", raw)
            if not isinstance(raw, list):
                raise ValueError("tags must be a list")
            tags = []
            for tag in raw:
                tag = classify.clean_tag(str(tag))
                if tag and tag not in tags:
                    tags.append(tag)
            fields["tags"] = tags[:12]
        for key in dates.KINDS:
            if key in changes:
                fields[key] = dates.clean(changes[key])
        for key, limit in (("title", 500), ("note", 20000), ("summary", 2000)):
            if key in changes:
                fields[key] = str(changes[key] or "")[:limit]
        if any(k in fields for k in ("category", "tags", "purpose", "priority")):
            fields["sorted_by"] = "you"
        if not fields:
            return item
        await asyncio.to_thread(self.store.update, item_id, fields)
        if "status" in fields:
            await asyncio.to_thread(self.store.log, item_id, fields["status"])
        if "private" in fields and fields["private"] != item.get("private"):
            await asyncio.to_thread(self.store.log, item_id, "private" if fields["private"] else "shared", "", None)
        for key in dates.KINDS:
            if key in fields and fields[key] != item.get(key):
                await asyncio.to_thread(self.store.log, item_id, "dated", f"{_DATE_NAMES[key]} {fields[key] or 'none'}")
        other = sorted(k for k in fields if k not in ("status", "done_at", "sorted_by", "private", *dates.KINDS))
        if other:
            await asyncio.to_thread(self.store.log, item_id, "edited", ", ".join(other))
        self._sensor_dirty.set()
        return await asyncio.to_thread(self.store.get, item_id, True)

    async def opened(self, item_id: int, user: str = "") -> None:
        item = await asyncio.to_thread(self.store.get, item_id)
        # Only the owner opening it counts: someone browsing doesn't make it seen
        if item and Store.owns(item, user) and not item.get("opened_at"):
            await asyncio.to_thread(self.store.update, item_id, {"opened_at": time.time()}, False)
            await asyncio.to_thread(self.store.log, item_id, "opened")

    async def again(self, item_id: int, what: str, user: str = "") -> None:
        """Read the page again (refetch) and/or sort it again (resort)."""
        item = await self._own(item_id, user)
        fields = {"sorted_by": "again"}
        if what == "refetch" and item["kind"] == "link":
            fields["fetch_state"] = "again"
        await asyncio.to_thread(self.store.update, item_id, fields, False)
        self._enqueue(item_id, what == "refetch")

    async def delete(self, item_id: int, user: str = "") -> None:
        await self._own(item_id, user)
        item = await asyncio.to_thread(self.store.delete, item_id)
        if not item:
            raise LookupError("No such item")
        self._remove_thumb(item.get("image"))
        self._remove_file(item)
        self._sensor_dirty.set()

    async def delete_all(self, user: str) -> int:
        """Every item of this user, with their history and thumbnails. Others' items stay."""
        if not user:
            raise PermissionError("Home Assistant did not say who you are")
        count, gone = await asyncio.to_thread(self.store.delete_all_of, user)
        for item in gone:
            self._remove_thumb(item.get("image"))
            self._remove_file(item)
        self._sensor_dirty.set()
        logger.info(f"Deleted all {count} items of {self.name_of(user)}")
        return count

    async def copy(self, item_id: int, user: str) -> list[int]:
        """Save someone else's public item to your own: the link (read again), the file (a copy of its
        own) or the note."""
        item = await asyncio.to_thread(self.store.get, item_id)
        if not item or not Store.visible(item, user):
            raise LookupError("No such item")
        if item["kind"] == "file":
            source = self.file_path(item)
            if not source:
                raise LookupError("The file is gone")
            extra = item.get("extra") or {}
            await asyncio.to_thread(self.files_dir.mkdir, parents=True, exist_ok=True)
            upload = self.files_dir / f"{os.urandom(6).hex()}.part"
            await asyncio.to_thread(shutil.copyfile, source, upload)
            name = extra.get("file_name") or item.get("title") or "file"
            return [await self.add_file(upload, name, extra.get("file_type", ""), via="copy", owner=user)]
        if item["kind"] == "link" and item.get("url"):
            return await self.add(url=item["url"], via="copy", owner=user)
        return await self.add(text=item.get("note") or item.get("title") or "", via="copy", owner=user)

    # ------------------------------------------------------------------
    # Users
    # ------------------------------------------------------------------
    def name_of(self, user: str) -> str:
        return self.users.get(user) or ("nobody" if not user else "someone")

    def met(self, user: str, name: str) -> None:
        """A user seen on the page: remember the name until the person entities say otherwise."""
        if user and name and user not in self.users:
            self.users[user] = name

    async def refresh_people(self) -> None:
        """The names of the household, from the person entities: at the start, and when someone new shows up."""
        if not self.ha.available:
            return
        try:
            self.users.update(await self.ha.people())
        except HAError as e:
            logger.debug(f"People: {e}")

    # ------------------------------------------------------------------
    # The sensors and the calendars
    # ------------------------------------------------------------------
    async def _sensor_loop(self) -> None:
        """After a change (and every ten minutes, as Home Assistant forgets them on a restart): every
        user's sensors and calendars."""
        if not self.ha.available:
            return
        while True:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._sensor_dirty.wait(), timeout=600)
            self._sensor_dirty.clear()
            await asyncio.sleep(2)  # one update for a burst of changes
            if self.agenda:
                try:
                    await self.agenda.sync()
                except Exception:
                    logger.exception("Sensors and calendars")

    def summary(self) -> dict:
        return {
            "queue": self.queue.qsize() + len(self._queued),
            "listening": self.ha.connected,
            "ha_version": self.ha.version,
            "last_share": self.last_share,
            "ai": {
                "entity": self.config.ai_task_entity,
                "error": self.ai["error"] if self.ai["error_at"] else "",
                "answers": self.ai["answers"],
                "retry_at": self.ai["retry_at"] if self._ai_paused() else 0,
                "waiting": len(self._ai_waiting),
            },
        }


def _title_of(text: str) -> str:
    line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    return line if len(line) <= 120 else line[:119].rstrip() + "…"


def _same_text(a: str, b: str) -> bool:
    def squash(s: str) -> str:
        return re.sub(r"\W+", "", s.lower())

    a, b = squash(a), squash(b)
    return bool(a) and (a == b or a in b)
