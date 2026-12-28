"""Render a beat-matched DJ transition between two songs, using their stems.

How the transition works (32 bars, like a DJ blending two extended mixes):
  bars  0- 8  B's drums fade in under A, without their low end (kick body)
  bars  8-16  B's melodies/pads ("other") fade in
  bar  16     low swap: A's bass and kick lows out, B's in, on the downbeat.
              Two kicks or two basslines at once sound muddy and add up to
              twice the level, which is why DJs cut the incoming track's lows
              and swap them over in one go.
  bars 16-24  B's vocals fade in
  bars 16-28  A's melodies and vocals fade out
  bars 24-32  A's drums (what's left above the lows) fade out; then only B

Beat matching: B is resampled so its beat grid has A's tempo exactly, then
placed so B's first downbeat lands on the transition's first downbeat. Both
grids sit on the kick attack (check_grid.py), so kicks line up too.
Resampling changes pitch with tempo, like a turntable without key lock: fine
for the small changes DJs make (147 -> 146 BPM is 12 cents, unnoticeable).
Larger changes need a time-stretcher instead; refused above MAX_RESAMPLE_PCT.

Phrase placement: extended mixes end on a phrase, so the transition starts
TRANSITION_BARS before A's last bar with drums. B enters from its first bar.

The stems sum to the original only to within ~2% (Demucs isn't exact), so
the difference is added to "other": each song still sums to its original.

Run:  .venv\\Scripts\\python mix.py            (set positions 31 -> 32)
      .venv\\Scripts\\python mix.py 23 24      (any two set positions)
Output: renders/mixes/<A> -> <B>.mp3 (git-ignored), plus a timeline.
"""

import json
import re
import sys
from pathlib import Path

import librosa
import numpy as np
import scipy.ndimage as nd
import scipy.signal as ss
import soundfile as sf

import check_grid
import db

ROOT = Path(__file__).parent
AUDIO_DIR = ROOT / "downloaded_mp3s"
STEMS_DIR = ROOT / "stems"
OUT_DIR = ROOT / "renders" / "mixes"
SET_NAME = "asot_ibiza_2026"
DEFAULT_PAIR = (31, 32)
SR = 44100
STEMS = ["drums", "bass", "other", "vocals"]
LOW_SPLIT_HZ = 150.0  # drums below this (the kick's body) swap together with the bass
TRANSITION_BARS = 32
BEATS_PER_BAR = 4
PRE_ROLL_S = 30.0  # play this much of A before the transition starts
POST_ROLL_S = 45.0  # and this much of B after it ends
MAX_RESAMPLE_PCT = 2.0
DRUMS_PRESENT = 0.25  # a bar "has drums" above this x the song's median bar level
LIMIT_CEILING = 0.95  # peak ceiling of the output (just under full scale)

# Fade plan: stem -> (start bar, end bar, fading in?) within the transition.
FADES = {
    ("B", "drums"): (0, 8, True),  # the drums above LOW_SPLIT_HZ
    ("B", "drums_low"): (15.75, 16, True),
    ("A", "drums_low"): (15.75, 16, False),
    ("B", "other"): (8, 16, True),
    ("B", "bass"): (15.75, 16, True),  # in over the last beat before bar 16
    ("A", "bass"): (15.75, 16, False),
    ("B", "vocals"): (16, 24, True),
    ("A", "other"): (16, 28, False),
    ("A", "vocals"): (16, 28, False),
    ("A", "drums"): (24, 32, False),
}


def load_stems(song) -> dict[str, np.ndarray]:
    """The 4 stems at their original level, with the separation leftover
    added to "other" so they sum exactly to the original song."""
    folder = STEMS_DIR / Path(song["file"]).stem
    gain = json.loads((folder / "stems.json").read_text())["gain"]
    stems = {s: sf.read(folder / f"{s}.flac", dtype="float32")[0].T / gain for s in STEMS}
    original, _ = librosa.load(AUDIO_DIR / song["file"], sr=SR, mono=False)
    n = min(original.shape[1], *(x.shape[1] for x in stems.values()))
    stems = {s: x[:, :n] for s, x in stems.items()}
    stems["other"] = stems["other"] + (original[:, :n] - sum(stems.values()))
    # split the drums: zero-phase low-pass, and the rest, so the two still sum exactly
    sos = ss.butter(4, LOW_SPLIT_HZ, "lowpass", fs=SR, output="sos")
    stems["drums_low"] = ss.sosfiltfilt(sos, stems["drums"], axis=1).astype(np.float32)
    stems["drums"] = stems["drums"] - stems["drums_low"]
    return stems


