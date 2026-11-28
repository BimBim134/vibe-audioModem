"""What does the unused band of an FM channel buy? Wide waveforms at the same airtime.

Orthogonal M-FSK takes about M / symbol duration of band, so to fill a 300-3,000 Hz channel the
symbols must be short and the tones many. The bits they carry per symbol are spent on repeating
the coded Frame (the repetitions are added at the receiver), so that a Transmission lasts as long
as a Preset of today instead of being shorter. Each candidate is measured on white noise and on
the noise profiles of a radio, with the Signal placed at the low end, the middle and the high end
of the band, because an empty band is only free if its noise is no worse than where the Presets
sit. See ticket #55 and `docs/measurements/wide-band/`.
"""

import argparse
import json
import math
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from pathlib import Path

from bench.bandwidth import measure_band
from bench.scenarios import SCENARIOS
from bench.sweep import LEVELS, Job
from bench.threshold import load_modem, measure_curve, snr_grid, success_threshold
from vibemodem.core.mfsk import SAMPLE_RATE, SEARCH_BAND_HZ

# name: (tones, symbol duration in ms, copies of the coded Frame)
CANDIDATES = {
    "standard (8 x 80 ms, reference)": (8, 80.0, 1),
    "8 x 40 ms, 2 copies": (8, 40.0, 2),
    "16 x 40 ms, 3 copies": (16, 40.0, 3),
    "32 x 40 ms, 4 copies": (32, 40.0, 4),
    "64 x 40 ms, 4 copies": (64, 40.0, 4),
    "64 x 40 ms, 5 copies": (64, 40.0, 5),
    "64 x 80 ms, 2 copies": (64, 80.0, 2),
}
# The speed grid: one copy of the coded Frame, the Transmission as short as the waveform allows.
SPEED_CANDIDATES = {
    "8 x 40 ms (fast, reference)": (8, 40.0, 1),
    "16 x 40 ms": (16, 40.0, 1),
    "32 x 40 ms": (32, 40.0, 1),
    "64 x 40 ms": (64, 40.0, 1),
    "8 x 20 ms": (8, 20.0, 1),
    "16 x 20 ms": (16, 20.0, 1),
    "32 x 20 ms": (32, 20.0, 1),
    "8 x 10 ms": (8, 10.0, 1),
    "16 x 10 ms": (16, 10.0, 1),
}
GRIDS = {"equal-airtime": CANDIDATES, "speed": SPEED_CANDIDATES}
PLACEMENTS = {"low": 0.0, "middle": 0.5, "high": 1.0}  # where in the room the Signal sits
SCENARIO_NAMES = ["white", "fm-discriminator", "nfm-voice", "pink"]


def first_tone_hz(tones: int, symbol_ms: float, placement: float) -> float:
    """The lowest tone for a Signal that hugs the low end (0), the middle (0.5) or the high end
    (1) of the band, with the room the receiver wants around it."""
    spacing = 1000.0 / symbol_ms
    low = SEARCH_BAND_HZ[0] + 2 * spacing
    high = SEARCH_BAND_HZ[1] - (tones + 1) * spacing
    return round(low + placement * (high - low), 1)


def build_jobs(args) -> list[tuple[dict, Job]]:
    grid = snr_grid(args.snr_from, args.snr_to, args.snr_step)
    jobs = []
    for name, (tones, symbol_ms, copies) in GRIDS[args.grid].items():
        for scenario in args.scenarios:
            for where, share in PLACEMENTS.items():
                options = {
                    "tones": tones,
                    "symbol_ms": symbol_ms,
                    "repetitions": copies,
                    "first_tone_hz": first_tone_hz(tones, symbol_ms, share),
                }
                label = {"candidate": name, "scenario": scenario, "placement": where}
                jobs.append(
                    (
                        label,
                        Job(
                            modem="vibemodem.core.turbo_modem:TurboModem",
                            options=options,
                            scenario=scenario,
                            snr_db_values=grid,
                            trials=args.trials,
                            seed=args.seed,
                            message_bytes=args.message_bytes,
                            max_lead_in_s=args.max_lead_in_s,
                            tail_s=args.tail_s,
                            freq_offset_range_hz=(0.0, 0.0),  # the placement is fixed, not drawn
                            drop_db=20.0,
                        ),
                    )
                )
    return jobs


