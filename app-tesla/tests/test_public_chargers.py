"""Public chargers: NDW's data read carefully, watched chargers kept, notifications only on a change."""

import asyncio
import contextlib
import json
from datetime import datetime

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src import public_chargers as pc
from src.config import Config
from src.ha_client import HAClientError
from src.public_chargers import NdwClient, NdwError, PublicChargers, check_bbox, parse_location
from src.webui import WebUI


def feature(location_id="NL-ALL-1", lat=52.37, lon=4.89, available=1, total=2, **properties):
    return {
        "type": "Feature",
        "id": location_id,
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
        "properties": {
            "address": "Kade 1",
            "last_updated": "2026-12-04T07:25:46Z",
            "operator_name": "Allego",
            "availabilities": [
                {
                    "available": available,
                    "total": total,
                    "connector_type": "IEC_62196_T2",
                    "power_max": 11040.0,
                    "power_type": "AC3",
                }
            ],
            **properties,
        },
    }


class FakeNdw:
    """NDW's endpoint: answers what `self.answer` says, counts the requests."""

    def __init__(self):
        self.features = [feature()]
        self.status = 200
        self.raw = None
        self.requests = []

    async def handle(self, request):
        self.requests.append(dict(request.query))
        if self.raw is not None:
            return web.Response(text=self.raw, status=self.status)
        return web.json_response({"type": "FeatureCollection", "features": self.features}, status=self.status)


class FakeHA:
    available = True

    def __init__(self):
        self.calls = []
        self.events = []
        self.fail = False
        self.services = ["notify.mobile_app_pixel", "notify.persistent_notification"]

    async def call_service(self, domain, service, data):
        if self.fail:
            raise HAClientError("HTTP 400: Service not found")
        self.calls.append((domain, service, data))

    async def fire_event(self, event_type, data):
        self.events.append((event_type, data))

    async def get_notify_services(self):
        return list(self.services)


@contextlib.asynccontextmanager
async def fake_ndw():
    fake = FakeNdw()
    app = web.Application()
    app.router.add_get("/features", fake.handle)
    async with TestServer(app) as server:
        client = NdwClient(str(server.make_url("/features")))
        try:
            yield fake, client
        finally:
            await client.close()


def run(scenario):
    """This project's tests run their async parts with asyncio.run, without a pytest plugin."""

    async def wrapped():
        async with fake_ndw() as ndw:
            await scenario(*ndw)

    asyncio.run(wrapped())


def test_parse_location_reads_what_it_needs_and_skips_rubbish():
    location = parse_location(feature(available=0, total=2))
    assert location["id"] == "NL-ALL-1" and location["operator"] == "Allego" and location["state"] == "taken"
    assert location["lat"] == 52.37 and location["power_kw"] == 11.0 and not location["dc"]
    assert location["updated_ts"] == datetime.fromisoformat("2026-12-04T07:25:46+00:00").timestamp()
    assert parse_location(feature(available=5, total=2))["available"] == 2  # never more free than there are
    assert parse_location(feature(total=0, available=0))["state"] == "unknown"
    for bad in (None, {}, {"id": "x"}, feature(lat="north"), feature(lat=200), feature(location_id="<script>")):
        assert parse_location(bad) is None
    broken = feature()
    broken["properties"]["availabilities"] = ["junk", {"total": "two"}]
    assert parse_location(broken)["total"] == 0


def test_bbox_is_checked():
    assert check_bbox(4.88, 52.36, 4.9, 52.37, 0.08) == (4.88, 52.36, 4.9, 52.37)
    for box in ((4.9, 52.36, 4.88, 52.37), (4.0, 52.0, 4.5, 52.1), (float("nan"), 52, 4.9, 52.1), (4.8, 95, 4.9, 96)):
        with pytest.raises(ValueError):
            check_bbox(*box, 0.08)


