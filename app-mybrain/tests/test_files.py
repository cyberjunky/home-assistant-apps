"""Files saved from the Add dialog: kept, shown safely, copied and deleted with their item."""

import asyncio

import pytest
from aiohttp import FormData
from aiohttp.test_utils import TestClient, TestServer

from src import files
from src.brain import Brain
from src.config import Config
from src.store import Store
from src.webui import WebUI

from .test_mybrain import FakeFetcher, FakeHA


class PictureFetcher(FakeFetcher):
    def __init__(self, tmp_path):
        super().__init__(tmp_path, {})
        self.pictures = []

    async def thumbnail_of(self, path, name):
        self.pictures.append(path.name)
        return f"{name}.webp"


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "test.db")
    yield s
    s.close()


@pytest.fixture
def brain(tmp_path, store):
    return Brain(Config(), store, FakeHA(False), PictureFetcher(tmp_path))


async def settle(b: Brain) -> None:
    while b.queue.qsize():
        item_id, fetch = b.queue.get_nowait()
        await b.process(item_id, fetch)
        b._queued.discard(item_id)
        b.queue.task_done()


def upload(tmp_path, body: bytes):
    path = tmp_path / "incoming.part"
    path.write_bytes(body)
    return path


def test_names_and_types():
    assert files.clean_name("C:\\Users\\ron\\My <photo>.JPG") == "My photo.JPG"
    assert files.clean_name("../../etc/passwd") == "passwd"
    assert files.clean_name("") == files.clean_name("...") == "file"
    long = files.clean_name("a" * 300 + ".pdf")
    assert len(long) == 150 and long.endswith(".pdf")
    assert files.extension("photo.JPG") == "jpg" and files.extension("README") == "" and files.extension("x.a/b") == ""
    # A phone often says octet-stream; the name knows better
    assert files.type_of("scan.pdf", "application/octet-stream") == "application/pdf"
    assert files.type_of("blob", "image/png") == "image/png"
    assert files.type_of("notes.yaml", "") in ("application/yaml", "application/x-yaml", "text/yaml", "text/plain")
    assert files.type_of("unknown.zzz", "") == "application/octet-stream"


def test_nothing_a_browser_runs_is_sent_as_it_is():
    assert files.how_to_send("a.png", "image/png") == ("image/png", True)
    assert files.how_to_send("a.pdf", "application/pdf") == ("application/pdf", True)
    for name, media_type in (("x.html", "text/html"), ("x.svg", "image/svg+xml"), ("x.js", "text/javascript")):
        assert files.how_to_send(name, media_type) == ("text/plain; charset=utf-8", True)
    assert files.how_to_send("x.exe", "application/x-msdownload") == ("application/octet-stream", False)


async def test_a_picture_is_kept_with_a_thumbnail(brain, store, tmp_path):
    item_id = await brain.add_file(
        upload(tmp_path, b"\x89PNG..."), "Holiday.png", "image/png", "the beach", owner="u-ron"
    )
    await settle(brain)
    item = store.get(item_id, True)
    extra = item["extra"]
    assert item["kind"] == "file" and item["title"] == "Holiday.png" and item["note"] == "the beach"
    assert item["image"].endswith(".webp") and item["private"] == 1 and item["sorted_by"]
    assert extra["file_type"] == "image/png" and extra["file_size"] == 7 and files.STORED_NAME.match(extra["file"])
    assert brain.file_path(item).read_bytes() == b"\x89PNG..."
    assert not (tmp_path / "incoming.part").exists()


async def test_code_is_searchable_and_keeps_its_spacing(brain, store, tmp_path):
    code = "def hello():\n    return 'world'\n"
    item_id = await brain.add_file(upload(tmp_path, code.encode()), "hello.py", owner="u-ron")
    assert store.get(item_id, True)["text"] == code
    assert store.search(q="hello", viewer="u-ron")["total"] == 1
    binary = await brain.add_file(upload(tmp_path, b"\x00\x01code"), "blob.txt", owner="u-ron")
    assert store.get(binary, True)["text"] == ""