def _measure(job: Job) -> dict:
    """One configuration: the curve, the thresholds, the airtime and the band. Like the sweep,
    but a Transmission too short for the band measurement (about 1.4 s) gets the span between
    its outer tones instead."""
    modem = load_modem(job.modem, job.options)
    points = measure_curve(
        modem,
        preset="standard",
        snr_db_values=job.snr_db_values,
        trials=job.trials,
        seed=job.seed,
        message_bytes=job.message_bytes,
        channel=SCENARIOS[job.scenario].config,
        max_lead_in_s=job.max_lead_in_s,
        tail_s=job.tail_s,
        freq_offset_range_hz=job.freq_offset_range_hz,
    )
    seconds = modem.frame_samples() * job.options.get("repetitions", 1) / SAMPLE_RATE
    span = (job.options["tones"] - 1) * 1000.0 / job.options["symbol_ms"]
    try:
        (low, high), seconds = measure_band(modem, "standard", 3, job.message_bytes, 1, job.drop_db)
        span = high - low
    except ValueError:
        pass
    thresholds = {str(level): success_threshold(points, level) for level in LEVELS}
    return {
        **job.options,
        "modem_parameters": getattr(modem, "parameters", None),
        "bandwidth_hz": span,
        "transmission_seconds": seconds,
        "thresholds_db": thresholds,
        "energy_db": {
            level: None if snr is None else snr + 10 * math.log10(seconds)
            for level, snr in thresholds.items()
        },
        "curve": [{**asdict(p), "success_rate": p.success_rate} for p in points],
    }


def _run(item: tuple[dict, Job]) -> dict:
    label, job = item
    result = _measure(job)
    print(
        f"{label['candidate']:34} {label['scenario']:17} {label['placement']:7} "
        f"95%: {result['thresholds_db']['0.95']}  90%: {result['thresholds_db']['0.9']}",
        flush=True,
    )
    return {**label, **result}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--grid", choices=sorted(GRIDS), default="equal-airtime",
        help="equal-airtime: wide waveforms as long as a Preset; speed: the shortest Transmissions",
    )  # fmt: skip
    parser.add_argument("--scenarios", nargs="+", default=SCENARIO_NAMES, choices=sorted(SCENARIOS))
    parser.add_argument("--snr-from", type=float, default=-22.0)
    parser.add_argument("--snr-to", type=float, default=-8.0)
    parser.add_argument("--snr-step", type=float, default=2.0)
    parser.add_argument("--trials", type=int, default=100)
    parser.add_argument("--message-bytes", type=int, default=12)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--max-lead-in-s", type=float, default=10.0)
    parser.add_argument("--tail-s", type=float, default=1.0)
    parser.add_argument("--jobs", type=int, default=4, help="configurations measured at once")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    jobs = build_jobs(args)
    print(f"{len(jobs)} configurations, {args.trials} trials each", flush=True)
    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(max_workers=args.jobs, mp_context=context) as pool:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        partial = args.out.with_suffix(".partial.jsonl")
        results = []
        with partial.open("w") as kept:  # a crash loses only the configurations still running
            for result in pool.map(_run, jobs):
                kept.write(json.dumps(result) + "\n")
                kept.flush()
                results.append(result)
    partial.unlink()
    args.out.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "seed": args.seed,
                "trials": args.trials,
                "message_bytes": args.message_bytes,
                "snr_db_values": snr_grid(args.snr_from, args.snr_to, args.snr_step),
                "results": results,
            },
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
