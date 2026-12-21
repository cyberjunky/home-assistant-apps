"""Finding the MQTT broker: it may start after the app, and its login may change."""

import asyncio
import contextlib
from types import SimpleNamespace
from unittest.mock import MagicMock

from src import mqtt as mqtt_module


class LateBroker:
    """Home Assistant without a broker at first, and with another login later."""

    available = True

    def __init__(self):
        self.answers = [None, None, {"host": "broker", "port": 1883, "username": "a", "password": "1"}]

    async def get_mqtt_service(self):
        return (
            self.answers.pop(0) if self.answers else {"host": "broker", "port": 1883, "username": "a", "password": "2"}
        )


def make(ha_client, **config):
    publisher = object.__new__(mqtt_module.MqttPublisher)
    options = {"mqtt_enabled": True, "mqtt_host": "", "mqtt_port": 1883, "mqtt_user": "", "mqtt_password": ""}
    publisher.config = SimpleNamespace(**{**options, **config})
    publisher.ha_client = ha_client
    publisher.base, publisher.status_topic, publisher.connected = "base", "base/status", False
    publisher.devices, publisher.garage, publisher._dirty = {"x": 1}, MagicMock(monitors={}), set()
    return publisher


def logins(monkeypatch, publisher) -> list[str]:
    used = []
    monkeypatch.setattr(mqtt_module, "BROKER_RETRY", 0.01)
    monkeypatch.setattr(mqtt_module, "PUBLISH_INTERVAL", 0.01)
    monkeypatch.setattr(
        mqtt_module.mqtt,
        "Client",
        lambda *a, **k: MagicMock(username_pw_set=lambda user, password: used.append(password)),
    )

    async def run():
        task = asyncio.create_task(publisher.run())
        await asyncio.sleep(0.2)
        assert not task.done()
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    asyncio.run(run())
    return used


def test_keeps_looking_and_follows_a_new_login(monkeypatch):
    assert logins(monkeypatch, make(LateBroker())) == ["1", "2"]


def test_a_configured_broker_is_used_as_it_is(monkeypatch):
    publisher = make(LateBroker(), mqtt_host="mine", mqtt_user="me", mqtt_password="own")
    assert logins(monkeypatch, publisher) == ["own"]