def test_ndw_errors_are_explained():
    async def scenario(fake, client):
        assert [loc["id"] for loc in await client.area(4.88, 52.36, 4.9, 52.37)] == ["NL-ALL-1"]
        assert fake.requests[-1]["bbox"] == "4.88,52.36,4.9,52.37"
        for status, raw, words in (
            (500, None, "answered 500"),
            (429, None, "slow down"),
            (200, "<html>", "isn't JSON"),
            (200, "[]", "no list"),
        ):
            fake.status, fake.raw = status, raw
            with pytest.raises(NdwError, match=words):
                await client.area(4.88, 52.36, 4.9, 52.37)
        unreachable = NdwClient("http://127.0.0.1:9/features")
        with pytest.raises(NdwError, match="could not be reached"):
            await unreachable.area(4.88, 52.36, 4.9, 52.37)
        await unreachable.close()

    run(scenario)


def test_watch_checks_ndw_and_is_kept(tmp_path):
    async def scenario(fake, client):
        path = tmp_path / "chargers.json"
        chargers = PublicChargers(FakeHA(), client, path)
        with pytest.raises(LookupError):
            await chargers.watch("NL-ALL-404", 52.37, 4.89)
        with pytest.raises(ValueError):
            await chargers.watch("NL-ALL-1", "north", 4.89)
        watched = await chargers.watch("NL-ALL-1", 52.3701, 4.8901, "By the canal")
        assert watched["label"] == "By the canal" and watched["state"] == "free" and watched["available"] == 1
        with pytest.raises(ValueError, match="already"):
            await chargers.watch("NL-ALL-1", 52.37, 4.89)
        chargers.update("NL-ALL-1", notify="free")
        chargers.set_notify_service("notify.mobile_app_pixel")
        with pytest.raises(ValueError):
            chargers.set_notify_service("light.turn_on")
        with pytest.raises(ValueError):
            chargers.update("NL-ALL-1", notify="sometimes")

        again = PublicChargers(FakeHA(), client, path)
        assert again.notify_service == "notify.mobile_app_pixel"
        assert again.watched == [
            {"id": "NL-ALL-1", "lat": 52.37, "lon": 4.89, "name": "By the canal", "notify": "free"}
        ]
        again.unwatch("NL-ALL-1")
        assert PublicChargers(FakeHA(), client, path).watched == []

    run(scenario)


def test_a_broken_file_starts_empty(tmp_path):
    path = tmp_path / "chargers.json"
    path.write_text("{not json")
    assert PublicChargers(FakeHA(), NdwClient(), path).watched == []
    path.write_text(
        json.dumps(
            {
                "notify_service": "rm -rf",
                "watched": [{"id": "ok-1", "lat": 52, "lon": 4}, {"id": "<b>", "lat": 1, "lon": 1}],
            }
        )
    )
    chargers = PublicChargers(FakeHA(), NdwClient(), path)
    assert chargers.notify_service == "" and [w["id"] for w in chargers.watched] == ["ok-1"]


def test_notifications_only_on_a_change_and_as_asked(tmp_path):
    async def scenario(fake, client):
        ha = FakeHA()
        chargers = PublicChargers(ha, client, tmp_path / "c.json")
        chargers.set_notify_service("notify.mobile_app_pixel")
        await chargers.watch("NL-ALL-1", 52.37, 4.89)  # free: the starting point, no notification

        await chargers.poll()
        assert ha.calls == [] and ha.events == []

        fake.features = [feature(available=0)]
        await chargers.poll()
        ((domain, service, data),) = ha.calls
        assert (domain, service) == ("notify", "mobile_app_pixel") and "Kade 1 is taken" in data["title"]
        assert data["data"]["tag"] == "tesla-charger-NL-ALL-1" and "0 of 2 free · Allego" in data["message"]
        assert ha.events[-1][0] == "tesla_public_charger" and ha.events[-1][1]["state"] == "taken"

        chargers.update("NL-ALL-1", notify="taken")
        fake.features = [feature(available=2)]
        await chargers.poll()
        assert len(ha.calls) == 1 and len(ha.events) == 2  # free again: an event, but only "taken" is notified

        # A failing notify service doesn't stop the watching
        ha.fail = True
        chargers.update("NL-ALL-1", notify="both")
        fake.features = [feature(available=0)]
        await chargers.poll()
        assert (
            chargers.summary()["notify_error"].startswith("HTTP 400")
            and chargers.summary()["watched"][0]["state"] == "taken"
        )

    run(scenario)


