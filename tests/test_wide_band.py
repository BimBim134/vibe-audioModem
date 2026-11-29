"""The wide-band study: its candidates last about as long as today's Presets, and fit the band."""

import argparse

import pytest

from bench import wide_band
from vibemodem.core import mfsk

FRAME_BITS = 412  # sent by the turbo code of a Frame


def seconds(tones, symbol_ms, copies):
    data_symbols = -(-FRAME_BITS * copies // (tones.bit_length() - 1))
    return (mfsk.PREAMBLE_SYMBOLS + data_symbols) * symbol_ms / 1000


def test_every_candidate_lasts_between_12_and_16_seconds_like_a_preset_of_today():
    for name, (tones, symbol_ms, copies) in wide_band.CANDIDATES.items():
        assert 12.0 <= seconds(tones, symbol_ms, copies) <= 16.0, name


@pytest.mark.parametrize("share", [0.0, 0.5, 1.0])
def test_a_placed_signal_stays_inside_the_band_of_the_search(share):
    for tones, symbol_ms, _ in wide_band.CANDIDATES.values():
        first = wide_band.first_tone_hz(tones, symbol_ms, share)
        mfsk.Waveform(tones=tones, symbol_seconds=symbol_ms / 1000, first_tone_hz=first)  # accepted
        top = first + (tones - 1) * 1000 / symbol_ms
        assert mfsk.SEARCH_BAND_HZ[0] <= first and top <= mfsk.SEARCH_BAND_HZ[1]


def test_the_low_middle_and_high_placements_are_in_that_order():
    low, middle, high = (wide_band.first_tone_hz(64, 40.0, share) for share in (0.0, 0.5, 1.0))
    assert low < middle < high


def test_a_job_is_made_for_each_candidate_scenario_and_placement():
    args = argparse.Namespace(
        grid="equal-airtime", scenarios=["white", "pink"], snr_from=-20.0, snr_to=-10.0,
        snr_step=2.0, trials=3, message_bytes=12, seed=1, max_lead_in_s=10.0, tail_s=1.0,
    )  # fmt: skip
    jobs = wide_band.build_jobs(args)
    assert len(jobs) == len(wide_band.CANDIDATES) * 2 * 3
    label, job = jobs[0]
    assert job.freq_offset_range_hz == (0.0, 0.0) and job.options["tones"] == 8


def test_every_candidate_of_the_speed_grid_fits_the_band_and_is_shorter_than_fast():
    fast = seconds(8, 40.0, 1)
    for name, (tones, symbol_ms, copies) in wide_band.SPEED_CANDIDATES.items():
        assert copies == 1, name
        for share in (0.0, 0.5, 1.0):
            first = wide_band.first_tone_hz(tones, symbol_ms, share)
            mfsk.Waveform(tones=tones, symbol_seconds=symbol_ms / 1000, first_tone_hz=first)
        if "reference" not in name:
            assert 1.0 <= seconds(tones, symbol_ms, copies) < fast + 0.01, name
