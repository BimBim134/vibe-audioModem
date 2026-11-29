# ruff: noqa: E501  (the SVG and HTML strings are long on purpose)
"""A readable report, in one offline HTML file, of the wide-band study (ticket #55).

    uv run python -m bench.wide_band_report docs/measurements/wide-band --out report.html

It reads `wide-band.json` (wide waveforms at the airtime of a Preset) and, when it exists,
`speed.json` (the shortest Transmissions), and draws everything as inline SVG: no script, no link.
"""

import argparse
import html
import json
import math
from pathlib import Path

import numpy as np

from bench.channel import _profile_weights

SCENARIOS = {
    "white": "Bruit blanc",
    "nfm-voice": "NFM (bruit plat)",
    "fm-discriminator": "Discriminateur FM (f²)",
    "pink": "Bruit rose (1/f)",
}
PLACEMENTS = ("low", "middle", "high")
PLACEMENT_LABELS = {"low": "bas", "middle": "milieu", "high": "haut"}
# Okabe-Ito: distinguishable with the common colour-blindness types; each also has its own marker.
COLOURS = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#555555"]
MARKERS = ["circle", "square", "diamond", "triangle", "circle", "square", "diamond"]
PAYLOAD_BITS = 136  # a Fragment of 17 bytes
FRAME_BITS = 412


def _marker(kind: str, x: float, y: float, colour: str, size: float = 4.5) -> str:
    if kind == "square":
        return f'<rect x="{x - size:.1f}" y="{y - size:.1f}" width="{2 * size}" height="{2 * size}" fill="{colour}"/>'
    if kind == "diamond":
        pts = f"{x},{y - size - 1} {x + size + 1},{y} {x},{y + size + 1} {x - size - 1},{y}"
        return f'<polygon points="{pts}" fill="{colour}"/>'
    if kind == "triangle":
        pts = f"{x},{y - size - 1} {x + size + 1},{y + size} {x - size - 1},{y + size}"
        return f'<polygon points="{pts}" fill="{colour}"/>'
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{size}" fill="{colour}"/>'


def _values(results: list[dict], candidate: str, scenario: str) -> list[float | None]:
    out = []
    for placement in PLACEMENTS:
        row = next(
            r for r in results
            if r["candidate"] == candidate and r["scenario"] == scenario
            and r["placement"] == placement
        )  # fmt: skip
        out.append(row["thresholds_db"]["0.95"])
    return out


def threshold_panels(results: list[dict]) -> str:
    """One small chart per noise profile: the threshold of each candidate at three places."""
    candidates = list(dict.fromkeys(r["candidate"] for r in results))
    width, height, left, top, right, bottom = 250, 210, 38, 14, 10, 34
    lo, hi = -30.0, -8.0  # dB; the better (lower) threshold is at the top

    def y_of(db):
        return top + (db - lo) / (hi - lo) * (height - top - bottom)

    panels = []
    for scenario, title in SCENARIOS.items():
        parts = [
            f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape(title)}">'
        ]
        for db in range(-28, -7, 4):
            y = y_of(db)
            parts.append(
                f'<line x1="{left}" x2="{width - right}" y1="{y:.1f}" y2="{y:.1f}" class="grid"/>'
            )
            parts.append(
                f'<text x="{left - 5}" y="{y + 3:.1f}" class="tick" text-anchor="end">{db}</text>'
            )
        xs = [left + (width - left - right) * f for f in (0.12, 0.5, 0.88)]
        for x, label in zip(xs, PLACEMENTS, strict=True):
            parts.append(
                f'<text x="{x:.1f}" y="{height - bottom + 16}" class="tick" text-anchor="middle">{PLACEMENT_LABELS[label]}</text>'
            )
        parts.append(
            f'<text x="{(left + width - right) / 2}" y="{height - 4}" class="axis" text-anchor="middle">place du Signal dans la bande</text>'
        )
        for index, candidate in enumerate(candidates):
            colour, marker = COLOURS[index % len(COLOURS)], MARKERS[index % len(MARKERS)]
            values = _values(results, candidate, scenario)
            points = [(x, y_of(v)) for x, v in zip(xs, values, strict=True) if v is not None]
            if len(points) > 1:
                path = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
                parts.append(
                    f'<polyline points="{path}" fill="none" stroke="{colour}" stroke-width="1.8"/>'
                )
            parts += [_marker(marker, x, y, colour) for x, y in points]
        parts.append("</svg>")
        panels.append(
            f"<figure><figcaption>{html.escape(title)}</figcaption>{''.join(parts)}</figure>"
        )
    legend = "".join(
        f'<span class="key"><svg width="16" height="12" viewBox="0 0 16 12">{_marker(MARKERS[i % 7], 8, 6, COLOURS[i % 7], 4)}</svg>{html.escape(c)}</span>'
        for i, c in enumerate(candidates)
    )
    return f'<div class="panels">{"".join(panels)}</div><p class="legend">{legend}</p>'