def test_failures_keep_the_last_state_and_back_off(tmp_path):
    async def scenario(fake, client):
        chargers = PublicChargers(FakeHA(), client, tmp_path / "c.json")
        await chargers.watch("NL-ALL-1", 52.37, 4.89)
        fake.status = 503
        await chargers.poll()
        await chargers.poll()
        view = chargers.summary()["watched"][0]
        assert view["state"] == "free" and "503" in view["error"] and "503" in chargers.error
        assert chargers._failures == 2

        fake.status = 200
        fake.features = []  # gone from NDW's data
        await chargers.poll()
        assert "no longer lists" in chargers.summary()["watched"][0]["error"]
        fake.features = [feature()]
        await chargers.poll()
        assert chargers._failures == 0 and chargers.error == "" and chargers.summary()["watched"][0]["error"] == ""

    run(scenario)


def test_nearby_marks_the_watched_and_caches(tmp_path):
    async def scenario(fake, client):
        chargers = PublicChargers(FakeHA(), client, tmp_path / "c.json")
        await chargers.watch("NL-ALL-1", 52.37, 4.89)
        fake.features = [feature(), feature("NL-ALL-2", lon=4.891)]
        first = await chargers.nearby(4.88, 52.36, 4.9, 52.38)
        assert [(c["id"], c["watched"]) for c in first["chargers"]] == [("NL-ALL-1", True), ("NL-ALL-2", False)]
        asked = len(fake.requests)
        await chargers.nearby(4.88, 52.36, 4.9, 52.38)
        assert len(fake.requests) == asked  # from the cache
        with pytest.raises(ValueError, match="Zoom in"):
            await chargers.nearby(4.0, 52.0, 5.0, 53.0)

    run(scenario)


def test_the_page_api(tmp_path, monkeypatch):
    # The requests come from where Home Assistant's ingress would
    monkeypatch.setattr("src.webui.INGRESS_ADDRESS", "127.0.0.1")

    async def scenario(fake, client):
        ha = FakeHA()
        chargers = PublicChargers(ha, client, tmp_path / "c.json")
        ui = WebUI(0, Config(), None, None, None, None, ha, None, chargers)
        async with TestClient(TestServer(ui.app)) as http:
            assert (await http.get("/api/public-chargers/nearby?bbox=a,b")).status == 400
            assert (await http.get("/api/public-chargers/nearby?bbox=4.88,52.36,4.9,52.37")).status == 200
            answer = await http.post("/api/public-chargers/watch", json={"id": "NL-ALL-1", "lat": 52.37, "lon": 4.89})
            assert answer.status == 200 and (await answer.json())["state"] == "free"
            assert (
                await http.post("/api/public-chargers/watch", json={"id": "NL-ALL-9", "lat": 52.37, "lon": 4.89})
            ).status == 404
            assert (await http.post("/api/public-chargers/update", json={"id": "NL-ALL-1", "notify": 3})).status == 400
            assert (
                await http.post("/api/public-chargers/settings", json={"notify_service": "notify.x y"})
            ).status == 400
            assert (
                await http.post("/api/public-chargers/settings", json={"notify_service": "notify.mobile_app_pixel"})
            ).status == 200
            assert (await http.post("/api/public-chargers/test-notify")).status == 200 and ha.calls
            listed = await (await http.get("/api/public-chargers/notify-services")).json()
            assert listed == {"services": ha.services, "error": ""}
            fake.status = 500
            chargers._nearby_cache.clear()
            assert (await http.get("/api/public-chargers/nearby?bbox=4.80,52.36,4.82,52.37")).status == 502
            summary = await (await http.get("/api/public-chargers")).json()
            assert summary["watched"][0]["id"] == "NL-ALL-1" and summary["notify_service"] == "notify.mobile_app_pixel"
            assert (await http.post("/api/public-chargers/unwatch", json={"id": "NL-ALL-1"})).status == 200
            assert (await http.post("/api/public-chargers/unwatch", json={"id": "NL-ALL-1"})).status == 404

    run(scenario)


