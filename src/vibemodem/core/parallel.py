"""Parallel Signals: the Frames of a Transmission sent side by side instead of one after another.

Each lane is a sequence of Frames at its own place (a slot) of the audio band, with the Preset of
the Transmission; the lanes start together and are summed. The Signals do not overlap in
frequency, so the receiver reads them one by one as it reads any Signal. Measured on the bench,
N Signals cost about 10 log10 N dB, the price of any other way to be N times faster
(`docs/measurements/parallel/`).
"""

import numpy as np

from vibemodem.core import mfsk, presets

# Between the highest tone of a Signal and the lowest tone of the next, in tone spacings (1 / the
# symbol duration). Measured: Signals closer than about 0.75 spacing disturb one another, from 1
# spacing (where the tones are orthogonal) there is no loss; 1.5 leaves a margin.
GAP_SPACINGS = 1.5
MAX_SIGNALS = 8  # at once, whatever the operator asks for
CENTRE_HZ = 1500.0  # of a block of Signals sent without a frequency


def _waveform(preset: str) -> mfsk.Waveform:
    profile = presets.profile(preset)
    return mfsk.Waveform(profile.tones, profile.symbol_ms / 1000)


def gap_hz(preset: str) -> float:
    """The gap between two Signals of the Preset, in Hz."""
    return GAP_SPACINGS * _waveform(preset).spacing_hz


def slot_width_hz(preset: str, gap: float | None = None) -> float:
    """From the lowest tone of one Signal to the lowest tone of the next."""
    return _waveform(preset).occupied_hz + (gap_hz(preset) if gap is None else gap)


def slots_that_fit(preset: str, first_tone_hz: float | None = None) -> int:
    """How many Signals fit side by side, the lowest one starting at `first_tone_hz` (by default
    at the bottom of the band)."""
    low, high = _waveform(preset).first_tone_range_hz
    start = low if first_tone_hz is None else first_tone_hz
    if start > high:
        return 1
    return int((high - start) // slot_width_hz(preset)) + 1


def signals_for(preset: str, frames: int, wanted: int, first_tone_hz: float | None = None) -> int:
    """How many Signals a Transmission of `frames` Frames uses: as many as the operator allows
    (`wanted`), but no more than there are Frames, than fit in the band, or than `MAX_SIGNALS`."""
    return max(1, min(wanted, frames, slots_that_fit(preset, first_tone_hz), MAX_SIGNALS))


def slot_first_tones(preset: str, count: int, first_tone_hz: float | None = None) -> list[float]:
    """The lowest tone of each of `count` Signals: from `first_tone_hz` upwards, or, without it,
    in a block centred in the band (a single Signal then keeps the usual default frequency)."""
    if count < 1:
        raise ValueError("there is at least one Signal")
    width = slot_width_hz(preset)
    if first_tone_hz is None:
        if count == 1:
            return [mfsk.FIRST_TONE_HZ]
        span = (count - 1) * width + _waveform(preset).occupied_hz
        first_tone_hz = CENTRE_HZ - span / 2
    return [round(first_tone_hz + index * width, 1) for index in range(count)]


def share_frames(order: list, lanes: int) -> list[list]:
    """The Frames to send, in their order, dealt to the lanes one after another."""
    return [order[lane::lanes] for lane in range(lanes)]


def mix(lanes: list[np.ndarray]) -> np.ndarray:
    """The sound of the lanes together, as a transmitter with a limiter would send it: the power of
    one Signal, clipped at the peak of one Signal. Shorter lanes end in silence.

    The other way to keep within the peak, scaling each Signal to 1 / N, costs 20 log10 N dB
    (measured), against 10 log10 N for the sum and 0 to 2 dB more for its clipping.
    """
    if len(lanes) == 1:
        return lanes[0]
    size = max(lane.size for lane in lanes)
    total = np.zeros(size)
    for lane in lanes:
        total[: lane.size] += lane
    peak = float(max(np.abs(lane).max() for lane in lanes))
    return np.clip(total / np.sqrt(len(lanes)), -peak, peak)
