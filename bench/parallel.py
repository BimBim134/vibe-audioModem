"""Several Signals side by side: what does each cost, with the receiver of the application?

N Frames, each with a different Message, are sent at the same time at separate places of the
audio band with a Preset that exists today, and summed. The receiver is the one of the
application (which looks for up to `parallel.MAX_SIGNALS` Signals at once; a first run, with the
cap lifted by a subclass, gave the same results). The SNR is that of the noise against the power
of one Signal alone (`P1`), so the cost of sharing the transmitter shows as a shift of the
threshold:

- `power`: the sum has the power of one Signal (each gets 1 / N of it, no clipping): the best
  case, a transmitter with room to spare in its peaks;
- `clip`: the same power, then hard-clipped at the peak of one Signal, as the limiter of a radio
  would: what the intermodulation costs;
- `peak`: each Signal at 1 / N of the amplitude, so the sum never goes above the peak of one:
  the safe case.

See ticket for the parallel Signals and `docs/measurements/parallel/`.
"""

import argparse
import json
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import numpy as np

from bench.channel import apply_channel
from bench.scenarios import SCENARIOS
from bench.threshold import CurvePoint, snr_grid, success_threshold
from vibemodem.core import parallel, presets
from vibemodem.core.mfsk import SAMPLE_RATE, Waveform
from vibemodem.core.turbo_modem import TurboModem

POLICIES = ("power", "clip", "peak")
CENTRE_HZ = 1500.0


def slot_first_tones(preset: str, count: int, gap_hz: float | None = None) -> list[float]:
    """The lowest tone of each of `count` Signals, in slots one next to the other and centred in
    the band, each slot the width of the Signal plus a gap."""
    profile = presets.profile(preset)
    waveform = Waveform(profile.tones, profile.symbol_ms / 1000)
    slot = waveform.occupied_hz + (parallel.gap_hz(preset) if gap_hz is None else gap_hz)
    span = (count - 1) * slot + waveform.occupied_hz
    first = CENTRE_HZ - span / 2
    return [round(first + index * slot, 1) for index in range(count)]


def mix(signals: list[np.ndarray], policy: str) -> np.ndarray:
    """The sum of the Signals as the transmitter would send it."""
    if policy not in POLICIES:
        raise ValueError(f"policy must be one of {', '.join(POLICIES)}, got {policy!r}")
    count = len(signals)
    total = np.sum(signals, axis=0)
    if policy == "peak":
        return total / count
    total = total / np.sqrt(count)  # the power of one Signal
    if policy == "clip":
        peak = float(max(np.abs(signal).max() for signal in signals))
        return np.clip(total, -peak, peak)
    return total


@dataclass(frozen=True)
class Job:
    preset: str
    count: int
    policy: str
    scenario: str
    snr_db_values: list[float]
    trials: int
    seed: int
    max_lead_in_s: float
    tail_s: float
    gap_hz: float | None = None  # None: the one of the application


def run_trial(modems: list[TurboModem], job: Job, snr_db: float, number: int) -> int:
    """How many of the Messages sent side by side the receiver gave back."""
    rng = np.random.default_rng(np.random.SeedSequence(job.seed, spawn_key=(number,)))
    messages = [bytes(rng.integers(0, 256, 12, dtype=np.uint8)) for _ in modems]
    signals = [modem._audio(message) for modem, message in zip(modems, messages, strict=True)]
    power_of_one = float(np.mean(signals[0] ** 2))
    sound = mix(signals, job.policy)
    lead = round(rng.uniform(0, job.max_lead_in_s) * SAMPLE_RATE)
    tail = round(job.tail_s * SAMPLE_RATE)
    recording = np.concatenate([np.zeros(lead), sound, np.zeros(tail)])
    heard = apply_channel(
        recording,
        replace(SCENARIOS[job.scenario].config, snr_db=snr_db),
        job.seed + number,
        power_of_one,
    )
    read = {reception.message for reception in modems[0].demodulate(heard)}
    return len(read & set(messages))


