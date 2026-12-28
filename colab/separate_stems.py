"""Split every MP3 into 4 stems (drums, bass, vocals, other) with Demucs.

This is the code inside colab/stems_demucs.ipynb, kept as a file so it can be
read and tested outside Colab. In Colab it reads/writes Google Drive; run
locally it uses the project folders (very slow on CPU: ~7x the song length).
"""

import json
import sys
import time
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf
import torch
from demucs.apply import apply_model
from demucs.pretrained import get_model

IN_COLAB = "google.colab" in sys.modules
BASE = Path("/content/drive/MyDrive/AI DJ Mixer") if IN_COLAB else Path(__file__).resolve().parent.parent
AUDIO_DIR = BASE / "downloaded_mp3s"
STEMS_DIR = BASE / "stems"
MODEL = "htdemucs"  # Demucs v4 hybrid transformer, the standard 4-stem model
SAMPLE_RATE = 44100  # what the model was trained on
FLAC_SUBTYPE = "PCM_16"  # the source is MP3, so 24-bit would add size but no quality
LIMIT_SECONDS = None  # set e.g. 10 to test quickly on the first seconds of each song


def separate(model, path: Path, device: str) -> dict[str, np.ndarray]:
    wav, _ = librosa.load(path, sr=SAMPLE_RATE, mono=False, duration=LIMIT_SECONDS)
    wav = torch.tensor(np.atleast_2d(wav))
    if wav.shape[0] == 1:
        wav = wav.repeat(2, 1)  # model expects stereo
    # same normalisation as the demucs command-line tool
    ref = wav.mean(0)
    wav = (wav - ref.mean()) / ref.std()
    with torch.inference_mode():
        out = apply_model(model, wav[None], device=device, split=True, overlap=0.25, progress=False)[0]
    out = out * ref.std() + ref.mean()
    return {name: out[i].cpu().numpy().T for i, name in enumerate(model.sources)}


def main() -> None:
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = get_model(MODEL)
    model.eval()
    files = sorted(AUDIO_DIR.glob("*.mp3"))
    print(f"{len(files)} songs in {AUDIO_DIR}, device {device}")
    started = time.time()
    for i, path in enumerate(files, 1):
        out_dir = STEMS_DIR / path.stem
        if all((out_dir / f"{s}.flac").exists() for s in model.sources) and (out_dir / "stems.json").exists():
            continue
        t = time.time()
        stems = separate(model, path, device)
        out_dir.mkdir(parents=True, exist_ok=True)
        # A stem can peak above 1.0 (full scale), which FLAC would clip. Instead
        # turn all 4 down by the same amount and record it in stems.json, so
        # the mixer can restore the level: original = stem / gain.
        peak = max(float(np.abs(s).max()) for s in stems.values())
        gain = min(1.0, 0.99 / peak)
        (out_dir / "stems.json").write_text(json.dumps({"model": MODEL, "gain": round(gain, 6)}))
        for name, audio in stems.items():
            tmp = out_dir / f"{name}.tmp.flac"  # write then rename: no half-written stems
            sf.write(tmp, audio * gain, SAMPLE_RATE, subtype=FLAC_SUBTYPE, format="FLAC")
            tmp.replace(out_dir / f"{name}.flac")
        note = f", turned down x{gain:.2f} to avoid clipping" if gain < 1 else ""
        print(f"[{i}/{len(files)}] {path.stem}: {time.time() - t:.0f}s{note}", flush=True)
    print(f"done in {time.time() - started:.0f}s -> {STEMS_DIR}")


main()
