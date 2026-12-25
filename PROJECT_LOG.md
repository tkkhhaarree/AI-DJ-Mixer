# AI DJ Mixer — Project Log

Decisions (with reasons), experiments, measurements and learning notes, newest first.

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
