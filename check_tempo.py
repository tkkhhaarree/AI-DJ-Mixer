"""Compare our detected BPM with Spotify's BPM for each track of a tracklist.

Caveat: Spotify's figure is for the "(Mixed)" version inside the DJ mix, where
the DJ may have sped a track up or slowed it down a little to match its
neighbours. So a gap of a few percent is not always our error.

Run:  .venv\\Scripts\\python check_tempo.py
"""

import csv
import json
from pathlib import Path

ROOT = Path(__file__).parent
TRACKLIST = ROOT / "data" / "tracklists" / "asot_ibiza_2026.csv"
CACHE_FILE = ROOT / "cache" / "analysis.json"

CLOSE_BPM = 1.0  # within this many BPM counts as a match
PITCHED_PCT = 6.0  # within this many % could just be the DJ's pitch change


def main() -> None:
    analysis = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    with TRACKLIST.open(encoding="utf-8", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["file"]]

    counts = {"match": 0, "pitched?": 0, "octave": 0, "wrong": 0}
    errors = []
    print(f"{'#':>3} {'ours':>7} {'spotify':>7} {'diff':>6}  verdict    track")
    for r in rows:
        ours = analysis[r["file"]]["bpm"]
        ref = float(r["mix_bpm_spotify"])
        diff = ours - ref
        pct = abs(diff) / ref * 100
        if abs(diff) <= CLOSE_BPM:
            verdict = "match"
        elif pct <= PITCHED_PCT:
            verdict = "pitched?"
        elif min(abs(ours * 2 - ref), abs(ours / 2 - ref)) <= ref * PITCHED_PCT / 100:
            verdict = "octave"
        else:
            verdict = "wrong"
        counts[verdict] += 1
        errors.append(abs(diff))
        print(f"{r['position']:>3} {ours:7.2f} {ref:7.2f} {diff:+6.2f}  {verdict:<9}  {r['artist']} – {r['title']}")

    n = len(rows)
    print()
    for k, v in counts.items():
        print(f"{k:>9}: {v}/{n} ({v / n:.0%})")
    errors.sort()
    print(f"median |diff|: {errors[n // 2]:.2f} BPM")


if __name__ == "__main__":
    main()
