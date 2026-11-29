"""Parallel Signals: the slots in the band, the clipped sum, and a Message cut into lanes."""

import numpy as np
import pytest

from vibemodem.core import mfsk, parallel, presets
from vibemodem.core.coded_modem import SAMPLE_RATE
from vibemodem.core.message import fragment_count, split
from vibemodem.core.transmission import receive, transmit, transmit_parallel
from vibemodem.core.turbo_modem import TurboModem


def waveform_of(preset):
    profile = presets.profile(preset)
    return mfsk.Waveform(profile.tones, profile.symbol_ms / 1000)


# The slots ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("preset", list(presets.PRESETS))
def test_the_signals_are_side_by_side_with_a_gap_of_a_tone_spacing_and_a_half(preset):
    wave = waveform_of(preset)
    firsts = parallel.slot_first_tones(preset, 3)
    for low, high in zip(firsts, firsts[1:], strict=False):
        gap = high - (low + wave.occupied_hz)
        assert gap == pytest.approx(1.5 * wave.spacing_hz, abs=0.1)
        assert gap == pytest.approx(parallel.gap_hz(preset), abs=0.1)


def test_the_gap_follows_the_preset_and_is_never_below_the_orthogonal_spacing():
    gaps = {preset: parallel.gap_hz(preset) for preset in presets.PRESETS}
    assert gaps["fast"] > gaps["standard"] > gaps["max-range"]
    for (
        preset
    ) in presets.PRESETS:  # beyond one spacing 1 / T: the tones do not leak into each other
        assert gaps[preset] >= waveform_of(preset).spacing_hz


@pytest.mark.parametrize("preset", list(presets.PRESETS))
def test_a_block_with_no_frequency_is_centred_in_the_band(preset):
    wave = waveform_of(preset)
    firsts = parallel.slot_first_tones(preset, 4)
    middle = (firsts[0] + firsts[-1] + wave.occupied_hz) / 2
    assert middle == pytest.approx(1500.0, abs=0.6)


def test_a_block_with_a_frequency_starts_there_and_goes_up():
    wave = waveform_of("standard")
    firsts = parallel.slot_first_tones("standard", 3, first_tone_hz=800.0)
    assert firsts[0] == 800.0
    assert firsts[1] == pytest.approx(
        800.0 + wave.occupied_hz + parallel.gap_hz("standard"), abs=0.1
    )


@pytest.mark.parametrize("preset", list(presets.PRESETS))
def test_every_slot_is_a_place_the_waveform_accepts(preset):
    profile = presets.profile(preset)
    count = parallel.slots_that_fit(preset)
    for first in parallel.slot_first_tones(preset, count):
        mfsk.Waveform(profile.tones, profile.symbol_ms / 1000, first_tone_hz=first)


def test_how_many_slots_fit_depends_on_the_width_of_the_preset():
    fits = {preset: parallel.slots_that_fit(preset) for preset in presets.PRESETS}
    assert fits["max-range"] > fits["standard"] > fits["fast"] >= 8
    assert parallel.slots_that_fit("standard", first_tone_hz=2500.0) == 1  # no room above it


def test_the_number_of_signals_is_adaptive_and_never_above_what_is_asked_or_fits():
    use = parallel.signals_for
    assert use("fast", frames=1, wanted=4) == 1  # one Frame: one Signal
    assert use("fast", frames=3, wanted=4) == 3  # no more Signals than Frames
    assert use("fast", frames=20, wanted=4) == 4  # the operator's maximum
    assert use("fast", frames=20, wanted=1) == 1  # off
    assert use("fast", frames=20, wanted=99) == min(
        parallel.slots_that_fit("fast"), parallel.MAX_SIGNALS
    )
    assert use("fast", frames=20, wanted=parallel.MAX_SIGNALS + 5) <= parallel.MAX_SIGNALS
    assert use("standard", frames=20, wanted=5, first_tone_hz=2500.0) == 1


# The sum -----------------------------------------------------------------------------------------


def lanes_of(preset, count):
    wave_modems = [
        TurboModem(preset=preset, first_tone_hz=f) for f in parallel.slot_first_tones(preset, count)
    ]
    return [modem._audio(bytes([index]) * 12) for index, modem in enumerate(wave_modems)]


def test_one_signal_is_not_changed_by_the_sum():
    (lane,) = lanes_of("fast", 1)
    assert np.array_equal(parallel.mix([lane]), lane)


def test_the_sum_never_goes_above_the_peak_of_one_signal_and_keeps_most_of_the_power():
    lanes = lanes_of("fast", 4)
    summed = parallel.mix(lanes)
    assert np.abs(summed).max() <= max(np.abs(lane).max() for lane in lanes) + 1e-9
    one_power = np.mean(lanes[0] ** 2)
    assert 0.6 * one_power < np.mean(summed**2) <= one_power * 1.001


def test_lanes_of_different_lengths_are_padded_with_silence():
    short, long = np.ones(10) * 0.1, np.ones(25) * 0.1
    summed = parallel.mix([short, long])
    assert summed.size == 25 and np.allclose(summed[10:], 0.1 / np.sqrt(2))


# A Message in lanes ------------------------------------------------------------------------------


def lane_modems(preset, count):
    return [
        TurboModem(preset=preset, first_tone_hz=f) for f in parallel.slot_first_tones(preset, count)
    ]


def test_with_one_lane_the_sound_is_what_transmit_makes():
    modem = TurboModem(preset="fast")
    message = b"x" * 40
    alone = transmit(modem, message, "fast", msg_id=7, copies=2)
    assert np.array_equal(transmit_parallel([modem], message, "fast", msg_id=7, copies=2), alone)


@pytest.mark.parametrize("lanes", [2, 3])
def test_the_lanes_share_the_frames_so_the_sound_is_shorter(lanes):
    modems = lane_modems("fast", lanes)
    message = b"y" * 85  # 5 Fragments
    frame = modems[0].frame_samples()
    sound = transmit_parallel(modems, message, "fast", msg_id=3)
    assert sound.size == -(-fragment_count(len(message)) // lanes) * frame


def test_a_receiver_that_looks_for_several_signals_gives_back_the_whole_message():
    message = b"The Fragments of this Message go out on three Signals at once, side by side."
    modems = lane_modems("fast", 3)
    sound = transmit_parallel(modems, message, "fast", msg_id=11)
    recording = np.concatenate([np.zeros(2 * SAMPLE_RATE), sound, np.zeros(SAMPLE_RATE)])
    heard = receive(modems[0], recording)
    assert [m.message for m in heard.complete] == [message]


def test_the_copies_are_shared_between_the_lanes_too():
    modems = lane_modems("fast", 2)
    message = b"z" * 17  # one Fragment, sent twice: one copy on each Signal
    sound = transmit_parallel(modems, message, "fast", msg_id=5, copies=2)
    assert sound.size == modems[0].frame_samples()
    recording = np.concatenate([np.zeros(SAMPLE_RATE), sound, np.zeros(SAMPLE_RATE)])
    (complete,) = receive(modems[0], recording).complete
    assert complete.message == message


def test_every_fragment_of_every_copy_is_sent_once():
    count = fragment_count(120)
    fragments = split(b"q" * 120, 9)
    assert len(fragments) == count
    lanes = parallel.share_frames(list(range(7)), 3)
    assert sorted(i for lane in lanes for i in lane) == list(range(7))
    assert [len(lane) for lane in lanes] == [3, 2, 2]
