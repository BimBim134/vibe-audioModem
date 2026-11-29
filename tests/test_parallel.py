"""Several Signals side by side: the bench that measures them, and what the receiver does today."""

import numpy as np
import pytest

from bench import parallel
from vibemodem.core import mfsk, presets
from vibemodem.core.mfsk import SAMPLE_RATE, Waveform
from vibemodem.core.turbo_modem import TurboModem


def messages_and_signals(modems, seed=1):
    rng = np.random.default_rng(seed)
    messages = [bytes(rng.integers(0, 256, 12, dtype=np.uint8)) for _ in modems]
    return messages, [
        modem._audio(message) for modem, message in zip(modems, messages, strict=True)
    ]


# Where the Signals sit ------------------------------------------------------------------------


@pytest.mark.parametrize("preset", list(presets.PRESETS))
@pytest.mark.parametrize("count", [1, 2, 4, 6])
def test_the_slots_are_in_the_band_apart_and_centred(preset, count):
    firsts = parallel.slot_first_tones(preset, count)
    profile = presets.profile(preset)
    waveform = Waveform(profile.tones, profile.symbol_ms / 1000)
    assert len(firsts) == count
    for first in firsts:  # each Signal is one the waveform accepts at that place
        Waveform(profile.tones, profile.symbol_ms / 1000, first_tone_hz=first)
        assert first + waveform.occupied_hz <= mfsk.SEARCH_BAND_HZ[1]
    for low, high in zip(firsts, firsts[1:], strict=False):
        assert (
            high - low >= waveform.occupied_hz + parallel.GUARD_SPACINGS * waveform.spacing_hz - 0.2
        )
    middle = (firsts[0] + firsts[-1] + waveform.occupied_hz) / 2
    assert middle == pytest.approx(parallel.CENTRE_HZ, abs=1.0)


# How the transmitter sums them ----------------------------------------------------------------


def test_the_sum_has_the_power_of_one_signal_in_the_power_policy():
    modems = [
        TurboModem(preset="fast", first_tone_hz=f) for f in parallel.slot_first_tones("fast", 3)
    ]
    _, signals = messages_and_signals(modems)
    summed = parallel.mix(signals, "power")
    assert np.mean(summed**2) == pytest.approx(np.mean(signals[0] ** 2), rel=0.15)


def test_the_peak_policy_never_goes_above_the_peak_of_one_signal():
    modems = [
        TurboModem(preset="fast", first_tone_hz=f) for f in parallel.slot_first_tones("fast", 4)
    ]
    _, signals = messages_and_signals(modems)
    assert np.abs(parallel.mix(signals, "peak")).max() <= np.abs(signals[0]).max() + 1e-9


def test_the_clip_policy_never_goes_above_the_peak_either_and_keeps_the_power_when_it_can():
    modems = [
        TurboModem(preset="fast", first_tone_hz=f) for f in parallel.slot_first_tones("fast", 3)
    ]
    _, signals = messages_and_signals(modems)
    clipped = parallel.mix(signals, "clip")
    assert np.abs(clipped).max() <= np.abs(signals[0]).max() + 1e-9
    assert np.mean(clipped**2) < np.mean(parallel.mix(signals, "power") ** 2)


def test_one_signal_is_the_signal_itself_and_a_bad_policy_is_refused():
    modem = TurboModem(preset="fast")
    _, (signal,) = messages_and_signals([modem])
    assert np.allclose(parallel.mix([signal], "power"), signal)
    with pytest.raises(ValueError, match="policy"):
        parallel.mix([signal], "loud")


# What the receiver does -------------------------------------------------------------------------


def received(receiver, signals, lead_s=2.0):
    recording = np.concatenate(
        [np.zeros(round(lead_s * SAMPLE_RATE)), signals, np.zeros(SAMPLE_RATE)]
    )
    return {reception.message for reception in receiver.demodulate(recording)}


@pytest.mark.parametrize("policy", ["power", "peak"])
def test_the_receiver_of_today_reads_three_signals_side_by_side(policy):
    # No change to the receiver: the Signals do not overlap in frequency, so none disturbs another.
    modems = [
        TurboModem(preset="fast", first_tone_hz=f) for f in parallel.slot_first_tones("fast", 3)
    ]
    messages, signals = messages_and_signals(modems)
    assert received(modems[0], parallel.mix(signals, policy)) == set(messages)


def test_the_receiver_of_today_stops_at_three_signals_because_of_its_cap():
    # It looks for as many Signals as Frames that fill the recording and a couple more, at least
    # 3: the first thing sending in parallel would have to change.
    modems = [
        TurboModem(preset="fast", first_tone_hz=f) for f in parallel.slot_first_tones("fast", 5)
    ]
    messages, signals = messages_and_signals(modems)
    read = received(modems[0], parallel.mix(signals, "power"))
    assert len(read & set(messages)) == 3


def test_a_clipped_sum_crowds_the_cap_of_the_receiver_of_today_with_false_signals():
    # The intermodulation of the clipping is read as Signals that take the places of the real ones.
    modems = [
        TurboModem(preset="fast", first_tone_hz=f) for f in parallel.slot_first_tones("fast", 3)
    ]
    messages, signals = messages_and_signals(modems)
    read = received(modems[0], parallel.mix(signals, "clip"))
    assert 0 < len(read & set(messages)) <= 3


@pytest.mark.parametrize("preset", ["standard", "fast"])
def test_with_a_larger_cap_it_reads_as_many_as_are_sent(preset):
    modems = [
        parallel.SeveralSignalsModem(preset=preset, first_tone_hz=f)
        for f in parallel.slot_first_tones(preset, 6)
    ]
    messages, signals = messages_and_signals(modems)
    assert received(modems[0], parallel.mix(signals, "power")) >= set(messages)
