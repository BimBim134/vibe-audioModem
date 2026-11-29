"""Parallel Signals at the service: the setting, the estimate, and two stations on fake cards."""

import time

import numpy as np
import pytest

from vibemodem.app.history import History
from vibemodem.app.service import BusyError, ModemService, SettingsError
from vibemodem.app.settings_file import SettingsFile
from vibemodem.core import parallel
from vibemodem.core.coded_modem import SAMPLE_RATE
from vibemodem.io.audio import DeviceInfo, FakeAudio

DEVICES = [DeviceInfo(0, "Radio sound card", 1, 1, 48_000.0)]
FRAME_SECONDS = 6.8  # of the fast Preset
FIVE_FRAGMENTS = "x" * 85


@pytest.fixture
def make(tmp_path):
    made = []

    def build(audio=None, **options):
        service = ModemService(
            audio or FakeAudio(devices=DEVICES),
            settings_file=SettingsFile(tmp_path / "s.json"),
            **options,
        )
        made.append(service)
        service.apply_settings(preset="fast")
        return service

    yield build
    for service in made:
        service.close()


def wait_idle(service):
    deadline = time.monotonic() + 60
    while service.status()["sending"] and time.monotonic() < deadline:
        time.sleep(0.01)


# The setting -------------------------------------------------------------------------------------


def test_the_setting_is_off_by_default_and_shown_in_the_status(make):
    app = make()
    assert app.settings.parallel_signals == 1
    assert app.status()["settings"]["parallel_signals"] == 1


def test_it_changes_while_listening_and_is_kept_between_sessions(make):
    app = make(FakeAudio(devices=DEVICES, loopback=True))
    app.start_listening()
    assert app.apply_settings(parallel_signals=4).parallel_signals == 4
    with pytest.raises(BusyError):
        app.apply_settings(preset="standard")
    assert make().settings.parallel_signals == 4


@pytest.mark.parametrize("bad", [0, -1, parallel.MAX_SIGNALS + 1, 2.5, "3", True])
def test_a_number_of_signals_that_makes_no_sense_is_refused(make, bad):
    app = make()
    with pytest.raises(SettingsError):
        app.apply_settings(copies=2, parallel_signals=bad)
    assert app.settings.parallel_signals == 1 and app.settings.copies == 1


# The estimate ------------------------------------------------------------------------------------


def test_one_signal_is_the_estimate_of_always(make):
    estimate = make().estimate(FIVE_FRAGMENTS)
    assert estimate.signals == 1
    assert estimate.airtime_seconds == pytest.approx(5 * FRAME_SECONDS)


def test_the_estimate_shares_the_frames_between_the_signals(make):
    app = make()
    app.apply_settings(parallel_signals=3)
    estimate = app.estimate(FIVE_FRAGMENTS)
    assert estimate.signals == 3
    assert estimate.airtime_seconds == pytest.approx(2 * FRAME_SECONDS)  # 5 Frames in 3 lanes


def test_a_short_message_stays_on_one_signal_whatever_the_maximum(make):
    app = make()
    app.apply_settings(parallel_signals=6)
    assert app.estimate("hello").signals == 1
    assert app.estimate("hello", copies=3).signals == 3  # the copies are Frames too


def test_the_lead_in_still_counts(make):
    app = make()
    app.apply_settings(parallel_signals=2, lead_in_ms=500)
    assert app.estimate(FIVE_FRAGMENTS).airtime_seconds == pytest.approx(3 * FRAME_SECONDS + 0.5)


def test_a_frequency_near_the_top_leaves_room_for_fewer_signals(make):
    app = make()
    app.apply_settings(parallel_signals=6)
    low = app.estimate("y" * 120, frequency_hz=500.0).signals
    high = app.estimate("y" * 120, frequency_hz=2400.0).signals
    assert low > high >= 1


# Sending -----------------------------------------------------------------------------------------


def test_what_is_sent_is_what_was_estimated(make):
    app = make()
    app.apply_settings(parallel_signals=3)
    estimate = app.estimate(FIVE_FRAGMENTS)
    sent = app.send(FIVE_FRAGMENTS)
    wait_idle(app)
    assert sent.signals == 3 == estimate.signals
    assert sent.airtime_seconds == pytest.approx(estimate.airtime_seconds)
    entry = app.conversation()[-1]
    assert entry["signals"] == 3 and entry["airtime_seconds"] == pytest.approx(sent.airtime_seconds)


def test_two_stations_one_sends_on_three_signals_and_the_other_reads_the_whole_message(make):
    sender_audio, listener_audio = FakeAudio(devices=DEVICES), FakeAudio(devices=DEVICES)
    sender_audio.connect_to(listener_audio)
    sender, listener = make(sender_audio), make(listener_audio)
    sender.apply_settings(parallel_signals=3)
    text = "One Message, cut into Fragments that travel on three Signals at the same time."
    listener.start_listening()
    sent = sender.send(text)
    wait_idle(sender)
    # A real channel goes on after the last Frame (silence, noise): a Frame that ends at the very
    # end of the recording may not fit by a few samples once its start is pinned down.
    sender_audio.play(np.zeros(SAMPLE_RATE, dtype=np.float32))
    listener.stop_listening()
    assert sent.signals == 3
    assert [m.text for m in listener.received()] == [text]


def test_the_history_and_the_log_say_how_many_signals_a_message_used(make, tmp_path, caplog):
    history = History(tmp_path / "h.sqlite3")
    app = make(history=history)
    app.apply_settings(parallel_signals=2)
    with caplog.at_level("INFO", logger="vibemodem.service"):
        app.send(FIVE_FRAGMENTS)
        wait_idle(app)
    (row,) = history.rows()
    assert row["detail"]["signals"] == 2
    assert any("2 Signals" in record.message for record in caplog.records)


def test_one_second_of_sound_never_hides_a_clipped_sum_over_full_scale(make):
    audio = FakeAudio(devices=DEVICES)
    app = make(audio)
    app.apply_settings(parallel_signals=parallel.MAX_SIGNALS)
    app.send("z" * 400)
    wait_idle(app)
    assert abs(audio.played[-1]).max() <= 1.0
    assert audio.played[-1].size / SAMPLE_RATE < 25 * FRAME_SECONDS / 2
