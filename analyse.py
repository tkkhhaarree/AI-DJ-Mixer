"""Analyse every song in the audio folder: tempo, beat grid, key and energy.

Results are cached in cache/analysis.json, keyed by file name. A song is only
re-analysed when its file changes (size or modified time), so re-running is cheap.

Run:  .venv\\Scripts\\python analyse.py
"""

import json
import time
from pathlib import Path

import librosa
import numpy as np

ROOT = Path(__file__).parent
AUDIO_DIR = ROOT / "downloaded_mp3s"
CACHE_FILE = ROOT / "cache" / "analysis.json"
# Bump when the analysis method changes, so cached results get recomputed.
ANALYSIS_VERSION = 3

SAMPLE_RATE = 22050  # plenty for rhythm and key; halves the work vs 44.1 kHz
HOP = 512  # analysis frame step, ~23 ms at 22.05 kHz
# Dance music sits in this range. Beat trackers often lock onto half or double
# the real tempo (an "octave error"), so estimates are folded back into it.
TEMPO_MIN, TEMPO_MAX = 90.0, 180.0

# Krumhansl–Kessler key profiles: how strongly each of the 12 pitch classes
# is felt in a major / minor key, starting from the tonic.
MAJOR_PROFILE = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR_PROFILE = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
PITCH_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def camelot(pitch_class: int, minor: bool) -> str:
    """Camelot wheel code (e.g. 8A = A minor, 8B = C major).

    Neighbours on the wheel (same number, or ±1 with the same letter) mix
    harmonically. Each step clockwise is a fifth up, hence the *7.
    """
    tonic_of_major = (pitch_class + 3) % 12 if minor else pitch_class
    number = (tonic_of_major * 7 % 12 + 7) % 12 + 1
    return f"{number}{'A' if minor else 'B'}"


def fold_tempo(bpm: float) -> float:
    while bpm < TEMPO_MIN:
        bpm *= 2
    while bpm > TEMPO_MAX:
        bpm /= 2
    return bpm


def estimate_tempo(y: np.ndarray, sr: int) -> float:
    """Global tempo from the autocorrelation of the onset strength.

    A beat repeats every beat, bar (4 beats) and phrase, so the onset signal
    lines up with a copy of itself shifted by those lags. Scoring the beat lag
    together with 2x and 4x it favours the real beat over the off-beat or
    triplet patterns that fool the beat tracker on its own (it locked onto
    2/3 of the real tempo on several trance tracks).
    """
    hop = 128  # finer than HOP: 5.8 ms lag resolution
    env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)
    env = env - env.mean()
    ac = np.correlate(env, env, "full")[len(env) - 1 :]
    bpms = np.arange(TEMPO_MIN, TEMPO_MAX + 0.01, 0.05)
    lag = 60 * (sr / hop) / bpms
    x = np.arange(len(ac))
    score = np.interp(lag, x, ac) + 0.5 * np.interp(2 * lag, x, ac) + 0.25 * np.interp(4 * lag, x, ac)
    return float(bpms[np.argmax(score)])


def analyse_tempo(y: np.ndarray, onset_env: np.ndarray, sr: int) -> dict:
    # Seed the beat tracker with the autocorrelation tempo and keep it tight
    # to it, so the beat grid follows the right tempo.
    seed = estimate_tempo(y, sr)
    _, beat_frames = librosa.beat.beat_track(
        onset_envelope=onset_env, sr=sr, hop_length=HOP, start_bpm=seed, tightness=400
    )
    beat_times = librosa.frames_to_time(beat_frames, sr=sr, hop_length=HOP)
    # Electronic tracks hold one tempo, so the beat gaps give the tempo. Beat
    # times snap to ~23 ms frames, so a *median* gap is always a whole number of
    # frames (only 129.2 / 136.0 / 143.6 / 152.0 BPM possible around 140). The
    # *mean* of the consistent gaps averages that rounding away. Gaps more than
    # 10% off the median (skipped or doubled beats) are left out.
    ibi = np.diff(beat_times)
    consistent = ibi[np.abs(ibi - np.median(ibi)) < 0.1 * np.median(ibi)] if len(ibi) else ibi
    bpm = fold_tempo(60.0 / float(consistent.mean())) if len(consistent) else 0.0
    # Beat-to-beat wobble (relative); high values mean an unsteady grid.
    stability = float(np.std(ibi) / np.mean(ibi)) if len(ibi) else 1.0
    return {
        "bpm": round(bpm, 2),
        "tempo_seed": round(seed, 2),  # autocorrelation estimate, kept for debugging
        "beat_times": [round(float(t), 3) for t in beat_times],
        "beat_irregularity": round(stability, 4),
    }


