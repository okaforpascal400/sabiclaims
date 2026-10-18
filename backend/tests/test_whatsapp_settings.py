"""The WhatsApp settings: all four turn on Meta's Cloud API, none the phone
simulator, and some stop the app from starting, naming those missing."""

import os
import subprocess
import sys

import pytest

from backend import whatsapp_settings
from backend.whatsapp_settings import SETTINGS, Incomplete

TWO_SET = {"WHATSAPP_ACCESS_TOKEN": "token", "WHATSAPP_PHONE_NUMBER_ID": "123"}
INCOMPLETE = (
    "The WhatsApp settings are incomplete: WHATSAPP_APP_SECRET and "
    "WHATSAPP_VERIFY_TOKEN are missing"
)


def set_all(monkeypatch):
    for name in SETTINGS:
        monkeypatch.setenv(name, f"value of {name}")


def test_with_all_four_the_cloud_api_is_on(monkeypatch):
    set_all(monkeypatch)
    api = whatsapp_settings.cloud_api()
    assert api is not None
    assert api.phone_number_id == "value of WHATSAPP_PHONE_NUMBER_ID"
    assert "value of WHATSAPP_ACCESS_TOKEN" not in repr(api)
    assert not whatsapp_settings.simulator_on()


def test_with_none_the_simulator_is_on():
    assert whatsapp_settings.cloud_api() is None
    assert whatsapp_settings.simulator_on()


def test_with_some_the_settings_say_which_are_missing(monkeypatch):
    for name, value in TWO_SET.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(Incomplete, match=INCOMPLETE):
        whatsapp_settings.cloud_api()


def test_with_three_one_is_missing(monkeypatch):
    set_all(monkeypatch)
    monkeypatch.delenv("WHATSAPP_VERIFY_TOKEN")
    with pytest.raises(Incomplete, match="WHATSAPP_VERIFY_TOKEN is missing"):
        whatsapp_settings.cloud_api()


def test_the_backend_refuses_to_start_with_some_of_them():
    environment = {
        name: value for name, value in os.environ.items() if name not in SETTINGS
    } | TWO_SET
    imported = subprocess.run(
        [sys.executable, "-c", "import backend.main"],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert imported.returncode != 0
    assert INCOMPLETE in imported.stderr
