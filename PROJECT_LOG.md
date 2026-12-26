# AI DJ Mixer — Project Log

Decisions (with reasons), experiments, measurements and learning notes, newest first.

## 2026-12-26 — Rule-based ordering v1

**What:** `order.py` gives every possible transition A → B a cost and then searches for the order with the lowest total. It runs in about 3 s for 40 songs. The cost has three parts:
- **Tempo:** (|BPM change| / 6%)², capped at 4, plus an extra cost for slowing down by more than 1%.
- **Key:** distance on the Camelot wheel. Same key, ±1 step or the relative major/minor cost 0; ±2 or a diagonal move costs 0.5; anything else costs 1.
- **Energy:** the size of the jump in energy score.

**Search:** a greedy start (always take the cheapest next song), then 20,000 random moves (move one song, or reverse a stretch), keeping any move that isn't worse. 20 restarts, fixed seed.

**How it's judged against Armin's real order (40 songs, 39 transitions)**
- **Does the cost agree with Armin?** His order costs less than 100% of 2,000 random shuffles. The rules recognise a real DJ order as far better than chance.
- **Similarity of our order to his:** Spearman ρ (whole-order rank correlation) and the number of neighbour pairs that are shared (either direction).

**Ablation** (one search run each, 10 restarts; ρ and shared pairs vary a little from run to run with search randomness)

| Rules used | Armin beats random | ρ | Shared pairs |
|---|---|---|---|
| Tempo + key + energy (W_ENERGY 2, drop 0.5) | 100% | +0.75 | 10/39 |
| Tempo only | 100% | +0.90 | 3/39 |
| Key only | 98% | +0.10 | 5/39 |
| Energy only | 89% | +0.31 | 3/39 |
| No energy | 100% | +0.87 | 13/39 |
| Drop penalty ×8 (4.0) | 100% | +0.89 | 12/39 |

**Chosen:** drop penalty 4.0 and W_ENERGY 1.0. Result: ρ +0.89, 9/39 shared pairs, and total cost 22.6 against Armin's 61.1 (random median 177). The order climbs steadily from 128 to 155 BPM. With a weak drop penalty, the first version finished by falling from 150 back to 138, which is not how sets end.

**Learning notes**
- **Tempo sets the big shape of a set.** Tempo alone gets the overall order right (ρ 0.90), but almost none of the exact neighbours (3/39).
- **Key decides the neighbours, when it's included.** But only 12 of Armin's 39 transitions are "compatible" by our detected keys, and 6 are near misses. Either he doesn't mix strictly by Camelot, or our key detection is often wrong. We can't tell yet; checking keys by ear or against Beatport would settle it.
- **Energy as "smallest jump" doesn't match Armin.** He alternates harder and softer tracks within the same tempo band, so "no energy" matched best. An energy *arc* (planned peaks and dips) is probably the right rule, not smoothness.
- **Our cost rates our order better than Armin's (22.6 vs 61.1),** so the rules capture only part of what he does. This is the gap a trained transition model would fill.
- **One set is too small to tune on,** so the weights were only changed where the reason is general (sets build up, not down), not to chase this one set's numbers.
- **#12 opens our order** only because our file is the wrong version (119 BPM instead of 131).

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