async def test_a_typed_note_keeps_its_indentation(tmp_path, store):
    b = Brain(Config(), store, FakeHA(False), PictureFetcher(tmp_path))
    [item_id] = await b.add(text="for x in y:\n    print(x)\n\n\n    done", owner="u-ron")
    assert store.get(item_id)["note"] == "for x in y:\n    print(x)\n\n\n    done"
    # Around links it is still tidied
    [link] = await b.add(text="look   here https://example.com/a  -", owner="u-ron")
    assert store.get(link)["note"] == "look here"


async def test_delete_and_delete_all_take_the_files(brain, store, tmp_path):
    one = await brain.add_file(upload(tmp_path, b"one"), "one.txt", owner="u-ron")
    two = await brain.add_file(upload(tmp_path, b"two"), "two.txt", owner="u-ron")
    paths = [brain.file_path(store.get(i)) for i in (one, two)]
    await brain.delete(one, "u-ron")
    assert not paths[0].exists() and paths[1].exists()
    assert await brain.delete_all("u-ron") == 1
    assert not paths[1].exists()


async def test_save_to_mine_copies_the_file(brain, store, tmp_path):
    theirs = await brain.add_file(upload(tmp_path, b"shared"), "list.txt", owner="u-anne")
    store.update(theirs, {"private": 0})
    [mine] = await brain.copy(theirs, "u-ron")
    a, b = brain.file_path(store.get(theirs)), brain.file_path(store.get(mine))
    assert a != b and b.read_bytes() == b"shared" and store.get(mine)["owner"] == "u-ron"
    await brain.delete(theirs, "u-anne")
    assert b.exists()  # the copy is yours


@pytest.fixture
async def client(brain, store, tmp_path):
    ui = WebUI(0, Config(), brain, store, tmp_path / "thumbs")
    async with TestClient(TestServer(ui.app)) as c:
        yield c


def as_user(user):
    return {"X-Remote-User-Id": user, "X-MyBrain-Upload": "1"}


async def test_upload_and_show(client, brain, store):
    form = FormData()
    form.add_field("note", "from the phone")
    form.add_field("file", b"<script>alert(1)</script>", filename="page.html", content_type="text/html")
    form.add_field("file", b"%PDF-1.4", filename="scan.pdf", content_type="application/octet-stream")
    response = await client.post("/api/upload", data=form, headers=as_user("u-ron"))
    assert response.status == 200, await response.text()
    html, pdf = (await response.json())["ids"]
    assert store.get(html)["note"] == store.get(pdf)["note"] == "from the phone"

    shown = await client.get(f"/files/{html}", headers=as_user("u-ron"))
    assert shown.status == 200 and shown.headers["Content-Type"].startswith("text/plain")
    assert (
        "sandbox" in shown.headers["Content-Security-Policy"] and shown.headers["X-Content-Type-Options"] == "nosniff"
    )
    assert shown.headers["Content-Disposition"].startswith("inline")
    shown = await client.get(f"/files/{pdf}?download=1", headers=as_user("u-ron"))
    assert shown.headers["Content-Type"] == "application/pdf"
    assert shown.headers["Content-Disposition"] == "attachment; filename*=UTF-8''scan.pdf"
    # Private: nobody else gets it
    assert (await client.get(f"/files/{pdf}", headers=as_user("u-anne"))).status == 404


async def test_upload_needs_the_pages_own_header(client):
    form = FormData()
    form.add_field("file", b"x", filename="a.txt")
    response = await client.post("/api/upload", data=form, headers={"X-Remote-User-Id": "u-ron"})
    assert response.status == 415
    form = FormData(default_to_multipart=True)
    form.add_field("note", "no file")
    assert (await client.post("/api/upload", data=form, headers=as_user("u-ron"))).status == 400


async def test_too_large_is_refused_and_leaves_nothing(client, brain, monkeypatch):
    monkeypatch.setattr(files, "MAX_FILE_BYTES", 10)
    form = FormData()
    form.add_field("file", b"x" * 11, filename="big.bin")
    assert (await client.post("/api/upload", data=form, headers=as_user("u-ron"))).status == 413
    await asyncio.sleep(0)
    assert not list(brain.files_dir.glob("*"))