def noise_shapes() -> str:
    """Where the noise sits in the audio, for the profiles, with the width of three Signals."""
    freqs = np.linspace(300, 2800, 400)
    width, height, left, top, right, bottom = 560, 250, 44, 12, 14, 38
    lo, hi = -25.0, 15.0

    def x_of(f):
        return left + (f - 300) / 2500 * (width - left - right)

    def y_of(db):
        return top + (hi - db) / (hi - lo) * (height - top - bottom)

    parts = [
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="Forme du bruit selon le profil">'
    ]
    for db in range(-20, 16, 10):
        parts.append(
            f'<line x1="{left}" x2="{width - right}" y1="{y_of(db):.1f}" y2="{y_of(db):.1f}" class="grid"/>'
        )
        parts.append(
            f'<text x="{left - 5}" y="{y_of(db) + 3:.1f}" class="tick" text-anchor="end">{db:+d}</text>'
        )
    for f in (500, 1000, 1500, 2000, 2500):
        parts.append(
            f'<text x="{x_of(f):.1f}" y="{height - bottom + 14}" class="tick" text-anchor="middle">{f}</text>'
        )
    parts.append(
        f'<text x="{(left + width - right) / 2}" y="{height - 6}" class="axis" text-anchor="middle">fréquence audio (Hz)</text>'
    )
    for (scenario, _), colour in zip(list(SCENARIOS.items())[1:], COLOURS[1:4], strict=True):
        power = 20 * np.log10(
            np.maximum(_profile_weights(scenario, np.fft.rfftfreq(48000 * 4, 1 / 48000)), 1e-9)
        )
        grid = np.fft.rfftfreq(48000 * 4, 1 / 48000)
        values = np.interp(freqs, grid, power)
        path = " ".join(
            f"{x_of(f):.1f},{y_of(float(np.clip(v, lo, hi))):.1f}"
            for f, v in zip(freqs, values, strict=True)
        )
        parts.append(f'<polyline points="{path}" fill="none" stroke="{colour}" stroke-width="2"/>')
    parts.append(
        f'<line x1="{left}" x2="{width - right}" y1="{y_of(0):.1f}" y2="{y_of(0):.1f}" stroke="{COLOURS[0]}" stroke-width="2"/>'
    )
    # Three Signals: 116 Hz (a Preset), 453 Hz, 1700 Hz, drawn as bars at the bottom.
    for label, size, start, row in (
        ("Preset standard : 116 Hz", 116, 400, 0),
        ("16 tonalités : 453 Hz", 453, 400, 1),
        ("64 tonalités : 1 700 Hz", 1700, 400, 2),
    ):
        y = height - bottom - 36 + row * 11
        parts.append(
            f'<rect x="{x_of(start):.1f}" y="{y}" width="{x_of(start + size) - x_of(start):.1f}" height="6" rx="2" fill="#888"/>'
        )
        parts.append(
            f'<text x="{x_of(start + size) + 5:.1f}" y="{y + 6}" class="tick">{label}</text>'
        )
    parts.append("</svg>")
    keys = "".join(
        f'<span class="key"><svg width="22" height="8"><line x1="0" x2="22" y1="4" y2="4" stroke="{c}" stroke-width="2"/></svg>{html.escape(t)}</span>'
        for (s, t), c in zip(SCENARIOS.items(), COLOURS[:4], strict=True)
    )
    return f'<div class="wide">{"".join(parts)}</div><p class="legend">{keys}</p>'


