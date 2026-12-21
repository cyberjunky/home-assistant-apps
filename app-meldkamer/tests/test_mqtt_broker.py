"""Finding the MQTT broker: it may start after the app, and its login may change."""

import asyncio
from unittest.mock import MagicMock

from src import mqtt_client as module
from src.config import Config


def logins(monkeypatch, config, answers) -> tuple[list[str], module.MQTTClient]:
    used = []
    monkeypatch.setattr(module, "BROKER_RETRY", 0.01)
    monkeypatch.setattr(
        module.mqtt, "Client", lambda *a, **k: MagicMock(username_pw_set=lambda user, password: used.append(password))
    )
    client = module.MQTTClient(config)

    async def fetch():
        return answers.pop(0) if len(answers) > 1 else answers[0]

    client._fetch_supervisor_mqtt = fetch

    async def run():
        await client.start()
        await asyncio.sleep(0.15)
        await client.stop()
        assert client._watcher is None

    asyncio.run(run())
    return used, client


def make_config(**mqtt):
    required = {"receiver_type": "rtl-sdr", "network_host": "", "network_port": 1234, "opencage_enabled": False}
    return Config(**required, opencage_token="", log_level="info", mqtt_enabled=True, **mqtt)


def login(password):
    return {"host": "broker", "port": 1883, "user": "a", "password": password}


def test_keeps_looking_and_follows_a_new_login(monkeypatch):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    config = make_config()
    used, client = logins(monkeypatch, config, [None, None, login("1"), login("2")])
    assert used == ["1", "2"] and client.enabled


def test_a_configured_broker_is_used_as_it_is(monkeypatch):
    config = make_config(mqtt_host="mine", mqtt_user="me", mqtt_password="own")
    assert logins(monkeypatch, config, [login("1")])[0] == ["own"]


def test_off_without_home_assistant_and_without_a_broker(monkeypatch):
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    used, client = logins(monkeypatch, make_config(), [None])
    assert used == [] and not client.enabled
