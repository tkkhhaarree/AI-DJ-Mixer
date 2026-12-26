# AI DJ Mixer — Project Log

Decisions (with reasons), experiments, measurements and learning notes, newest first.

## 2026-12-26 — Analysis script v1: tempo, beats, key, energy

**What:** `analyse.py` analyses every MP3 in `downloaded_mp3s/` and caches results in `cache/analysis.json` (git-ignored). The cache is keyed by file name plus size, modified time and an `ANALYSIS_VERSION`, so only new or changed songs get re-analysed. `check_tempo.py` scores our BPM against Spotify's. Tracklist saved as `data/tracklists/asot_ibiza_2026.csv`: set position, file name, YouTube id, Spotify BPM, and notes on version mismatches and gaps (positions 8, 14 and 40 have no file).

**Library: librosa 1.0.1.** It pip-installs on Windows with Python 3.12 and reads MP3 directly (libsndfile 1.2.2), with no ffmpeg needed for loading. Essentia (better key detection) has no Windows wheels, and madmom isn't maintained, so neither was used.

**Features per song**
- **Tempo and beats:** beat grid (beat times), BPM, and a beat-irregularity score (how much the gaps between beats wobble).
- **Key:** found by correlating the averaged chroma against the Krumhansl–Kessler profiles, using the harmonic part only (HPSS removes the drums, which smear the pitch picture). Saved as the key name plus its Camelot code, with a confidence (the gap to the runner-up key).
- **Energy features:** loudness (90th-percentile RMS dB, so quiet intros don't drag it down), brightness (spectral centroid), onset rate, and a coarse energy curve with one value per 10 s.
- **Energy score:** a 0–1 rank within this library, averaged over loudness, brightness and onset rate. It's relative to this collection, not absolute.

**Tempo experiments** (40 songs, against Spotify's per-track BPM from the mix album)

| Method | Median error | Within 1 BPM | Within 3% | More than 6% off |
|---|---|---|---|---|
| Beat tracker, median beat gap | 1.90 | 10% | 65% | 12% |
| Beat tracker, mean of consistent gaps | 0.51 | 62% | 88% | 12% |
| Onset autocorrelation (beat + 2× + 4× lag), hop 128 | 0.38 | 62% | 92% | 5% |
| **Beat tracker seeded with autocorrelation, tightness 400 (chosen)** | **0.57** | **62%** | **90%** | **5%** |

**Learning notes**
- **Frame rounding (first bug):** detected tempos came out as only 129.20, 136.00, 143.55 or 152.00 BPM. Beat times snap to 512-sample frames (23.2 ms), so a *median* gap is a whole number of frames: 17, 18, 19 or 20 frames gives 152.0, 143.6, 136.0 or 129.2 BPM. The *mean* of the consistent gaps averages that rounding away.
- **Triplet lock (second failure):** the unseeded tracker locked onto 2/3 of the real tempo on 3 trance tracks (about 99–112 instead of about 142–150 BPM), probably on triplet or off-beat patterns. Halving/doubling can't fix a 2/3 error. Autocorrelation that also scores the bar lag (2× and 4× the beat) finds the real beat. Seeding the tracker with that tempo keeps a usable beat grid, which pure autocorrelation doesn't give.
- **Spotify's BPM isn't perfect ground truth.** It's measured on the "(Mixed)" versions, where Armin may have changed the speed. Positions 22 and 27 measure about 137.7 with both methods, against Spotify's 140/142. These are probably 138 BPM originals that he sped up.

**Remaining big misses**
- **#12 (119 vs 131):** our file is a different version (Extended Mix instead of the Melodic Mix he played).
- **#28 (144.6 vs 130.1):** both methods agree on about 145, so Spotify's figure is probably wrong.
- **#41 (155.4 vs 150):** unresolved.

**Speed:** about 20–30 s per song on CPU, 1314 s (about 22 min) for all 40. HPSS and the CQT chroma are the slow parts.

**Not checked yet:** key and energy. There's no ground truth for key in this dataset.

## 2026-12-25 — First dataset: ASOT Ibiza 2026 (mixed by Armin van Buuren)

- **What:** the 43-track official mix album; track order and per-track BPM taken from Spotify (album `6XA9bEdVLG0i4pZyetQz7M`). Three parts building ~128 → 150 BPM, a textbook energy arc.
- **Why this one:** a famous DJ, a real DJ ordering, and every track is on YouTube via label/artist channels (Armada etc.), so the audio is obtainable. Earlier candidates (Charlotte de Witte Mixmag Cover Mix, LSDXOXO RA.1012) had too many tracks missing from YouTube or unreleased.
- **How the links were found:** `yt-dlp` search (`ytsearch5:`) per track, then picked by hand: prefer the artist/label/Topic channel's **Extended Mix** (long DJ intros/outros for beat-matching), never the `(Mixed)` cuts from the album itself (shortened and blended into neighbours). 40/43 resolved; 3 had no unmixed upload (Heaven, Everlasting Rising Star Remix, Rock That Body).
- **Measurement opportunity:** Spotify's BPM per track is a ready ground truth to score our own tempo detector against.
- Installed `yt-dlp` 2026.12.12 in the venv. ffmpeg is not installed, which the MP3 conversion step needs.

## 2026-12-25 — Python virtual environment

- Created `.venv` with **Python 3.12.0** (git-ignored). Activate: `.venv\Scripts\activate`.
- Why 3.12 rather than the also-installed 3.14: audio/ML libraries we'll likely use (Essentia, madmom, PyTorch, numba via librosa) reliably publish wheels for 3.12; 3.14 support lags and can mean source builds on Windows.
- No packages installed yet beyond an upgraded pip (26.3.1); dependencies get added with the code that needs them.

## 2026-12-25 — Project start

**Goal:** an AI DJ app that
- analyses songs (tempo, key, energy, overall vibe),
- orders a playlist the way a real DJ would,
- suggests songs to add,
- renders beat-matched mixes,
- has an AI radio host talking over the mix.

**Decisions**
- New repo, separate from the earlier "Spotify AI RJ" project (D:\Spotify AI RJ). Reason: a clean start; code gets borrowed from there later, when it's needed.
- Secrets go only in `.env`, which is git-ignored. Reason: keeps API keys out of history.
- Audio files and render output are git-ignored. Reason: they're large and can be regenerated.
- Tweaks are constants in code with sensible defaults, not user-facing settings.
