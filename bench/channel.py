"""Channel simulator: what a weak-signal SSB audio channel does to a Transmission."""

from dataclasses import dataclass

import numpy as np
from scipy import interpolate, signal

REFERENCE_BANDWIDTH_HZ = 2500

# Each random impairment draws from its own stream, so switching one on or off does not
# change the random numbers another one sees.
NOISE_STREAM = 0
IMPULSE_STREAM = 1
FADING_STREAM = 2

SSB_PASSBAND_HZ = (300, 2700)
SSB_FILTER_ORDER = 12  # -6 dB at the nominal 300 and 2,700 Hz edges once applied zero-phase


# Where the noise of a radio sits in its audio. A profile has the same noise power as white
# noise inside the reference band (300 to 2,800 Hz) at a given SNR, so only its shape differs, and
# it is limited to the audio band of a radio (a high-pass at 250 Hz and a low-pass at 3.3 kHz).
NOISE_PROFILES = ("white", "fm-discriminator", "nfm-voice", "pink")
REFERENCE_BAND_HZ = (300, 2800)
AUDIO_HIGH_PASS_HZ = 250.0
AUDIO_LOW_PASS_HZ = 3300.0
AUDIO_HIGH_PASS_ORDER = 4
AUDIO_LOW_PASS_ORDER = 8  # 48 dB per octave: the steep audio filter of a radio


@dataclass(frozen=True)
class ChannelConfig:
    """Which impairments to apply. Every impairment is off by default."""

    sample_rate: float = 48_000
    snr_db: float | None = None  # white noise, SNR in a 2,500 Hz reference bandwidth
    fading_doppler_hz: float | None = None  # Rayleigh fading; bandwidth of the gain variation
    clock_drift_ppm: float = 0.0  # > 0: the receiver's sample clock runs fast
    freq_offset_hz: float = 0.0  # radios mistuned: every frequency shifts by this amount
    impulse_rate_hz: float = 0.0  # bursts per second of impulsive noise (static crashes)
    impulse_duration_s: float = 0.001
    impulse_amplitude: float = 1.0  # standard deviation inside a burst, in sample units
    noise_profile: str = "white"  # where the noise sits in the audio: see NOISE_PROFILES
    band_filter: bool = False  # keep only the 300-2,700 Hz SSB audio passband
    clip_level: float | None = None  # hard clipping of the receiver's audio input
    # Sized against what the receiver hears, as an automatic gain control would set them, so
    # they mean the same at every SNR of a sweep (an absolute level would not):
    impulse_over_noise_db: float | None = None  # bursts this far above the noise (beats the
    # absolute impulse_amplitude when set); needs snr_db
    clip_rms_multiple: float | None = None  # clip at this many times the received audio's RMS

    def __post_init__(self) -> None:
        problems = []
        if self.noise_profile not in NOISE_PROFILES:
            problems.append(
                f"noise_profile must be one of {', '.join(sorted(NOISE_PROFILES))}, "
                f"got {self.noise_profile!r}"
            )
        if self.snr_db is not None and not np.isfinite(self.snr_db):
            problems.append("snr_db must be a finite number")
        if self.sample_rate <= 0:
            problems.append("sample_rate must be positive")
        if self.clip_level is not None and self.clip_level <= 0:
            problems.append("clip_level must be positive")
        if self.clip_rms_multiple is not None:
            if self.clip_rms_multiple <= 0:
                problems.append("clip_rms_multiple must be positive")
            if self.clip_level is not None:
                problems.append("give clip_level or clip_rms_multiple, not both")
        if self.impulse_rate_hz < 0:
            problems.append("impulse_rate_hz must not be negative")
        if self.impulse_duration_s <= 0:
            problems.append("impulse_duration_s must be positive")
        if self.impulse_amplitude < 0:
            problems.append("impulse_amplitude must not be negative")
        if self.fading_doppler_hz is not None and self.fading_doppler_hz <= 0:
            problems.append("fading_doppler_hz must be positive")
        if self.clock_drift_ppm <= -1_000_000:
            problems.append("clock_drift_ppm must be above -1,000,000")
        if problems:
            raise ValueError("; ".join(problems))


def _rng(seed: int, stream: int) -> np.random.Generator:
    return np.random.default_rng(np.random.SeedSequence(seed, spawn_key=(stream,)))


def _profile_weights(profile: str, freqs: np.ndarray) -> np.ndarray:
    """The amplitude of each frequency of white noise to give it the profile, with the mean of
    the squares over the reference band equal to 1."""
    safe = np.maximum(freqs, 1.0)
    # Amplitudes: the noise power is their square.
    shape = {
        "fm-discriminator": safe / 1000.0,  # power rises as f squared at an FM discriminator
        "nfm-voice": np.ones_like(safe),  # de-emphasis makes it flat again in the voice band
        "pink": np.sqrt(1000.0 / safe),  # power falls as 1 / f
    }[profile]
    high_pass = 1 / np.sqrt(1 + (AUDIO_HIGH_PASS_HZ / safe) ** (2 * AUDIO_HIGH_PASS_ORDER))
    low_pass = 1 / np.sqrt(1 + (safe / AUDIO_LOW_PASS_HZ) ** (2 * AUDIO_LOW_PASS_ORDER))
    weights = shape * high_pass * low_pass
    weights[freqs == 0] = 0.0
    inside = (freqs >= REFERENCE_BAND_HZ[0]) & (freqs < REFERENCE_BAND_HZ[1])
    return weights / np.sqrt(np.mean(weights[inside] ** 2))


