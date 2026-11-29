"""Tests for MyBrain: links, sorting, the database and what happens to a share. No network."""

import asyncio
import datetime as dt
import time

import pytest

from src import agenda, classify, dates, urls
from src.brain import Brain
from src.config import DEFAULT_CATEGORIES, Config
from src.fetch import FetchError, Page, parse_html, reddit_from_link
from src.ha import HAError
from src.store import Store, fts_query


# ----------------------------------------------------------------------
# Links
# ----------------------------------------------------------------------
def test_find_urls_strips_sentence_punctuation():
    text = "Look at https://example.com/a?b=1, and (https://en.wikipedia.org/wiki/Foo_(bar)). Also https://x.y/z."
    assert urls.find_urls(text) == [
        "https://example.com/a?b=1",
        "https://en.wikipedia.org/wiki/Foo_(bar)",
        "https://x.y/z",
    ]


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("https://www.Example.com/page/?utm_source=x&id=3#top", "https://example.com/page?id=3"),
        ("https://youtu.be/dQw4w9WgXcQ?si=abc", "https://www.youtube.com/watch?v=dQw4w9WgXcQ"),
        ("https://m.youtube.com/watch?v=dQw4w9WgXcQ&feature=share", "https://youtube.com/watch?v=dQw4w9WgXcQ"),
        ("https://twitter.com/user/status/1?s=46&t=abc", "https://x.com/user/status/1"),
        ("https://old.reddit.com/r/a/comments/b/c/?share_id=1", "https://www.reddit.com/r/a/comments/b/c"),
        # Shops: the product, not how you got there
        (
            "https://nl.aliexpress.com/item/1005013380622727.html?spm=a2g0n.productlist.0.0&aff_trace_key=cc39"
            "&algo_pvid=db29&pdp_npi=6%40dis%21EUR&search_p4p_id=2026",
            "https://www.aliexpress.com/item/1005013380622727.html?gatewayAdapt=glo2nld",
        ),
        ("https://m.aliexpress.com/item/1005013380622727.html", "https://aliexpress.com/item/1005013380622727.html"),
        (
            "https://www.amazon.nl/Some-Product-Title/dp/B0D1XD1ZV3/ref=sr_1_3?crid=2X&keywords=x&qid=17&sr=8-3",
            "https://amazon.nl/dp/B0D1XD1ZV3",
        ),
        ("https://www.amazon.nl/gp/product/B0D1XD1ZV3?psc=1", "https://www.amazon.nl/dp/B0D1XD1ZV3/"),
        (
            "https://www.bol.com/nl/nl/p/airpods/9300000188754541/?bltgh=abc&cid=1",
            "https://bol.com/nl/nl/p/airpods/9300000188754541",
        ),
    ],
)
def test_normalize_makes_the_same_link_the_same(a, b):
    assert urls.normalize(a) == urls.normalize(b)


def test_normalize_keeps_what_matters():
    # A YouTube timestamp and a GitHub ref are part of what was shared
    assert "t=42" in urls.normalize("https://www.youtube.com/watch?v=x&t=42")
    assert "ref=main" in urls.normalize("https://github.com/a/b/blob/x?ref=main")
    # Two products are two products, and the same ASIN in another Amazon country is another shop
    assert urls.normalize("https://aliexpress.com/item/1.html") != urls.normalize("https://aliexpress.com/item/2.html")
    assert urls.normalize("https://amazon.nl/dp/B0D1XD1ZV3") != urls.normalize("https://amazon.de/dp/B0D1XD1ZV3")
    # Only shops lose their query: elsewhere it can be the page itself
    assert "id=3" in urls.normalize("https://example.com/page?id=3")


@pytest.mark.parametrize(
    ("url", "caller", "source"),
    [
        ("https://www.reddit.com/r/x/comments/1/y", "", "reddit"),
        ("https://x.com/a/status/1", "", "x"),
        ("https://gist.github.com/a/1", "", "github"),
        ("https://foo.substack.com/p/bar", "", "substack"),
        ("https://example.com", "com.reddit.frontpage", "reddit"),
        ("https://example.com", "", "web"),
        (None, "com.google.android.keep", "keep"),
        (None, "", "note"),
    ],
)
def test_source_of(url, caller, source):
    assert urls.source_of(url, caller) == source