def last_drum_bar(song, drums: np.ndarray) -> int:
    """Index of the last downbeat whose bar still has drums."""
    downbeats = db.from_blob(song["downbeats"]).astype(float)
    level = []
    for a, b in zip(downbeats, np.append(downbeats[1:], downbeats[-1] + 60 / song["bpm"] * BEATS_PER_BAR)):
        seg = drums[:, int(a * SR) : int(b * SR)]
        level.append(float(np.sqrt(np.mean(seg**2))) if seg.size else 0.0)
    level = np.array(level)
    with_drums = np.nonzero(level > DRUMS_PRESENT * np.median(level))[0]
    return int(with_drums[-1])


def kick_gaps(A, B, beats_a, beats_b, b_offset, ratio, t_start, t_end) -> np.ndarray:
    """B's kick minus A's kick (ms), for each overlap beat where both have a clear kick.

    The grid match only shows the two grids agree; this shows whether the
    actual kicks do, which catches a grid that is off or a tempo that drifts.
    """
    period = 60 / A["bpm"]
    on_a = beats_a[(beats_a >= t_start) & (beats_a < t_end)]
    off_a = check_grid.kick_offsets(on_a, check_grid.drum_envelope(A), period)
    # B's beats in its own (unresampled) time, so the stem envelope can be used as is
    on_b = (on_a - b_offset) / ratio
    src_b = beats_b / ratio
    on_b = np.array([src_b[np.argmin(np.abs(src_b - t))] for t in on_b])
    off_b = check_grid.kick_offsets(on_b, check_grid.drum_envelope(B), period / ratio) * ratio
    gap = off_b - off_a
    return gap[~np.isnan(gap)]


def fade_curve(n_samples: int, t0: int, t1: int, fade_in: bool) -> np.ndarray:
    """Gain 0..1 over the output, equal-power shaped between samples t0 and t1."""
    x = np.clip((np.arange(n_samples) - t0) / max(1, t1 - t0), 0, 1)
    g = np.sin(x * np.pi / 2)
    return g if fade_in else np.cos(x * np.pi / 2)


