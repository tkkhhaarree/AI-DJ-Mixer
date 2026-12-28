"""Check every song's beat grid against its kick drum, without listening.

Uses the Demucs drum stem (stems/<song>/drums.flac, made by
colab/stems_demucs.ipynb), so the bassline can't be mistaken for kicks.

For every grid beat, look within a fifth of a beat either side for the kick's
attack: the first moment the drum envelope reaches half of that window's
peak. Only clear hits count (at least 3x louder than just before). Then:
  offset  median kick-minus-beat time, ms. Negative = kick before the beat.
          A constant offset of the whole grid.
  spread  median |offset of a beat - offset|, ms: how tightly beats sit on kicks
  drift   largest change of the median offset between eighths of the song,
          ms: a slightly wrong tempo, or a song that changes tempo
  hits    share of beats with a kick near the main offset (breakdowns have none)

Why the attack and not the low end: hard trance kicks have a sweeping sub
"boom" that peaks up to ~90 ms after the attack, so a low-pass detector put
those kicks 90 ms late although the grid was right.

Self-test: the grid is also measured shifted by +20 ms and -30 ms; a working
check must report offsets 20 ms lower / 30 ms higher (within 3 ms).

Results are printed and stored in the songs table (grid_kick_* columns).
Run:  .venv\\Scripts\\python check_grid.py
"""

import time
from pathlib import Path

import numpy as np
import scipy.signal as ss
import soundfile as sf

import db

ROOT = Path(__file__).parent
STEMS_DIR = ROOT / "stems"
SET_NAME = "asot_ibiza_2026"
SAMPLE_RATE = 44100
ENVELOPE_HZ = 200  # smoothing of the drum envelope: ~1 ms time resolution
WINDOW_BEATS = 0.2  # search this far either side of a beat (hi-hats sit at 0.5)
MIN_HIT_RATIO = 3.0  # a clear hit is this many times louder than just before it
KICK_NEAR_MS = 25.0  # hits this close to the song's main offset count as kicks
MIN_CHUNK_HITS = 16  # an eighth of the song needs this many kicks to count for drift
# Report thresholds
MAX_OFFSET_MS = 20.0  # beyond this, two songs mixed on their grids would flam
MAX_SPREAD_MS = 5.0
MAX_DRIFT_MS = 20.0
SELF_TEST_SHIFTS_MS = (20.0, -30.0)
SELF_TEST_TOLERANCE_MS = 3.0

_SMOOTH = ss.butter(2, ENVELOPE_HZ, "lowpass", fs=SAMPLE_RATE, output="sos")


def drum_envelope(song) -> np.ndarray:
    drums, _ = sf.read(STEMS_DIR / Path(song["file"]).stem / "drums.flac")
    drums = drums.mean(axis=1)
    return np.sqrt(np.clip(ss.sosfiltfilt(_SMOOTH, drums**2), 0, None))


def kick_offsets(beats: np.ndarray, env: np.ndarray, period: float) -> np.ndarray:
    """Kick-minus-beat time (ms) per beat; NaN where there is no clear hit."""
    w = period * WINDOW_BEATS
    out = np.full(len(beats), np.nan)
    for k, b in enumerate(beats):
        lo, hi = int((b - w) * SAMPLE_RATE), int((b + w) * SAMPLE_RATE)
        if lo < 0 or hi >= len(env):
            continue
        seg = env[lo:hi]
        i = int(np.argmax(seg >= 0.5 * seg.max()))
        before = np.median(seg[: max(1, i)])
        if seg.max() > MIN_HIT_RATIO * (before + 1e-9):
            out[k] = ((lo + i) / SAMPLE_RATE - b) * 1000
    return out


def summarise(offsets: np.ndarray) -> dict:
    """Breakdowns and intros have no kick, and there the search finds other
    drum sounds far from the kick time. So only hits near the song's main
    offset count as kicks; a slow real drift still shows, eighth by eighth."""
    hits = offsets[~np.isnan(offsets)]
    offset = float(np.median(hits))
    kicks = np.where(np.abs(offsets - offset) <= KICK_NEAR_MS, offsets, np.nan)
    offset = float(np.nanmedian(kicks))
    chunk_medians = [
        np.nanmedian(c) for c in np.array_split(kicks, 8) if np.sum(~np.isnan(c)) >= MIN_CHUNK_HITS
    ]
    return {
        "grid_kick_offset_ms": round(offset, 1),
        "grid_kick_spread_ms": round(float(np.nanmedian(np.abs(kicks - offset))), 1),
        "grid_kick_drift_ms": round(float(np.ptp(chunk_medians)), 1) if len(chunk_medians) > 1 else None,
        "grid_kick_hits": round(float(np.sum(~np.isnan(kicks)) / len(offsets)), 3),
    }


def check(song) -> dict:
    env = drum_envelope(song)
    beats = db.from_blob(song["beats"]).astype(float)
    period = 60 / song["bpm"]
    result = summarise(kick_offsets(beats, env, period))
    passed = all(
        abs(summarise(kick_offsets(beats + s / 1000, env, period))["grid_kick_offset_ms"]
            - (result["grid_kick_offset_ms"] - s)) <= SELF_TEST_TOLERANCE_MS
        for s in SELF_TEST_SHIFTS_MS
    )
    return {**result, "grid_kick_self_test": int(passed)}


def verdict(r: dict) -> str:
    if not r["grid_kick_self_test"]:
        return "check unreliable"
    problems = []
    if abs(r["grid_kick_offset_ms"]) > MAX_OFFSET_MS:
        problems.append(f"grid {'late' if r['grid_kick_offset_ms'] < 0 else 'early'}")
    if r["grid_kick_spread_ms"] > MAX_SPREAD_MS:
        problems.append("loose")
    if r["grid_kick_drift_ms"] is not None and r["grid_kick_drift_ms"] > MAX_DRIFT_MS:
        problems.append("drifts")
    return ", ".join(problems) or "ok"


def main() -> None:
    con = db.connect()
    songs = db.set_songs(con, SET_NAME)
    started = time.time()
    counts: dict[str, int] = {}
    print(f"{'#':>3} {'bpm':>6} {'offset':>6} {'spread':>6} {'drift':>5} {'hits':>4}  verdict           track")
    for s in songs:
        r = check(s)
        con.execute(
            f"UPDATE songs SET {', '.join(f'{k} = :{k}' for k in r)} WHERE id = :id", {**r, "id": s["id"]}
        )
        con.commit()
        v = verdict(r)
        key = "ok" if v == "ok" else ("unreliable" if v == "check unreliable" else "flagged")
        counts[key] = counts.get(key, 0) + 1
        drift = f"{r['grid_kick_drift_ms']:5.1f}" if r["grid_kick_drift_ms"] is not None else "    -"
        print(f"{s['position']:>3} {s['bpm']:6.1f} {r['grid_kick_offset_ms']:6.1f} {r['grid_kick_spread_ms']:6.1f} "
              f"{drift} {r['grid_kick_hits']:4.0%}  {v:<17} {s['title']}", flush=True)
    print(f"\n{counts}  ({time.time() - started:.0f}s)")


if __name__ == "__main__":
    main()