def frame_seconds(tones: int, symbol_ms: float, copies: int = 1) -> float:
    bits = tones.bit_length() - 1
    return (32 + math.ceil(FRAME_BITS * copies / bits)) * symbol_ms / 1000


def speed_section(speed: dict | None) -> str:
    if speed is None:
        return "<p class='note'>Les mesures de vitesse sont en cours : relancez ce rapport quand <code>speed.json</code> existe.</p>"
    results = speed["results"]
    candidates = list(dict.fromkeys(r["candidate"] for r in results))
    rows = []
    points = []
    for name in candidates:
        one = next(r for r in results if r["candidate"] == name)
        tones, symbol_ms = one["tones"], one["symbol_ms"]
        seconds = frame_seconds(tones, symbol_ms)
        rate = PAYLOAD_BITS / seconds
        worst = {
            s: max((v for v in _values(results, name, s) if v is not None), default=None)
            for s in SCENARIOS
        }
        best = {
            s: min((v for v in _values(results, name, s) if v is not None), default=None)
            for s in SCENARIOS
        }
        points.append((name, rate, best["white"], worst["white"], worst["nfm-voice"]))
        rows.append(
            f"<tr><td>{html.escape(name)}</td><td>{seconds:.1f} s</td><td>{rate:.0f}</td>"
            f"<td>{(tones - 1) * 1000 / symbol_ms:.0f} Hz</td>"
            + "".join(
                f"<td class='{_cls(worst[s])}'>{_fmt(best[s])} … {_fmt(worst[s])}</td>"
                for s in SCENARIOS
            )
            + "</tr>"
        )
    head = "".join(
        f"<th>{html.escape(t)}<br><small>meilleure … pire place</small></th>"
        for t in SCENARIOS.values()
    )
    table = (
        "<table><thead><tr><th>Forme d'onde</th><th>Durée d'une Trame</th><th>Débit utile (bit/s)</th><th>Largeur</th>"
        f"{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>"
        "<p class='note'>Seuil à 95 % en dB (plus négatif = lit plus bas dans le bruit). "
        "En vert, la pire place tient −10 dB ; en orange, la meilleure tient −10 dB mais pas la pire ; en rouge, aucune ne le tient.</p>"
    )
    return table + _speed_chart(points)


def _fmt(value: float | None) -> str:
    return "—" if value is None else f"{value:g}"


def _cls(worst: float | None) -> str:
    return "bad" if worst is None or worst > -10 else "ok"