def _shaped(noise: np.ndarray, config: ChannelConfig) -> np.ndarray:
    spectrum = np.fft.rfft(noise)
    freqs = np.fft.rfftfreq(noise.size, 1 / config.sample_rate)
    return np.fft.irfft(spectrum * _profile_weights(config.noise_profile, freqs), noise.size)


def _add_noise(
    samples: np.ndarray, config: ChannelConfig, seed: int, signal_power: float | None
) -> tuple[np.ndarray, float]:
    """The samples with white noise added, and the standard deviation of that noise."""
    if signal_power is None:
        signal_power = np.mean(samples**2)
    noise_power_in_reference = signal_power / 10 ** (config.snr_db / 10)
    # White noise spreads its power evenly over 0..fs/2.
    total_noise_power = noise_power_in_reference * (config.sample_rate / 2) / REFERENCE_BANDWIDTH_HZ
    noise_std = float(np.sqrt(total_noise_power))
    noise = _rng(seed, NOISE_STREAM).normal(0.0, noise_std, samples.shape)
    if config.noise_profile != "white":
        noise = _shaped(noise, config)
    return samples + noise, noise_std


def _fade(samples: np.ndarray, config: ChannelConfig, seed: int) -> np.ndarray:
    """Multiply by a slowly varying complex Gaussian gain (flat Rayleigh fading)."""
    rng = _rng(seed, FADING_STREAM)
    # Build the gain at a low rate, 20 samples per Doppler period, then interpolate up.
    gain_rate = 20 * config.fading_doppler_hz
    seconds = samples.size / config.sample_rate
    count = int(np.ceil(seconds * gain_rate)) + 2
    white = rng.normal(size=count) + 1j * rng.normal(size=count)
    sos = signal.butter(2, config.fading_doppler_hz, fs=gain_rate, output="sos")
    gain = signal.sosfilt(sos, white)
    gain /= np.sqrt(np.mean(np.abs(gain) ** 2))  # unit average power
    times = np.arange(count) / gain_rate
    at = np.arange(samples.size) / config.sample_rate
    smooth = interpolate.CubicSpline(times, gain)(at)
    return np.real(signal.hilbert(samples) * smooth)


def _drift_clock(samples: np.ndarray, config: ChannelConfig) -> np.ndarray:
    ratio = 1 + config.clock_drift_ppm * 1e-6
    # Receiver sample n is taken at input time n / ratio. The output keeps the input length:
    # if the receiver clock runs slow, the tail past the end of the input is silence.
    positions = np.arange(samples.size) / ratio
    spline = interpolate.CubicSpline(np.arange(samples.size), samples)
    return np.where(positions <= samples.size - 1, spline(positions), 0.0)


def _shift_frequency(samples: np.ndarray, config: ChannelConfig) -> np.ndarray:
    t = np.arange(samples.size) / config.sample_rate
    analytic = signal.hilbert(samples)
    return np.real(analytic * np.exp(2j * np.pi * config.freq_offset_hz * t))


def _add_impulses(
    samples: np.ndarray, config: ChannelConfig, seed: int, noise_std: float | None
) -> np.ndarray:
    rng = _rng(seed, IMPULSE_STREAM)
    seconds = samples.size / config.sample_rate
    burst_length = max(1, round(config.impulse_duration_s * config.sample_rate))
    amplitude = config.impulse_amplitude
    if config.impulse_over_noise_db is not None:
        amplitude = noise_std * 10 ** (config.impulse_over_noise_db / 20)
    out = samples.copy()
    for start in rng.integers(0, samples.size, rng.poisson(config.impulse_rate_hz * seconds)):
        stop = min(start + burst_length, samples.size)
        out[start:stop] += rng.normal(0.0, amplitude, stop - start)
    return out


def _band_filter(samples: np.ndarray, config: ChannelConfig) -> np.ndarray:
    sos = signal.butter(
        SSB_FILTER_ORDER, SSB_PASSBAND_HZ, btype="bandpass", fs=config.sample_rate, output="sos"
    )
    return signal.sosfiltfilt(sos, samples)  # zero phase: adds no delay


def apply_channel(
    samples: np.ndarray,
    config: ChannelConfig,
    seed: int,
    signal_power: float | None = None,
) -> np.ndarray:
    """Pass audio through the channel, in the order a real signal meets each stage.

    The SNR is set against `signal_power`, by default the mean power of `samples`. Give the power
    of the Transmission itself when `samples` also holds silence around it, otherwise the
    silence would lower the reference and the noise.
    """
    out = np.array(samples, dtype=float)
    if out.ndim != 1:
        raise ValueError("samples must be a single channel (1-D array)")
    if config.fading_doppler_hz:
        out = _fade(out, config, seed)
    if config.freq_offset_hz:
        out = _shift_frequency(out, config)
    noise_std = None
    if config.snr_db is not None:
        out, noise_std = _add_noise(out, config, seed, signal_power)
    if config.impulse_rate_hz:
        if config.impulse_over_noise_db is not None and noise_std is None:
            raise ValueError("impulse_over_noise_db needs snr_db: the noise sizes the bursts")
        out = _add_impulses(out, config, seed, noise_std)
    if config.band_filter:
        out = _band_filter(out, config)
    if config.clip_level is not None:
        out = np.clip(out, -config.clip_level, config.clip_level)
    elif config.clip_rms_multiple is not None:
        limit = config.clip_rms_multiple * float(np.sqrt(np.mean(out**2)))
        out = np.clip(out, -limit, limit)
    if config.clock_drift_ppm:
        out = _drift_clock(out, config)
    return out