def test_a_missing_notify_action_is_explained(tmp_path):
    async def scenario(fake, client):
        ha = FakeHA()
        ha.fail = True
        ha.services = ["notify.mobile_app_pixel_10_pro_xl", "notify.persistent_notification"]
        chargers = PublicChargers(ha, client, tmp_path / "c.json")
        chargers.set_notify_service("notify.pixel_10_pro_xl")
        with pytest.raises(HAClientError, match=r"Did you mean notify\.mobile_app_pixel_10_pro_xl"):
            await chargers.notify("t", "m")
        assert chargers.summary()["notify_error"].startswith("Home Assistant has no action notify.pixel_10_pro_xl")

        chargers.set_notify_service("notify.nothing_like_it")
        with pytest.raises(HAClientError, match="Choose one from the list"):
            await chargers.notify("t", "m")

        # The action exists: the error stays as Home Assistant gave it
        chargers.set_notify_service("notify.persistent_notification")
        with pytest.raises(HAClientError, match="HTTP 400"):
            await chargers.notify("t", "m")

    run(scenario)


def test_the_suggested_action_fits_best():
    services = ["notify.mobile_app_old_phone_backup", "notify.mobile_app_phone", "notify.persistent_notification"]
    assert pc.suggest_service("notify.phone", services) == "notify.mobile_app_phone"
    assert pc.suggest_service("notify.old_phone", services) == "notify.mobile_app_old_phone_backup"
    assert pc.suggest_service("notify.notify", services) is None  # not every action through "notify."
    assert pc.suggest_service("notify.ph", services) is None


def test_a_notification_failing_while_the_action_changes(tmp_path):
    async def scenario(fake, client):
        ha = FakeHA()
        ha.fail = True
        chargers = PublicChargers(ha, client, tmp_path / "c.json")
        chargers.set_notify_service("notify.pixel")

        async def services_while_switching_off():
            chargers.set_notify_service("")  # saved on the page while HA was asked
            return list(ha.services)

        ha.get_notify_services = services_while_switching_off
        with pytest.raises(HAClientError, match=r"Did you mean notify\.mobile_app_pixel"):
            await chargers.notify("t", "m")
        assert chargers.notify_error == ""  # the newer choice starts clean

    run(scenario)


def test_only_a_400_asks_for_the_actions(tmp_path):
    async def scenario(fake, client):
        ha = FakeHA()
        asked = []

        async def unreachable(*args):
            raise HAClientError("TimeoutError: ")

        async def services():
            asked.append(1)
            return []

        ha.call_service, ha.get_notify_services = unreachable, services
        chargers = PublicChargers(ha, client, tmp_path / "c.json")
        chargers.set_notify_service("notify.pixel")
        with pytest.raises(HAClientError, match="TimeoutError"):
            await chargers.notify("t", "m")
        assert asked == []

    run(scenario)


def test_notify_services_leaves_out_send_message(monkeypatch):
    from src.ha_client import HAClient

    async def answer(self, url):
        return [
            {"domain": "light", "services": {"turn_on": {}}},
            {"domain": "notify", "services": {"send_message": {}, "mobile_app_b": {}, "mobile_app_a": {}}},
        ]

    monkeypatch.setattr(HAClient, "_get", answer)
    assert asyncio.run(HAClient().get_notify_services()) == ["notify.mobile_app_a", "notify.mobile_app_b"]


def test_backoff_grows_to_fifteen_minutes():
    delays = [min(pc.POLL_SECONDS * 2 ** (n - 1), pc.BACKOFF_MAX_SECONDS) for n in range(1, 7)]
    assert delays == [60, 120, 240, 480, 900, 900]