def analyse_key(y_harmonic: np.ndarray, sr: int) -> dict:
    chroma = librosa.feature.chroma_cqt(y=y_harmonic, sr=sr, hop_length=HOP)
    profile = chroma.mean(axis=1)
    scores = []
    for tonic in range(12):
        rotated = np.roll(profile, -tonic)  # put this tonic first
        scores.append((np.corrcoef(rotated, MAJOR_PROFILE)[0, 1], tonic, False))
        scores.append((np.corrcoef(rotated, MINOR_PROFILE)[0, 1], tonic, True))
    scores.sort(reverse=True)
    best, tonic, minor = scores[0]
    return {
        "key": PITCH_NAMES[tonic] + ("m" if minor else ""),
        "camelot": camelot(tonic, minor),
        # Gap to the runner-up: small means the key guess is shaky.
        "key_confidence": round(float(best - scores[1][0]), 4),
    }


def analyse_energy(y: np.ndarray, sr: int, onset_env: np.ndarray) -> dict:
    rms = librosa.feature.rms(y=y, hop_length=HOP)[0]
    rms_db = librosa.amplitude_to_db(rms, ref=1.0)
    centroid = librosa.feature.spectral_centroid(y=y, sr=sr, hop_length=HOP)[0]
    onsets = librosa.onset.onset_detect(onset_envelope=onset_env, sr=sr, hop_length=HOP)
    duration = len(y) / sr
    # Loudness of the busiest part (90th percentile) ignores quiet intros/breakdowns.
    return {
        "loudness_db": round(float(np.percentile(rms_db, 90)), 2),
        "loudness_mean_db": round(float(np.mean(rms_db)), 2),
        "brightness_hz": round(float(np.median(centroid)), 1),
        "onset_rate": round(len(onsets) / duration, 3),
        # Coarse energy curve, one value per ~10 s, for spotting intros/drops later.
        "energy_curve_db": [
            round(float(np.mean(chunk)), 1)
            for chunk in np.array_split(rms_db, max(1, int(duration // 10)))
        ],
    }


def analyse_file(path: Path) -> dict:
    y, sr = librosa.load(path, sr=SAMPLE_RATE, mono=True)
    onset_env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=HOP)
    y_harmonic = librosa.effects.harmonic(y)  # drums smear the key estimate
    return {
        "duration_s": round(len(y) / sr, 2),
        **analyse_tempo(y, onset_env, sr),
        **analyse_key(y_harmonic, sr),
        **analyse_energy(y, sr, onset_env),
    }


def add_energy_scores(results: dict) -> None:
    """0–1 energy score per song, relative to this library.

    Average of the song's rank on loudness, brightness and onset rate. Ranks
    rather than raw values so no one feature dominates by its units.
    """
    names = list(results)
    features = ["loudness_db", "brightness_hz", "onset_rate"]
    ranks = np.zeros(len(names))
    for f in features:
        values = np.array([results[n][f] for n in names])
        ranks += values.argsort().argsort() / max(1, len(names) - 1)
    for name, r in zip(names, ranks / len(features)):
        results[name]["energy"] = round(float(r), 3)


def main() -> None:
    cache = json.loads(CACHE_FILE.read_text(encoding="utf-8")) if CACHE_FILE.exists() else {}
    files = sorted(AUDIO_DIR.glob("*.mp3"))
    results = {}
    started = time.time()
    for i, path in enumerate(files, 1):
        stat = path.stat()
        stamp = {"size": stat.st_size, "mtime": int(stat.st_mtime), "version": ANALYSIS_VERSION}
        cached = cache.get(path.name)
        if cached and cached.get("file_stamp") == stamp:
            results[path.name] = cached
            continue
        t = time.time()
        info = analyse_file(path)
        info["file_stamp"] = stamp
        results[path.name] = info
        print(
            f"[{i}/{len(files)}] {path.name}: {info['bpm']} BPM, {info['key']} ({info['camelot']}) "
            f"in {time.time() - t:.1f}s"
        )
    add_energy_scores(results)
    CACHE_FILE.parent.mkdir(exist_ok=True)
    CACHE_FILE.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Analysed {len(files)} songs in {time.time() - started:.0f}s -> {CACHE_FILE}")


if __name__ == "__main__":
    main()
