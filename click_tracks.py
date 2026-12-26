"""Render songs with a click on every beat of the fitted grid, to check it by ear.

A short high tick marks each beat; a louder, lower "tock" marks each bar
start (the "1"). If the grid is right, the ticks sit exactly on the kick drum
and the tock falls where new parts come in (the start of a phrase).

With no arguments it renders the songs whose grid looks shaky (see the
thresholds below). Or pass set positions:  python click_tracks.py 3 24

Output: renders/clicks/<position> <title>.mp3 (git-ignored)
Run:  .venv\\Scripts\\python click_tracks.py
"""

import re
import sys
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf

import db

ROOT = Path(__file__).parent
AUDIO_DIR = ROOT / "downloaded_mp3s"
OUT_DIR = ROOT / "renders" / "clicks"
SET_NAME = "asot_ibiza_2026"
SAMPLE_RATE = 44100
SHAKY_DOWNBEATS = 0.7  # downbeat_confidence below this gets a click track
SHAKY_GRID = 0.7  # grid_fit below this gets a click track
SONG_GAIN = 0.6  # turn the song down a little so the clicks stand out


def click(freq: float, length_s: float, gain: float) -> np.ndarray:
    t = np.arange(int(length_s * SAMPLE_RATE)) / SAMPLE_RATE
    return gain * np.sin(2 * np.pi * freq * t) * np.exp(-t * 60)


BEAT_CLICK = click(3000, 0.05, 0.35)
BAR_CLICK = click(1000, 0.08, 0.8)


def render(song) -> Path:
    y, _ = librosa.load(AUDIO_DIR / song["file"], sr=SAMPLE_RATE, mono=False)
    y = np.atleast_2d(y) * SONG_GAIN
    clicks = np.zeros(y.shape[1])
    downbeats = set(np.round(db.from_blob(song["downbeats"]) * SAMPLE_RATE).astype(int))
    for t in db.from_blob(song["beats"]):
        start = int(round(t * SAMPLE_RATE))
        sound = BAR_CLICK if start in downbeats else BEAT_CLICK
        end = min(start + len(sound), len(clicks))
        clicks[start:end] += sound[: end - start]
    out = np.clip(y + clicks, -1, 1).T
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    name = re.sub(r'[<>:"/\\|?*]', "", f"{song['position']:02d} {song['title']}")
    path = OUT_DIR / f"{name}.mp3"
    sf.write(path, out, SAMPLE_RATE, format="MP3")
    return path


def main() -> None:
    songs = db.set_songs(db.connect(), SET_NAME)
    if len(sys.argv) > 1:
        wanted = {int(a) for a in sys.argv[1:]}
        songs = [s for s in songs if s["position"] in wanted]
    else:
        songs = [s for s in songs if s["downbeat_confidence"] < SHAKY_DOWNBEATS or s["grid_fit"] < SHAKY_GRID]
    for s in songs:
        path = render(s)
        print(f"#{s['position']} {s['title']}: grid fit {s['grid_fit']:.0%}, "
              f"downbeat agreement {s['downbeat_confidence']:.0%} -> {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