def test_private_hosts_are_not_fetched():
    for host in ("localhost", "192.168.2.1", "10.0.0.5", "homeassistant", "nas.local", "::1", "172.30.32.2"):
        assert urls.is_private_host(host), host
    for host in ("example.com", "8.8.8.8"):
        assert not urls.is_private_host(host), host


def test_short_links():
    assert urls.is_short_link("https://t.co/abc")
    assert urls.is_short_link("https://www.reddit.com/r/homeassistant/s/AbC123")
    assert not urls.is_short_link("https://www.reddit.com/r/homeassistant/comments/1/x")
    assert urls.is_short_link("https://a.aliexpress.com/_mKqWxyz")
    assert urls.is_short_link("https://amzn.eu/d/abc")


# ----------------------------------------------------------------------
# Reading pages
# ----------------------------------------------------------------------
PAGE = """<html><head><title>Fallback</title>
<meta property="og:title" content="The &amp; title">
<meta property="og:image" content="/img/cover.jpg">
<meta name="description" content="A page about pasta.">
<script type="application/ld+json">{"@type": "Article", "author": {"name": "Jane"}, "datePublished": "2026-01-02"}</script>
</head><body><nav><p>Menu menu</p></nav>
<article><p>First paragraph of the article, long enough to count as the article text when it is all
there is on the page, which it is here, and then some more words to get past four hundred characters.
Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor incididunt ut labore et
dolore magna aliqua. Ut enim ad minim veniam, quis nostrud exercitation ullamco laboris nisi ut aliquip.</p>
<p>Second paragraph.</p></article><footer><p>Copyright</p></footer></body></html>"""


def test_parse_html():
    page = parse_html("https://example.com/a/b", PAGE)
    assert page.title == "The & title"
    assert page.image == "https://example.com/img/cover.jpg"
    assert page.description == "A page about pasta."
    assert page.author == "Jane"
    assert page.published == "2026-01-02"
    assert "Second paragraph." in page.text
    assert "Menu" not in page.text and "Copyright" not in page.text


def test_reddit_from_link():
    page = reddit_from_link("https://www.reddit.com/r/homeassistant/comments/1abc/my_energy_dashboard/")
    assert page.title == "My energy dashboard"
    assert page.detail == "r/homeassistant"


# ----------------------------------------------------------------------
# Sorting
# ----------------------------------------------------------------------
def test_rules_use_subreddit_and_words():
    cats = DEFAULT_CATEGORIES
    assert classify.by_rules({"detail": "r/homeassistant", "title": "x"}, cats).category == "Home Assistant"
    assert classify.by_rules({"title": "Best sourdough recipe ever"}, cats).category == "Recipes & Food"
    # Whole words only: "rapid" holds "api", "taxi" holds "tax"
    assert classify.by_rules({"title": "A rapid taxi"}, cats).category == "Other"
    assert classify.by_rules({"source": "shop", "title": "x"}, cats).purpose == "buy"
    assert classify.by_rules({"source": "keep", "note": "todo: call the plumber"}, cats).purpose == "todo"


def test_rules_only_use_configured_categories():
    assert classify.by_rules({"title": "zigbee coordinator"}, ["Tech", "Other"]).category == "Other"


def test_ai_answer_is_checked():
    fallback = classify.Sorting(category="Tech", tags=["a"], purpose="read", priority=1)
    result = classify.from_ai(
        {
            "category": "home assistant",
            "tags": ["#Smart Home", "smart-home", ""],
            "purpose": "nonsense",
            "priority": "high",
        },
        DEFAULT_CATEGORIES,
        fallback,
    )
    assert result.category == "Home Assistant"
    assert result.tags == ["smart-home"]
    assert result.purpose == "read"
    assert result.priority == 2
    assert classify.from_ai({"category": "Made up"}, DEFAULT_CATEGORIES, fallback).category == "Tech"


def test_config_categories():
    config = Config.from_options({"categories": ["Work", "work", " Fun "]})
    assert config.categories == ["Work", "Fun", "Other"]
    with pytest.raises(ValueError):
        Config.from_options({"ai_task_entity": "conversation.openai"})


# ----------------------------------------------------------------------
# The database
# ----------------------------------------------------------------------
@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "test.db")
    yield s
    s.close()