def measure(job: Job) -> dict:
    modems = [
        TurboModem(preset=job.preset, first_tone_hz=first)
        for first in slot_first_tones(job.preset, job.count, job.gap_hz)
    ]
    points, shares = [], []
    for snr_db in job.snr_db_values:
        counts = [run_trial(modems, job, snr_db, number) for number in range(job.trials)]
        whole = sum(count == job.count for count in counts)
        points.append(CurvePoint(snr_db, job.trials, whole))
        shares.append(sum(counts) / (job.count * job.trials))
    return {
        **asdict(job),
        "gap_spacings": (job.gap_hz if job.gap_hz is not None else parallel.gap_hz(job.preset))
        * presets.profile(job.preset).symbol_ms
        / 1000.0,
        "first_tones_hz": slot_first_tones(job.preset, job.count, job.gap_hz),
        "thresholds_db": {
            str(level): success_threshold(points, level) for level in (0.95, 0.9, 0.8)
        },
        "curve": [
            {"snr_db": p.snr_db, "whole": p.successes, "fragments_read": share}
            for p, share in zip(points, shares, strict=True)
        ],
    }


def _run(job: Job) -> dict:
    result = measure(job)
    print(
        f"{job.preset:9} N={job.count} gap {result['gap_spacings']:4.2f} spacings {job.policy:6} "
        f"95%: {result['thresholds_db']['0.95']}",
        flush=True,
    )
    return result


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--presets", nargs="+", default=["standard", "fast"])
    parser.add_argument("--counts", nargs="+", type=int, default=[1, 2, 3, 4])
    parser.add_argument("--policies", nargs="+", default=list(POLICIES), choices=POLICIES)
    parser.add_argument("--scenarios", nargs="+", default=["white"])
    parser.add_argument("--snr-from", type=float, default=-24.0)
    parser.add_argument("--snr-to", type=float, default=-4.0)
    parser.add_argument("--snr-step", type=float, default=2.0)
    parser.add_argument("--trials", type=int, default=40)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--max-lead-in-s", type=float, default=10.0)
    parser.add_argument("--tail-s", type=float, default=1.0)
    parser.add_argument(
        "--gap-hz", type=float, help="between two Signals (default: the application's)"
    )
    parser.add_argument(
        "--gap-spacings", nargs="+", type=float,
        help="gaps in tone spacings of each Preset, instead of --gap-hz (one run for each)",
    )  # fmt: skip
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    grid = snr_grid(args.snr_from, args.snr_to, args.snr_step)

    def spacing_hz(preset: str) -> float:
        return 1000.0 / presets.profile(preset).symbol_ms

    gaps = {
        preset: ([g * spacing_hz(preset) for g in args.gap_spacings] if args.gap_spacings
                 else [args.gap_hz])  # None: the application's gap
        for preset in args.presets
    }  # fmt: skip
    jobs = [
        Job(preset, count, policy, scenario, grid, args.trials, args.seed,
            args.max_lead_in_s, args.tail_s, gap)
        for preset in args.presets for scenario in args.scenarios
        for gap in gaps[preset]
        for count in args.counts for policy in (args.policies if count > 1 else ["power"])
    ]  # fmt: skip
    print(f"{len(jobs)} configurations, {args.trials} trials each", flush=True)
    context = multiprocessing.get_context("spawn")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    partial = args.out.with_suffix(".partial.jsonl")
    results = []
    with ProcessPoolExecutor(max_workers=args.jobs, mp_context=context) as pool:
        with partial.open("w") as kept:
            for result in pool.map(_run, jobs):
                kept.write(json.dumps(result) + "\n")
                kept.flush()
                results.append(result)
    partial.unlink()
    args.out.write_text(
        json.dumps({"schema_version": 1, "seed": args.seed, "trials": args.trials,
                    "snr_db_values": grid, "results": results}, indent=1)
    )  # fmt: skip


if __name__ == "__main__":
    main()
