"""Analyse every song in the audio folder: beats, downbeats, tempo, key, energy.

Results go into the SQLite library (db.py, data/library.db). A song is only
re-analysed when its file changes (size or modified time) or the analysis
method changes (ANALYSIS_VERSION), so re-running is cheap. Tracklists in
data/tracklists/ are (re)imported on every run.

Beats and downbeats come from Beat This! (Foscarin et al., ISMIR 2024), a
neural beat tracker. Its model file (~81 MB) downloads on first use.

Run:  .venv\\Scripts\\python analyse.py
"""

import time
from datetime import datetime
from pathlib import Path

import librosa
import numpy as np

import db

ROOT = Path(__file__).parent
AUDIO_DIR = ROOT / "downloaded_mp3s"
# Bump when the analysis method changes, so stored results get recomputed.
ANALYSIS_VERSION = 5
BEAT_MODEL = "final0"  # Beat This! checkpoint: trained on all its datasets, seed 0

SAMPLE_RATE = 22050  # plenty for rhythm and key; halves the work vs 44.1 kHz
HOP = 512  # analysis frame step, ~23 ms at 22.05 kHz
# Dance music sits in this range. Beat trackers often lock onto half or double
# the real tempo (an "octave error"), so estimates are folded back into it.
TEMPO_MIN, TEMPO_MAX = 90.0, 180.0
BEATS_PER_BAR = 4  # dance music is in 4/4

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


_beat_model = None


def beat_model():
    """Load Beat This! once (slow: model weights, torch start-up)."""
    global _beat_model
    if _beat_model is None:
        from beat_this.inference import Audio2Beats

        _beat_model = Audio2Beats(checkpoint_path=BEAT_MODEL, device="cpu", dbn=False)
    return _beat_model


def fit_grid(beats: np.ndarray, downbeats: np.ndarray, duration: float) -> dict:
    """Fit one constant-tempo beat grid to the model's beats, like DJ software.

    Electronic tracks hold one tempo, but the model's raw beats are messy in
    places: extra hits in some sections (up to 30% more beats than the tempo
    allows), and its bar starts often disagree with each other. A single grid
    t = offset + n * period fixes both:
      1. rough period from the mean of the consistent beat gaps;
      2. scan tempos within +-3% of it; pick the one where the most beats line
         up (phase coherence R = |mean(exp(2*pi*i*t/period))|, 1 = perfect).
         A global scan, because a period only 0.2% off drifts by a whole beat
         over a 5-minute track;
      3. least-squares refine on the beats within 10% of a period of the grid;
      4. bar start ("the 1"): majority vote of the model's downbeats.
    """
    ibi = np.diff(beats)
    med = np.median(ibi)
    rough = 60 / ibi[np.abs(ibi - med) < 0.1 * med].mean()
    periods = 60 / np.arange(rough * 0.97, rough * 1.03, 0.005)
    phases = np.exp(2j * np.pi * beats[None, :] / periods[:, None])
    coherence = np.abs(phases.mean(axis=1))
    best = coherence.argmax()
    period = periods[best]
    offset = np.angle(phases[best].mean()) / (2 * np.pi) * period
    for _ in range(2):
        n = np.round((beats - offset) / period)
        near = np.abs(beats - (offset + n * period)) < 0.1 * period
        A = np.vstack([np.ones(near.sum()), n[near]]).T
        (offset, period), *_ = np.linalg.lstsq(A, beats[near], rcond=None)
    n = np.round((beats - offset) / period)
    near = np.abs(beats - (offset + n * period)) < 0.1 * period

    first = offset - np.floor(offset / period) * period  # earliest grid beat >= 0
    grid = np.arange(first, duration, period)
    first_n = np.round((first - offset) / period)
    votes = np.bincount(
        (np.round((downbeats - offset) / period) - first_n).astype(int) % BEATS_PER_BAR,
        minlength=BEATS_PER_BAR,
    )
    return {
        "bpm": round(fold_tempo(60 / period), 2),
        "beats": grid,
        "downbeats": grid[int(votes.argmax()) :: BEATS_PER_BAR],
        # share of the model's beats that sit on the grid (low = messy track)
        "grid_fit": round(float(near.mean()), 3),
        # share of the model's downbeats that agree with the chosen bar start
        "downbeat_confidence": round(float(votes.max() / votes.sum()), 3),
    }