def test_fts_query_never_breaks():
    assert fts_query('energy "solar panel" AND (x') == '"energy"* AND "solar panel" AND "AND"* AND "x"*'
    assert fts_query("  ") == ""


def test_search_and_facets(store):
    a = store.add(
        {
            "kind": "link",
            "url": "https://a",
            "url_key": "a",
            "title": "Solar panels on the roof",
            "category": "Home & DIY",
            "tags": ["solar"],
        }
    )
    store.add(
        {
            "kind": "note",
            "title": "Pasta",
            "note": "Cook pasta with zucchini",
            "category": "Recipes & Food",
            "status": "done",
        }
    )
    store.update(a, {"text": "The inverter reads twelve panels"})
    assert [i["id"] for i in store.search(q="inverter")["items"]] == [a]
    assert store.search(q="zucch")["total"] == 1  # prefix
    assert store.search(q="zucch", status="open")["total"] == 0
    assert store.search(tag="solar")["total"] == 1
    facets = store.search()["facets"]
    assert facets["status"] == {"inbox": 1, "done": 1}
    stats = store.stats(30)
    assert stats["counts"]["total"] == 2
    assert {t["name"] for t in stats["tags"]} == {"solar"}


def test_delete_keeps_the_index_right(store):
    a = store.add({"kind": "note", "title": "Unique words here"})
    store.delete(a)
    assert store.search(q="unique")["total"] == 0


# ----------------------------------------------------------------------
# What happens to a share
# ----------------------------------------------------------------------
class FakeHA:
    available = True
    connected = True
    version = "test"

    def __init__(self, ai=True):
        self.ai = ai
        self.asked = []

    async def device_name(self, device_id):
        return {"dev1": "Pixel"}.get(device_id, "")

    async def people(self):
        return {"u-ron": "Ron", "u-anne": "Anne"}

    async def generate_data(self, entity_id, instructions, structure):
        self.asked.append(instructions)
        if self.ai == "broken":
            raise HAError("quota")
        return {"category": "Tech", "tags": ["python"], "purpose": "try", "priority": "high", "summary": "Sum."}


class FakeFetcher:
    def __init__(self, tmp_path, pages):
        self.thumb_dir = tmp_path / "thumbs"
        self.pages = pages

    async def read(self, url):
        page = self.pages.get(url)
        if isinstance(page, Exception):
            raise page
        return page or Page(url=url, title="A page")

    async def thumbnail(self, image_url, name):
        return ""


@pytest.fixture
def brain(tmp_path, store):
    def make(ai=True, pages=None):
        # The AI sorts only when an AI Task entity is set in the options
        config = Config(ai_task_entity="ai_task.test") if ai else Config()
        return Brain(config, store, FakeHA(ai), FakeFetcher(tmp_path, pages or {}))

    return make


async def run_queue(b: Brain):
    while not b.queue.empty():
        item_id, fetch = b.queue.get_nowait()
        await b.process(item_id, fetch)
        b._queued.discard(item_id)


async def test_share_of_a_link_is_read_and_sorted(brain, store):
    b = brain(pages={"https://example.com/p": Page(url="https://example.com/p", title="Python tips", text="body")})
    await b.on_share(
        {"url": "", "text": "Python tips https://example.com/p", "caller": "com.android.chrome", "device_id": "dev1"}
    )
    await run_queue(b)
    item = store.search()["items"][0]
    assert item["title"] == "Python tips"
    assert item["note"] == ""  # the shared text only repeated the title
    assert item["category"] == "Tech" and item["sorted_by"] == "ai" and item["priority"] == 2
    assert store.get(item["id"])["extra"]["device"] == "Pixel"


async def test_same_link_twice_is_one_item_back_in_the_inbox(brain, store):
    b = brain(ai=False)
    [first] = await b.add(text="https://example.com/x?utm_source=a")
    await run_queue(b)
    store.update(first, {"status": "done"})
    [again] = await b.add(text="https://www.example.com/x/ remember this")
    assert again == first
    item = store.get(first)
    assert item["shares"] == 2 and item["status"] == "inbox" and "remember this" in item["note"]