def _speed_chart(points: list[tuple]) -> str:
    width, height, left, top, right, bottom = 560, 280, 46, 14, 20, 40
    lo, hi = -22.0, -2.0
    rmax = max(p[1] for p in points) * 1.12

    def x_of(rate):
        return left + rate / rmax * (width - left - right)

    def y_of(db):
        return top + (db - lo) / (hi - lo) * (height - top - bottom)

    parts = [f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="Seuil et débit utile">']
    for db in range(-20, -1, 4):
        parts.append(
            f'<line x1="{left}" x2="{width - right}" y1="{y_of(db):.1f}" y2="{y_of(db):.1f}" class="grid"/>'
        )
        parts.append(
            f'<text x="{left - 5}" y="{y_of(db) + 3:.1f}" class="tick" text-anchor="end">{db}</text>'
        )
    parts.append(
        f'<line x1="{left}" x2="{width - right}" y1="{y_of(-10):.1f}" y2="{y_of(-10):.1f}" stroke="#D55E00" stroke-dasharray="5 4" stroke-width="1.5"/>'
    )
    parts.append(
        f'<text x="{width - right}" y="{y_of(-10) - 5:.1f}" class="tick" text-anchor="end" fill="#D55E00">limite −10 dB</text>'
    )
    for rate in range(0, int(rmax), 20):
        parts.append(
            f'<text x="{x_of(rate):.1f}" y="{height - bottom + 14}" class="tick" text-anchor="middle">{rate}</text>'
        )
    parts.append(
        f'<text x="{(left + width - right) / 2}" y="{height - 6}" class="axis" text-anchor="middle">débit utile (bit/s) — plus à droite = plus rapide</text>'
    )
    for index, (name, rate, best, worst, _) in enumerate(points):
        if best is None:
            continue
        colour = COLOURS[index % len(COLOURS)]
        if worst is not None:
            parts.append(
                f'<line x1="{x_of(rate):.1f}" x2="{x_of(rate):.1f}" y1="{y_of(best):.1f}" y2="{y_of(worst):.1f}" stroke="{colour}" stroke-width="2" opacity=".5"/>'
            )
        parts.append(_marker(MARKERS[index % len(MARKERS)], x_of(rate), y_of(best), colour))
        parts.append(
            f'<text x="{x_of(rate) + 7:.1f}" y="{y_of(best) + 3:.1f}" class="tick">{html.escape(name)}</text>'
        )
    parts.append("</svg>")
    return (
        '<div class="wide">' + "".join(parts) + "</div>"
        "<p class='note'>Chaque point est le seuil dans le bruit blanc (meilleure place). Le trait pâle descend jusqu'à la pire des trois places. "
        "Plus un point est haut, plus la forme d'onde lit bas dans le bruit : elle doit rester <b>en dessous</b> de la ligne orange.</p>"
    )


CSS = """
:root { --bg:#fff; --text:#1d1d1f; --soft:#666; --line:#d9d9de; --card:#f6f6f8; --accent:#D55E00; }
@media (prefers-color-scheme: dark) { :root { --bg:#151419; --text:#f2f2f3; --soft:#a0a0a8; --line:#3a3a42; --card:#1e1d24; } }
* { box-sizing: border-box; }
body { margin: 0 auto; max-width: 62rem; padding: 1.2rem 16px 4rem; background: var(--bg); color: var(--text); font: 16px/1.55 system-ui, sans-serif; }
h1 { font-size: 1.7rem; margin: .6rem 0 .2rem; } h2 { font-size: 1.25rem; margin: 2.4rem 0 .4rem; border-top: 1px solid var(--line); padding-top: 1rem; }
.lead { color: var(--soft); margin-top: 0; } .note { color: var(--soft); font-size: .88rem; }
.card { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: .7rem 1rem; margin: .8rem 0; }
.answer { border-left: 4px solid var(--accent); }
.panels { display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: .8rem; }
figure { margin: 0; } figcaption { font-weight: 600; font-size: .92rem; margin: 0 0 .2rem 38px; }
svg { width: 100%; height: auto; display: block; } .wide { max-width: 40rem; }
.grid { stroke: var(--line); stroke-width: 1; } .tick { fill: var(--soft); font-size: 10.5px; } .axis { fill: var(--soft); font-size: 11px; }
.key svg { width: auto; display: inline-block; flex: none; }
.legend { display: flex; flex-wrap: wrap; gap: .3rem 1rem; font-size: .85rem; margin: .5rem 0; } .key { display: inline-flex; align-items: center; gap: .35rem; }
table { border-collapse: collapse; width: 100%; font-size: .85rem; display: block; overflow-x: auto; }
th, td { border: 1px solid var(--line); padding: .35rem .5rem; text-align: left; white-space: nowrap; } th { background: var(--card); }
td.ok { background: rgba(0,158,115,.18); } td.bad { background: rgba(213,94,0,.16); }
code { background: var(--card); padding: 0 .25rem; border-radius: 4px; }
"""


def build(directory: Path) -> str:
    wide = json.loads((directory / "wide-band.json").read_text())
    speed_path = directory / "speed.json"
    speed = json.loads(speed_path.read_text()) if speed_path.exists() else None
    return f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Que vaut la bande vide d'un canal FM ?</title><style>{CSS}</style></head><body>
<h1>Que vaut la bande vide d'un canal FM ?</h1>
<p class="lead">Étude du ticket #55. Un canal FM de voix fait environ 2 400 Hz de large ; nos Presets n'en occupent que 29 à 212 Hz. Remplir la bande aiderait-il ?</p>

<h2>La réponse en bref</h2>
<div class="card answer">
<p><b>1. Dans le bruit blanc, élargir le Signal ne rend pas la lecture possible plus bas.</b> À durée égale, tous les Signaux larges sont environ 2 dB <i>moins bons</i> que le Preset <code>standard</code> (−14 contre −16 dB).</p>
<p><b>2. Ce qui compte, c'est <i>où</i> on place le Signal.</b> Si le bruit n'est pas plat, la même émission étroite passe de −28 dB à −12 dB selon sa place : jusqu'à 16 dB d'écart. La bande « vide » a de la valeur parce qu'elle contient un endroit calme, pas parce qu'on peut la remplir.</p>
<p><b>3. La bonne place dépend de la radio.</b> Discriminateur FM : le bas de la bande est calme. Bruit rose : c'est le haut. NFM avec de-emphasis (voix) : tout est pareil.</p>
</div>

<h2>Comment fonctionne le signal</h2>
<p>Le modem envoie un symbole à la fois, sous la forme d'une seule tonalité parmi M. Chaque symbole porte log₂(M) bits. Les tonalités sont espacées de 1 / (durée du symbole) pour ne pas se gêner, donc <b>la largeur est environ M / durée du symbole</b>. 8 tonalités de 80 ms : 116 Hz. 64 tonalités de 40 ms : 1 700 Hz. La Trame est fixe (412 bits codés) ; seul le nombre de symboles change.</p>

<h2>Où se trouve le bruit ?</h2>
<p>Le bruit d'une radio n'est pas forcément « blanc ». Selon le mode et la sortie audio, sa forme change. Pour une même quantité totale de bruit dans 300 à 2 800 Hz, voici les quatre profils simulés, avec la largeur de trois Signaux (barres grises) :</p>
{noise_shapes()}
<p class="note">En dB par rapport au bruit blanc de même puissance totale. Le discriminateur FM sans de-emphasis (port de données) a très peu de bruit vers 300–600 Hz, et beaucoup vers 2 500 Hz. Le bruit rose fait l'inverse.</p>

<h2>Résultat 1 : à durée égale, élargir ne gagne rien</h2>
<p>Les formes d'onde ci-dessous durent toutes 12 à 15 s (comme <code>standard</code>). Les bits en plus qu'offre un alphabet plus grand servent à répéter la Trame, que le récepteur additionne. Le graphique donne le seuil à 95 % (SNR minimal pour lire 95 % des Messages) à trois places du Signal. <b>Plus c'est haut, meilleur c'est.</b></p>
{threshold_panels(wide["results"])}
<div class="card"><p>Lecture : <b>bruit blanc et NFM</b> : lignes plates, rien ne dépend de la place, et <code>standard</code> (bleu) est le meilleur. <b>Discriminateur FM</b> : <code>standard</code> en bas de bande atteint −28 dB, mais seulement −12 dB en haut ; plus le Signal est large, plus il perd son avantage. <b>Bruit rose</b> : l'inverse, haut de bande meilleur.</p></div>

<h2>Résultat 2 : la vitesse, avec un seuil de −10 dB</h2>
<p>Si on accepte de perdre des dB, que gagne-t-on en vitesse ? Chaque forme d'onde ci-dessous envoie la Trame une seule fois, aussi court que possible. Débit utile = 17 octets (136 bits) par Trame.</p>
{speed_section(speed)}

<h2>Ce que cela suggère</h2>
<div class="card">
<p>• Ne pas remplir la bande pour gagner de la portée : cela ne marche pas dans le bruit blanc et cela perd dans les autres profils.</p>
<p>• Aider l'opérateur à <b>choisir où émettre</b> : l'application voit déjà le spectre sans signal ; elle pourrait proposer la fréquence la plus calme dans « Send at ». Le gain réel peut atteindre 4 à 16 dB sur certaines radios.</p>
<p>• Pour la vitesse, la grille ci-dessus dit quelle forme d'onde tient le mieux −10 dB.</p>
</div>
<p class="note">Simulateur du banc (<code>bench/wide_band.py</code>), {wide["trials"]} essais par point, graine {wide["seed"]}, Messages de {wide["message_bytes"]} octets cachés à un moment aléatoire. Les seuils réels d'une radio seront mesurés sur le terrain (#23).</p>
</body></html>
"""


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("directory", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    args.out.write_text(build(args.directory), encoding="utf-8")


if __name__ == "__main__":
    main()
