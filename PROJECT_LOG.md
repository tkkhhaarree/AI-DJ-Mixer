# AI DJ Mixer — Project Log

Decisions (with reasons), experiments, measurements and learning notes, newest first.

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
