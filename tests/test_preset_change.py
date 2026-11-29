"""Changing the Preset while listening restarts the listening, unless a Signal is arriving."""

import time

import pytest
from fastapi.testclient import TestClient

from vibemodem.app.api import create_app
from vibemodem.app.service import BusyError, ModemService, SettingsError, SignalArriving
from vibemodem.io.audio import DeviceInfo, FakeAudio

DEVICES = [DeviceInfo(0, "Radio sound card", 1, 1, 48_000.0)]


def wait_until(condition, timeout=60.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def pair():
    """A station that sends and one that listens, with a cable between them, on real time."""
    sender_audio = FakeAudio(devices=DEVICES, real_time=True)
    listener_audio = FakeAudio(devices=DEVICES, real_time=True)
    sender_audio.connect_to(listener_audio)
    sender, listener = ModemService(sender_audio), ModemService(listener_audio)
    yield sender, listener
    sender.close()
    listener.close()


@pytest.fixture
def instant():
    """The same, on fake cards that play at once."""
    sender_audio, listener_audio = FakeAudio(devices=DEVICES), FakeAudio(devices=DEVICES)
    sender_audio.connect_to(listener_audio)
    sender, listener = ModemService(sender_audio), ModemService(listener_audio)
    yield sender, listener
    sender.close()
    listener.close()


def test_the_preset_changes_while_listening_and_the_listening_goes_on(instant):
    sender, listener = instant
    listener.apply_settings(preset="fast")
    listener.start_listening()
    assert listener.apply_settings(preset="standard").preset == "standard"
    assert listener.status()["listening"] is True
    assert listener.status()["settings"]["preset"] == "standard"


def test_what_is_sent_in_the_new_preset_is_read_after_the_change(instant):
    sender, listener = instant
    listener.apply_settings(preset="fast")
    sender.apply_settings(preset="standard")
    listener.start_listening()
    listener.apply_settings(preset="standard")  # the listening restarts on the new Preset
    sender.send("in standard")
    assert wait_until(lambda: not sender.status()["sending"])
    listener.stop_listening()
    assert [m.text for m in listener.received()] == ["in standard"]


def test_what_was_heard_before_the_change_is_kept(instant):
    sender, listener = instant
    for each in (sender, listener):
        each.apply_settings(preset="fast")
    listener.start_listening()
    sender.send("before")
    assert wait_until(lambda: not sender.status()["sending"])
    listener.apply_settings(preset="standard")  # stops, decodes what was heard, restarts
    listener.stop_listening()
    assert [m.text for m in listener.received()] == ["before"]


def test_a_preset_that_is_already_the_one_does_not_restart_anything(instant):
    _, listener = instant
    listener.start_listening()
    before = listener._receiver._thread  # the listening thread
    listener.apply_settings(preset=listener.settings.preset)
    assert listener._receiver._thread is before


def test_the_preset_does_not_change_while_sending(instant):
    sender, _ = instant
    sender_audio = FakeAudio(devices=DEVICES, play_seconds=30.0)
    slow = ModemService(sender_audio)
    try:
        slow.apply_settings(preset="fast")
        slow.send("x")
        assert wait_until(lambda: sender_audio.playing)
        with pytest.raises(BusyError, match="Transmission"):
            slow.apply_settings(preset="standard")
        slow.apply_settings(copies=2)  # the other settings that change at any time still do
        slow.cancel()
    finally:
        slow.close()


def test_the_devices_still_need_an_idle_station_even_with_a_preset(instant):
    _, listener = instant
    listener.start_listening()
    with pytest.raises(BusyError):
        listener.apply_settings(preset="fast", output_device=0)
    assert listener.settings.preset == "standard"


def test_a_listening_band_that_does_not_hold_the_new_preset_keeps_everything_as_it_was(instant):
    _, listener = instant
    listener.apply_settings(preset="standard")
    listener.set_search_band(1400.0, 1560.0)  # holds standard (107 Hz), not fast (212 Hz)
    listener.start_listening()
    with pytest.raises(SettingsError):
        listener.apply_settings(preset="fast")
    assert listener.settings.preset == "standard" and listener.status()["listening"] is True


def test_when_a_signal_arrives_the_change_is_refused_unless_forced(pair):
    sender, listener = pair
    for each in (sender, listener):
        each.apply_settings(preset="fast")
    listener.start_listening()
    sender.send("hello")
    assert wait_until(lambda: listener.status()["arriving"])
    with pytest.raises(SignalArriving):
        listener.apply_settings(preset="standard")
    assert listener.settings.preset == "fast"  # nothing changed, the reception goes on
    assert listener.apply_settings(preset="standard", force=True).preset == "standard"
    assert listener.status()["listening"] is True


def test_a_signal_that_arrives_is_a_busy_error_for_the_page_to_tell_from_the_others():
    assert issubclass(SignalArriving, BusyError)


def test_the_api_tells_a_signal_arriving_apart_and_accepts_force(pair):
    sender, listener = pair
    for each in (sender, listener):
        each.apply_settings(preset="fast")
    client = TestClient(create_app(listener), base_url="http://127.0.0.1")
    listener.start_listening()
    sender.send("hello")
    assert wait_until(lambda: listener.status()["arriving"])
    refused = client.post("/api/settings", json={"preset": "standard"})
    assert refused.status_code == 409 and refused.json()["code"] == "signal_arriving"
    forced = client.post("/api/settings", json={"preset": "standard", "force": True})
    assert forced.status_code == 200 and forced.json()["preset"] == "standard"


def test_the_api_changes_the_preset_while_listening_when_nothing_arrives(instant):
    _, listener = instant
    client = TestClient(create_app(listener), base_url="http://127.0.0.1")
    listener.start_listening()
    assert client.post("/api/settings", json={"preset": "fast"}).json()["preset"] == "fast"
    assert client.get("/api/status").json()["listening"] is True