def limit(x: np.ndarray) -> np.ndarray:
    """Simple look-ahead peak limiter: turn down only where peaks pass the ceiling."""
    block = 256
    n = x.shape[1]
    peaks = np.abs(x[:, : n // block * block]).max(0).reshape(-1, block).max(1)
    gain = np.minimum(1.0, LIMIT_CEILING / np.maximum(peaks, 1e-9))
    gain = nd.minimum_filter1d(gain, size=9)  # ~25 ms look-ahead/hold
    gain = nd.uniform_filter1d(gain, size=9)  # smooth so it doesn't crackle
    gain = np.minimum(gain, np.minimum(1.0, LIMIT_CEILING / np.maximum(peaks, 1e-9)))
    g = np.interp(np.arange(n), np.arange(len(gain)) * block + block / 2, gain)
    return x * g


def mmss(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:04.1f}"


def main() -> None:
    pa, pb = (int(a) for a in sys.argv[1:3]) if len(sys.argv) >= 3 else DEFAULT_PAIR
    songs = {s["position"]: s for s in db.set_songs(db.connect(), SET_NAME)}
    A, B = songs[pa], songs[pb]
    print(f"A: #{pa} {A['title']} ({A['bpm']} BPM, {A['camelot']})")
    print(f"B: #{pb} {B['title']} ({B['bpm']} BPM, {B['camelot']})")

    ratio = B["bpm"] / A["bpm"]  # B's beat lengths get multiplied by this
    change = abs(ratio - 1) * 100
    if change > MAX_RESAMPLE_PCT:
        sys.exit(f"Tempo change {change:.1f}% is too big for resampling (max {MAX_RESAMPLE_PCT}%).")

    stems_a, stems_b = load_stems(A), load_stems(B)
    # Resample B: playing it at A's tempo stretches it by `ratio`.
    stems_b = {
        s: librosa.resample(x, orig_sr=SR, target_sr=SR * ratio, res_type="soxr_hq") for s, x in stems_b.items()
    }
    downbeats_a = db.from_blob(A["downbeats"]).astype(float)
    downbeats_b = db.from_blob(B["downbeats"]).astype(float) * ratio
    beats_a = db.from_blob(A["beats"]).astype(float)
    beats_b = db.from_blob(B["beats"]).astype(float) * ratio

    end_bar = last_drum_bar(A, stems_a["drums"] + stems_a["drums_low"])
    start_bar = end_bar + 1 - TRANSITION_BARS
    if start_bar < 0 or end_bar + 1 >= len(downbeats_a):
        sys.exit("A is too short for the transition.")
    t_start = downbeats_a[start_bar]  # seconds in A
    t_end = downbeats_a[end_bar + 1]
    b_offset = t_start - downbeats_b[0]  # B's time 0, in A's time

    render_start = max(0.0, t_start - PRE_ROLL_S)
    render_end = t_end + POST_ROLL_S
    n = int((render_end - render_start) * SR)
    out = np.zeros((2, n), dtype=np.float32)
    bar_len = (t_end - t_start) / TRANSITION_BARS  # A's bar length in seconds

    def to_out(t: float) -> int:  # time in A -> output sample
        return int(round((t - render_start) * SR))

    gain_b = 10 ** ((A["loudness_db"] - B["loudness_db"]) / 20)  # match loudness
    for who, stems, start_t, gain in (("A", stems_a, 0.0, 1.0), ("B", stems_b, b_offset, gain_b)):
        for s, x in stems.items():
            o = to_out(start_t)  # where this song's sample 0 lands in the output
            src0, dst0 = max(0, -o), max(0, o)
            m = min(x.shape[1] - src0, n - dst0)
            if m <= 0:
                continue
            seg = np.zeros((2, n), dtype=np.float32)
            seg[:, dst0 : dst0 + m] = x[:, src0 : src0 + m] * gain
            b0, b1, fade_in = FADES[(who, s)]
            curve = fade_curve(n, to_out(t_start + b0 * bar_len), to_out(t_start + b1 * bar_len), fade_in)
            out += seg * curve

    # check the beat matching on the grids: B's beats vs A's beats in the overlap
    overlap_b = beats_b + b_offset
    overlap_b = overlap_b[(overlap_b > t_start) & (overlap_b < t_end)]
    err_ms = np.array([np.min(np.abs(beats_a - t)) for t in overlap_b]) * 1000
    kick_gap = kick_gaps(A, B, beats_a, beats_b, b_offset, ratio, t_start, t_end)

    # Loud masters decode with peaks above full scale (2 The Beat: 1.42), so
    # turn the whole mix down until each song alone fits under the ceiling;
    # the limiter then only catches peaks where the two songs overlap.
    song_peak = max(
        float(np.abs(sum(stems_a.values())).max()), float(np.abs(sum(stems_b.values())).max()) * gain_b
    )
    master_gain = min(1.0, LIMIT_CEILING / song_peak)
    out *= master_gain
    peak_before = float(np.abs(out).max())
    limited = limit(out)
    reduction_db = 20 * np.log10(np.maximum(np.abs(limited), 1e-9) / np.maximum(np.abs(out), 1e-9))
    loud = np.abs(out) > 0.05
    worst_db = float(reduction_db[loud].min())
    share_limited = float(np.mean(reduction_db[loud] < -0.5))
    out = limited
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    name = re.sub(r'[<>:"/\\|?*]', "", f"{pa:02d} {A['title']} - {pb:02d} {B['title']}")
    path = OUT_DIR / f"{name}.mp3"
    sf.write(path, out.T, SR, format="MP3")

    def at(bar: float) -> str:
        return mmss(t_start + bar * bar_len - render_start)

    print(f"\nB played at {A['bpm']} BPM ({(1 / ratio - 1) * 100:+.2f}% speed, "
          f"{12 * np.log2(1 / ratio) * 100:+.0f} cents), B gain {20 * np.log10(gain_b):+.1f} dB")
    print(f"beat match in the overlap: median {np.median(err_ms):.2f} ms, max {err_ms.max():.2f} ms "
          f"over {len(err_ms)} beats")
    if len(kick_gap):
        print(f"kick match in the overlap (measured on the drum stems, B minus A): median "
              f"{np.median(kick_gap):+.1f} ms, 90% within {np.percentile(np.abs(kick_gap), 90):.1f} ms, "
              f"max {np.abs(kick_gap).max():.1f} ms over {len(kick_gap)} beats with both kicks")
    print(f"master gain {20 * np.log10(master_gain):+.1f} dB (loudest song peak {song_peak:.2f})")
    print(f"peak before limiter {peak_before:.2f}; limiter: max {worst_db:.1f} dB, "
          f"more than 0.5 dB on {share_limited:.1%} of the audio")
    print(f"\nTimeline of {path.relative_to(ROOT)} ({mmss(n / SR)}):")
    print(f"  0:00.0   A playing (from {mmss(render_start)} in A)")
    print(f"  {at(0)}   transition starts: B's drums fade in")
    print(f"  {at(8)}   B's melodies fade in")
    print(f"  {at(16)}   low swap (bass + kick); B's vocals in, A's melodies out")
    print(f"  {at(24)}   A's drums fade out")
    print(f"  {at(32)}   only B")


if __name__ == "__main__":
    main()