async def test_short_link_to_a_saved_page_is_merged(brain, store):
    pages = {"https://t.co/abc": Page(url="https://example.com/long", title="Long")}
    b = brain(ai=False, pages=pages)
    [first] = await b.add(text="https://example.com/long")
    [short] = await b.add(text="https://t.co/abc")
    await run_queue(b)
    assert store.get(short) is None
    assert store.get(first)["shares"] == 2


async def test_text_without_a_link_is_a_note(brain, store):
    b = brain(ai=False)
    await b.on_share({"text": "todo: buy milk", "caller": "com.google.android.keep"})
    await run_queue(b)
    item = store.search()["items"][0]
    assert item["kind"] == "note" and item["source"] == "keep" and item["purpose"] == "todo"
    assert b.last_share["items"] == [item["id"]]


async def test_unreadable_page_is_kept(brain, store):
    b = brain(ai=False, pages={"https://gone.example/": FetchError("the page is gone (404)", dead=True)})
    await b.add(text="https://gone.example/")
    await run_queue(b)
    item = store.search()["items"][0]
    assert item["fetch_state"] == "dead" and item["sorted_by"] == "rules"


async def test_failing_ai_backs_off_and_the_items_wait_for_it(brain, store):
    b = brain(ai="broken")
    await b.add(text="first note")
    await b.add(text="second note")
    await run_queue(b)
    # Not sorted by the rules: both wait, and the AI was asked once, not once per item
    assert {i["sorted_by"] for i in store.search()["items"]} == {""}
    assert len(b._ai_waiting) == 2 and len(b.ha.asked) == 1
    assert b.ai["delay"] == 30

    # Failing again doubles the wait, up to 15 minutes
    b.ai["retry_at"] = 0
    await b.process(min(b._ai_waiting), False)
    assert b.ai["delay"] == 60
    b.ai["delay"] = 800
    b.ai["retry_at"] = 0
    await b.process(min(b._ai_waiting), False)
    assert b.ai["delay"] == 900

    # The AI answers again: the waiting items are sorted by it, and the wait starts over
    b.ha.ai = True
    b.ai["retry_at"] = 0
    for item_id in sorted(b._ai_waiting):
        b._ai_waiting.discard(item_id)
        await b.process(item_id, False)
    assert {i["sorted_by"] for i in store.search()["items"]} == {"ai"}
    assert b.ai["delay"] == 0 and not b.ai["error"]


async def test_edit_checks_values_and_logs(brain, store):
    b = brain(ai=False)
    [item_id] = await b.add(text="a note")
    with pytest.raises(ValueError):
        await b.edit(item_id, {"status": "gone"})
    with pytest.raises(ValueError):
        await b.edit(item_id, {"category": "Not a category"})
    item = await b.edit(item_id, {"status": "done", "tags": "One, two two", "priority": 2})
    assert item["status"] == "done" and item["tags"] == ["one", "two"] and item["sorted_by"] == "you"
    assert item["done_at"] <= time.time()
    assert [e["what"] for e in item["history"]][:2] == ["edited", "done"]


# ----------------------------------------------------------------------
# Dates and the calendar
# ----------------------------------------------------------------------
def test_dates_clean():
    assert dates.clean("2026-12-01") == "2026-12-01"
    assert dates.clean("2026-12-01 19:30:00") == "2026-12-01T19:30"
    assert dates.clean("") == ""
    for bad in ("tomorrow", "2026-13-01", "01-12-2026"):
        with pytest.raises(ValueError):
            dates.clean(bad)
    assert dates.event_span("2026-12-01", "happens_on") == ("2026-12-01", "2026-12-02")
    assert dates.event_span("2026-12-01T19:30", "due") == ("2026-12-01T19:30:00", "2026-12-01T20:00:00")


def test_ai_dates_must_be_plausible():
    fallback = classify.Sorting()
    today = dt.date.today()
    soon = (today + dt.timedelta(days=10)).isoformat()
    result = classify.from_ai({"due_date": soon, "happens_on": "1999-01-01"}, DEFAULT_CATEGORIES, fallback)
    assert result.due == soon and result.happens_on == ""