def analyse_beats(y: np.ndarray, sr: int) -> dict:
    beats, downbeats = beat_model()(y, sr)
    beats, downbeats = np.asarray(beats, float), np.asarray(downbeats, float)
    return {
        # the model's raw output, kept so the grid can be refitted without it
        "beats_raw": beats,
        "downbeats_raw": downbeats,
        **fit_grid(beats, downbeats, len(y) / sr),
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
            float(np.mean(chunk)) for chunk in np.array_split(rms_db, max(1, int(duration // 10)))
        ],
    }


def analyse_file(path: Path) -> dict:
    y, sr = librosa.load(path, sr=SAMPLE_RATE, mono=True)
    onset_env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=HOP)
    y_harmonic = librosa.effects.harmonic(y)  # drums smear the key estimate
    return {
        "duration_s": round(len(y) / sr, 2),
        **analyse_beats(y, sr),
        **analyse_key(y_harmonic, sr),
        **analyse_energy(y, sr, onset_env),
    }


def save(con, sid: int, path: Path, info: dict) -> None:
    stat = path.stat()
    row = {
        **info,
        "beats": db.to_blob(info["beats"]),
        "downbeats": db.to_blob(info["downbeats"]),
        "beats_raw": db.to_blob(info["beats_raw"]),
        "downbeats_raw": db.to_blob(info["downbeats_raw"]),
        "energy_curve_db": db.to_blob(info["energy_curve_db"]),
        "file_size": stat.st_size,
        "file_mtime": int(stat.st_mtime),
        "analysis_version": ANALYSIS_VERSION,
        "analysed_at": datetime.now().isoformat(timespec="seconds"),
        # a fresh grid: check_grid.py has to measure and align it again
        "grid_shift_ms": 0.0,
        "grid_kick_offset_ms": None,
        "grid_kick_spread_ms": None,
        "grid_kick_drift_ms": None,
        "grid_kick_hits": None,
        "grid_kick_self_test": None,
        # bar levels and sections hang on the old downbeats: sections.py redoes them
        "stem_bar_db": None,
        "phrase_offset": None,
    }
    sets = ", ".join(f"{k} = :{k}" for k in row)
    con.execute(f"UPDATE songs SET {sets} WHERE id = :id", {**row, "id": sid})
    con.execute("DELETE FROM sections WHERE song_id = ?", (sid,))
    con.commit()


def update_energy_scores(con) -> None:
    """0–1 energy score per song, relative to this library.

    Average of the song's rank on loudness, brightness and onset rate. Ranks
    rather than raw values so no one feature dominates by its units.
    """
    rows = con.execute(
        "SELECT id, loudness_db, brightness_hz, onset_rate FROM songs WHERE analysis_version IS NOT NULL"
    ).fetchall()
    features = ["loudness_db", "brightness_hz", "onset_rate"]
    ranks = np.zeros(len(rows))
    for f in features:
        values = np.array([r[f] for r in rows])
        ranks += values.argsort().argsort() / max(1, len(rows) - 1)
    con.executemany(
        "UPDATE songs SET energy = ? WHERE id = ?",
        [(round(float(score), 3), r["id"]) for r, score in zip(rows, ranks / len(features))],
    )
    con.commit()


def main() -> None:
    con = db.connect()
    db.import_tracklists(con)
    files = sorted(AUDIO_DIR.glob("*.mp3"))
    started = time.time()
    for i, path in enumerate(files, 1):
        sid = db.song_id(con, path.name)
        stat = path.stat()
        old = con.execute(
            "SELECT file_size, file_mtime, analysis_version FROM songs WHERE id = ?", (sid,)
        ).fetchone()
        if tuple(old) == (stat.st_size, int(stat.st_mtime), ANALYSIS_VERSION):
            continue
        t = time.time()
        info = analyse_file(path)
        save(con, sid, path, info)
        print(
            f"[{i}/{len(files)}] {path.name}: {info['bpm']} BPM, {info['key']} ({info['camelot']}) "
            f"in {time.time() - t:.1f}s",
            flush=True,
        )
    update_energy_scores(con)
    print(f"{len(files)} songs up to date in {time.time() - started:.0f}s -> {db.DB_FILE}")


if __name__ == "__main__":
    main()