def test_calendar_plan_creates_updates_deletes_and_leaves_others_alone():
    items = [
        {"id": 1, "title": "Concert", "url": "https://x", "happens_on": "2026-12-12T20:00", "due": ""},
        {"id": 2, "title": "Offer", "url": "", "note": "cheap", "due": "2026-12-05", "happens_on": ""},
    ]
    wanted = agenda.wanted_events(items)
    assert wanted["mybrain:2:due"]["summary"] == "\u23f0 Offer"
    existing = [
        # item 1, right already (the API gives a time with its zone)
        {
            "uid": "a",
            "summary": "Concert",
            "description": wanted["mybrain:1:happens_on"]["description"],
            "start": {"dateTime": "2026-12-12T20:00:00+01:00"},
            "end": {"dateTime": "2026-12-12T21:00:00+01:00"},
        },
        # item 2 with an old date: update
        {
            "uid": "b",
            "summary": "x",
            "description": "mybrain:2:due",
            "start": {"date": "2026-12-01"},
            "end": {"date": "2026-12-02"},
        },
        # an item that is gone: delete
        {
            "uid": "c",
            "summary": "old",
            "description": "mybrain:9:due",
            "start": {"date": "2026-12-01"},
            "end": {"date": "2026-12-02"},
        },
        # someone else's event: untouched
        {
            "uid": "d",
            "summary": "Dentist",
            "description": "",
            "start": {"date": "2026-12-01"},
            "end": {"date": "2026-12-02"},
        },
    ]
    calls = agenda.plan(wanted, existing, "calendar.mybrain")
    assert [(c["type"].split("/")[-1], c.get("uid")) for c in calls] == [("update", "b"), ("delete", "c")]
    assert agenda.plan(wanted, [], "calendar.mybrain")[0]["type"] == "calendar/event/create"


def test_next_up_puts_overdue_first():
    today = dt.date(2026, 12, 1)
    items = [
        {"id": 1, "title": "Later thing", "happens_on": "2026-12-20", "due": ""},
        {"id": 2, "title": "Late", "due": "2026-11-28", "happens_on": ""},
        {"id": 3, "title": "Soon", "due": "", "happens_on": "2026-12-03"},
    ]
    result = agenda.next_up(items, today)
    assert result["state"] == "Late" and result["attributes"]["days"] == -3
    assert result["attributes"]["overdue"] == 1
    assert [u["title"] for u in result["attributes"]["upcoming"]] == ["Soon", "Later thing"]
    assert agenda.next_up([], today)["state"] == "nothing planned"


async def test_dates_are_edited_and_listed(brain, store):
    b = brain(ai=False)
    [item_id] = await b.add(text="concert tickets")
    with pytest.raises(ValueError):
        await b.edit(item_id, {"due": "friday"})
    item = await b.edit(item_id, {"happens_on": "2026-12-12T20:00"})
    assert item["happens_on"] == "2026-12-12T20:00"
    assert item["history"][0]["what"] == "dated"
    assert [i["id"] for i in store.dated_open()] == [item_id]
    assert store.search(dated=True)["total"] == 1
    await b.edit(item_id, {"status": "done"})
    assert store.dated_open() == []


# ----------------------------------------------------------------------
# Users: own items, private by default, shared when marked
# ----------------------------------------------------------------------
async def test_each_user_has_their_own_items(brain, store):
    b = brain(ai=False)
    [ron] = await b.add(text="https://example.com/a", owner="u-ron")
    [anne] = await b.add(text="https://example.com/a", owner="u-anne")
    assert ron != anne  # the same link is a separate item per user
    [again] = await b.add(text="https://example.com/a?utm_source=x", owner="u-anne")
    assert again == anne
    # Private until shared
    assert store.get(anne)["private"] == 1
    assert store.search(viewer="u-ron", whose="everyone")["total"] == 1
    await b.edit(anne, {"private": False}, "u-anne")
    assert [i["id"] for i in store.search(viewer="u-ron")["items"]] == [ron]
    assert {i["id"] for i in store.search(viewer="u-ron", whose="everyone")["items"]} == {ron, anne}
    assert [i["id"] for i in store.search(viewer="u-ron", whose="user:u-anne")["items"]] == [anne]
    assert store.counts("u-anne")["total"] == 1


async def test_private_items_stay_private(brain, store):
    b = brain(ai=False)
    [secret] = await b.add(text="a surprise for Ron", owner="u-anne")
    await b.edit(secret, {"private": False}, "u-anne")
    assert store.search(viewer="u-ron", whose="everyone")["total"] == 1
    await b.edit(secret, {"private": True}, "u-anne")
    assert store.search(viewer="u-ron", whose="everyone")["total"] == 0
    assert store.search(viewer="u-ron", whose="user:u-anne")["total"] == 0
    assert store.search(viewer="u-anne", whose="user:u-anne")["total"] == 1
    assert store.household("u-ron") == []
    assert not Store.visible(store.get(secret), "u-ron")
    with pytest.raises(LookupError):
        await b.copy(secret, "u-ron")


async def test_only_the_owner_changes_an_item(brain, store):
    b = brain(ai=False)
    [item_id] = await b.add(text="https://example.com/b", owner="u-anne")
    await b.edit(item_id, {"private": False}, "u-anne")
    for attempt in (
        b.edit(item_id, {"status": "done"}, "u-ron"),
        b.delete(item_id, "u-ron"),
        b.again(item_id, "resort", "u-ron"),
    ):
        with pytest.raises(PermissionError):
            await attempt
    await b.opened(item_id, "u-ron")
    assert store.get(item_id)["opened_at"] is None  # browsing isn't opening
    [copy] = await b.copy(item_id, "u-ron")
    assert store.get(copy)["owner"] == "u-ron" and store.get(copy)["url"] == "https://example.com/b"
    # Items of nobody (an app that doesn't know its users) are everybody's
    [shared] = await b.add(text="a note")
    await b.edit(shared, {"status": "later"}, "u-ron")


async def test_share_belongs_to_the_phones_user(brain, store):
    b = brain(ai=False)
    await b.on_share({"text": "https://example.com/c"}, "u-anne")
    assert store.search(viewer="u-anne")["items"][0]["owner"] == "u-anne"
    assert store.stats(30, "u-anne")["counts"]["total"] == 1
    assert store.stats(30, "u-ron")["counts"]["total"] == 0
    assert [e["what"] for e in store.history("u-anne")] == ["saved"]
    assert store.history("u-ron") == []


def test_entity_names_per_user(store):
    users = {"u-ron": "Ron", "u-anne": "Anne-Marie"}
    a = agenda.Agenda(Config(), store, None, users)
    assert a.suffix("u-anne") == "_anne_marie"
    assert a.calendar_of("u-ron") == "calendar.mybrain_ron"
    assert a.calendar_of("") == "" and a.suffix("") == ""
    assert a.for_user("u-ron")["next_sensor"] == "sensor.mybrain_next_ron"
    events = agenda.wanted_events(
        [{"id": 1, "title": "Trip", "owner": "u-anne", "due": "", "happens_on": "2026-12-01"}], users
    )
    assert events["mybrain:1:happens_on"]["summary"] == "Trip (Anne-Marie)"


async def test_share_by_default_option(tmp_path, store):
    b = Brain(Config(share_by_default=True), store, FakeHA(False), FakeFetcher(tmp_path, {}))  # no AI
    [item_id] = await b.add(text="for everyone", owner="u-anne")
    assert store.get(item_id)["private"] == 0
    assert Config.from_options({}).share_by_default is False


async def test_the_ai_is_the_one_in_the_options(brain, store):
    b = brain(ai=False)
    assert b.ai_entity() is None  # nothing set: the rules sort, nothing is asked
    await b.add(text="a note")
    await run_queue(b)
    assert b.ha.asked == [] and store.search()["items"][0]["sorted_by"] == "rules"
    b.config.ai_task_entity = "ai_task.deepseek"
    assert b.ai_entity() == "ai_task.deepseek"


async def test_names_come_from_the_person_entities(brain, store):
    b = brain(ai=False)
    await b.on_share({"text": "hi", "device_id": "dev1"}, "u-anne")
    assert b.users["u-anne"] == "Anne"
    assert b.last_share["device"] == "Pixel"


def test_pictures_are_asked_for_in_a_format_pillow_reads():
    # AliExpress' image server answers "image/avif" first in the list with AVIF, which Pillow can't open
    from src.fetch import IMAGE_ACCEPT

    assert "avif" not in IMAGE_ACCEPT
    assert IMAGE_ACCEPT.startswith("image/webp")


def test_extension_zip_matches_the_folder():
    # The download in the docs must be what is in browser-extension/: run tools/make_extension_zip.py
    import zipfile

    from tools.make_extension_zip import FOLDER, SOURCE, TARGET, extension_files

    with zipfile.ZipFile(TARGET) as z:
        packed = {n: z.read(n) for n in z.namelist()}
    folder = {f"{FOLDER}/{p.relative_to(SOURCE).as_posix()}": p.read_bytes() for p in extension_files()}
    assert packed.keys() == folder.keys(), "files differ: run python3 -m tools.make_extension_zip"
    assert packed == folder, "contents differ: run python3 -m tools.make_extension_zip"


async def test_delete_all_takes_only_your_own_items(brain, store, tmp_path):
    b = brain()
    [mine] = await b.add(text="https://example.com/mine", owner="u-ron")
    await b.add(text="a note of mine", owner="u-ron")
    [theirs] = await b.add(text="https://example.com/theirs", owner="u-anne")
    thumb = tmp_path / "thumbs" / "x.webp"
    thumb.parent.mkdir(exist_ok=True)
    thumb.write_bytes(b"x")
    store.update(mine, {"image": "x.webp"})

    assert await b.delete_all("u-ron") == 2
    assert store.search(viewer="u-ron")["total"] == 0
    assert store.get(theirs)
    assert not thumb.exists()
    assert not any(e["what"] == "saved" for e in store.history("u-ron", 50, None) if e.get("owner") == "u-ron")
    with pytest.raises(PermissionError):
        await b.delete_all("")  # an unknown viewer would otherwise take everyone's ownerless items


async def test_retry_loop_hands_the_waiting_items_back_after_the_pause(brain, store):
    b = brain(ai="broken")
    [item_id] = await b.add(text="a note")
    await run_queue(b)
    assert b._ai_waiting == {item_id}
    b.ai["retry_at"] = time.time() + 0.2  # a short pause instead of 30 s
    loop = asyncio.create_task(b._ai_retry_loop())
    try:
        await asyncio.sleep(0.05)
        assert b.queue.empty()  # still paused
        await asyncio.sleep(0.3)
        assert b.queue.get_nowait() == (item_id, False)  # back to a worker, without reading the page again
        assert not b._ai_waiting
    finally:
        loop.cancel()


def test_surprise_me_picks_one_of_those_that_match(store):
    for n in range(20):
        store.add({"kind": "note", "title": f"note {n}", "note": "garden" if n % 2 else "kitchen", "owner": "u-ron"})
    store.add({"kind": "note", "title": "someone else's", "note": "garden", "owner": "u-anne", "private": 1})
    picks = {store.search(viewer="u-ron", q="garden", sort="random", limit=1)["items"][0]["title"] for _ in range(40)}
    assert len(picks) > 1  # not always the same one
    assert all(int(t.split()[1]) % 2 for t in picks)  # only matching items, and only your own


def test_mind_map_counts_tags_and_latest_per_category(store):
    for n in range(5):
        store.add(
            {
                "kind": "note",
                "title": f"tech {n}",
                "category": "Tech",
                "tags": ["python", "ai"] if n % 2 else ["python"],
                "owner": "u-ron",
            }
        )
    store.add({"kind": "note", "title": "work", "category": "Work", "tags": ["planning"], "owner": "u-ron"})
    store.add({"kind": "note", "title": "anne's", "category": "Tech", "owner": "u-anne", "private": 1})
    result = store.mind_map("u-ron", per_category=3)
    cats = {c["name"]: c for c in result["categories"]}
    assert result["total"] == 6 and cats["Tech"]["n"] == 5 and cats["Work"]["n"] == 1
    assert [t["name"] for t in cats["Tech"]["tags"]] == ["python", "ai"]
    assert len(cats["Tech"]["items"]) == 3  # the latest few, for the beads
    assert all(i["title"].startswith("tech") for i in cats["Tech"]["items"])  # never someone else's private item


def test_search_takes_several_categories(store):
    for cat in ("Tech", "Work", "News"):
        store.add({"kind": "note", "title": cat, "category": cat, "owner": "u-ron"})
    assert store.search(viewer="u-ron", category=["Tech", "Work"])["total"] == 2
    assert store.search(viewer="u-ron", category=["News"])["total"] == 1
    assert store.search(viewer="u-ron", category="News")["total"] == 1
