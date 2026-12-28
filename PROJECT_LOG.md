# AI DJ Mixer — Project Log

Decisions (with reasons), experiments, measurements and learning notes, newest first.

## 2026-12-28 — Song sections (sections.py)

**What:** `sections.py` cuts every song into intro, main, breakdown, buildup, drop and outro, and stores them in a new `sections` table (bars and seconds). It is the first step to picking mix points per song instead of always mixing on A's last 32 drum bars. It runs in 2 s once the stem bar levels are stored. Measuring the levels takes about 15 s per song, mostly FLAC decoding; I seeded them from a scratchpad run so it didn't have to be repeated.

**How:** it reads the level of each stem in each bar, relative to that stem's own loud parts (90th percentile), and treats a stem within 8 dB of that as "on". The rules are in the docstring. In short:
- **intro / outro:** from the start (end) up to the first block with drums and melody, or up to where the drums stop after having played;
- **main / drop:** drums on, before / after the first breakdown;
- **breakdown:** no drums for at least 8 bars;
- **buildup:** the tail of a breakdown where the drum stem is back (snare rolls, risers), leading into the next drop.

**Decisions**
- **Boundaries on a phrase grid of 4-bar blocks.** First version: boundaries wherever a level crossed the threshold. They landed on all 8 bar positions almost evenly (count by bar mod 8: 64 38 40 30 32 33 35 53), because fades cross thresholds at random bars. DJs cut on phrases, so boundaries now snap to 4-bar blocks.
- **Phrase offset per song:** the 8-bar offset with the most change in stem levels. 24 of 40 songs give 0, so their phrases start on the first downbeat. The others give 1–7, e.g. #39 Satellite +7 and #33 Free Mind +4. Either those songs open with lead-in bars, or our downbeat grid is shifted by whole bars. `mix.py` currently assumes B's phrases start at its first downbeat, which is wrong for these songs.
- **Drum gaps under 8 bars are fills,** not breakdowns.
- **An intro ends when the drums stop after having played,** e.g. #42 Go All Night: a 35-bar drum intro, then a 52-bar vocal breakdown. My first rule ended the intro at any change in the drums, which cut outros to a median of 4 bars, because the drums fade in the last bar or two. With the fix the median outro is 18 bars.

**Lengths over 40 songs** (count, median bars): intro 37, 24; main 31, 28; breakdown 55, 24; buildup 39, 8; drop 64, 32; outro 40, 18.

**Listening check, #31 2 The Beat (user):** every section right except the drop. A few drums come back at 2:25 (bar 88), but the real drop hits at 2:31 (bar 92). The stem levels show why: bars 88–91 have the drums back but the **bass cut out** (−50 dB; a classic pre-drop bass cut, with a vocal shout in bar 91), and bar 92 is the first with drums and bass both at full level.
- **Fix:** a drop or main section after a breakdown now starts at the first block with the bass in. Bassless drum blocks before it join the buildup. #31's drop is now 2:31.2.
- **Effect on the library:** 20 of the 40 songs got at least one later drop, mostly by 4–8 bars, but by 12 bars in #1, #3 and #20, and by 16 in #7, #17 and #38. These big shifts may be wrong, for example a long kick-only stretch before the bass. Worth a listen.

**Still to check:** #24 Tell Me (its first drop moved to 2:17) and #42 Go All Night (unchanged).

## 2026-12-28 — Harder pairs for the two-song mix

Four of Armin's own transitions, each chosen to stress one weak spot, rendered with `mix.py`. It now also prints a **kick match**: on each beat of the overlap, B's measured kick (drum stem) minus A's. The grid match only says the two grids agree; the kick match says whether the actual kicks do.

| Pair | Hard because | Tempo change | Kick match (median, 90% within, max) |
|---|---|---|---|
| #31 2 The Beat → #32 Bringing It Back (reference, user: "quite good") | — | −0.7% | −0.7, 1.2, 79.6* ms |
| #23 Domino → #24 Tell Me | biggest tempo change allowed (1.4%, +25 cents); Tell Me's bar start is uncertain (downbeat confidence 0.46) | +1.4% | +5.8, 6.2, 6.9 ms |
| #24 Tell Me → #25 ResuRection | ResuRection's beats drift (check_grid: drift 38 ms) | −1.4% | +11.6, 17.1, 26.6 ms |
| #33 Free Mind → #34 Better Commit | key clash (11B → 4B); Free Mind's beats drift (28 ms) | 0.0% | −18.5, 22.1, 31.2 ms |
| #35 Play It Louder → #36 Join Me | Join Me's grid failed its self-test, so was never shifted | 0.0% | −3.2, 11.3, 32.2 ms |

\* one beat, most likely a fill; the rest are within about 1 ms.

**Reading the numbers:** kicks under about 10 ms apart blur into one; 15–30 ms is heard as a flam. So the measurements predict that #24 → #25 and #33 → #34 will flam, #35 → #36 now and then, and #23 → #24 will be tight. The grid match stays under 2.3 ms in all of them, so the flams come from the songs' kicks moving away from their straight-tempo grids, not from the mixing.

**What the numbers can't tell:** whether the bars line up (the "1"). That is the risk in #23 → #24, and only listening shows it. Also the key clash in #33 → #34.

**Listening (user):** #33 → #34 and #23 → #24 both sound like smooth transitions: no audible flam in #33 → #34 despite an 18 ms median kick gap (up to 31 ms), and no complaint about the key clash or the bars in #23 → #24.
- **Likely reason no flam is heard:** the low swap. Only one song's kick body (below 150 Hz) plays at any time, so in the overlap the gap is only between one full kick and the other song's thin kick click. That hides much more than the 10 ms "blurs into one" rule assumes for two full kicks.
- **So:** following each song's real beats is not urgent for this genre with the low swap. Kick gaps up to about 30 ms are acceptable for now; revisit if a mix without the low swap, or a slower genre, sounds off.

## 2026-12-28 — First two-song mix (mix.py)

**What:** `mix.py` renders a 32-bar stem transition between two set positions (default #31 2 The Beat → #32 Bringing It Back: both 7A, 146 → 147 BPM, both grids within 1 ms of their kicks). Output goes to `renders/mixes/` (git-ignored) as 30 s of A, the transition, then 45 s of B, with a printed timeline. Renders in about 19 s.

**Transition plan** (equal-power fades, in bars of the transition):
- bars 0–8: B's drums fade in, *without their lows*;
- bars 8–16: B's "other" (melodies, pads) fades in;
- bar 16: **low swap** of bass and kick lows over the last beat before the downbeat;
- bars 16–24: B's vocals fade in;
- bars 16–28: A's other and vocals fade out;
- bars 24–32: A's remaining drums fade out.

The transition starts 32 bars before A's last bar with drums, because extended mixes end on a phrase. B enters from its first downbeat.

**Decisions**
- **Beat matching by resampling, not time-stretching.** B is resampled by bpm_B / bpm_A (soxr_hq), so its pitch moves with tempo, like a turntable without key lock: −0.68% and −12 cents here, which is inaudible and adds no artifacts. Refused above 2%; bigger changes will need Rubber Band.
- **Stems that sum exactly to the original:** "other" also gets the Demucs leftover (original − sum of stems), so the parts of A and B that play alone are bit-identical to the source.
- **Loudness match:** B gets +0.9 dB, from the difference in `loudness_db`.

**Measurements and fixes**

| Version | Peak before limiter | Limiting |
|---|---|---|
| Stems, plain crossfade plan | 2.10 | — |
| + low swap: drums split at 150 Hz, lows swapped together with the bass at bar 16 | 2.09 | max −6.8 dB, over 0.5 dB on 63% of the audio |
| + master headroom: mix turned down so each song alone fits under 0.95 (−3.9 dB) | 1.34 | max −3.0 dB, over 0.5 dB on 7.5% of the audio, overlap only |

- **Why the low swap alone didn't help:** the source MP3s decode with peaks above full scale (2 The Beat 1.42, Bringing It Back about 1.48 after gain; loud YouTube masters). So the limiter was working even on solo sections. The headroom fixed that.
- **Beat match on the grids during the overlap:** median 0.29 ms, max 0.60 ms over 127 beats.
- **Level every 4 bars through the transition:** −10.4 to −11.7 dB RMS, so no dip or bump. The −18 dB stretch at 1:19–1:45 is Bringing It Back's own first breakdown, which starts exactly at its bar 32, where the transition ends. That also suggests its bar grid is right.
- **Simple limiter:** block peaks, 25 ms hold/look-ahead, smoothed gain.

**Listening (user, first check):** "quite good blend". During 0:30–1:10 both songs are felt together, and the swap at 0:56 sounds clean. No flam or level problem was reported. This is one pair with near-equal tempos and the same key; harder pairs (bigger tempo gap, key clash, a song whose grid failed its check) are still untested.

## 2026-12-28 — Grids aligned to the kick attack

`check_grid.py` now also *fixes* the grid. When its self-test passes, it shifts the song's beats and downbeats by the measured kick offset and re-measures. The running total is stored in `songs.grid_shift_ms`. `analyse.py` resets it to 0, and clears the `grid_kick_*` results, whenever it re-analyses a song, because that makes a fresh grid that must be measured again.
- **Why:** each grid sat at its own constant offset from the kick (−28 to +37 ms). Mixing two songs on their grids would then put their kicks up to about 65 ms apart, a clear flam. With every grid on its kick attack, grid-to-grid alignment equals kick-to-kick alignment.
- **Result:** 37 songs shifted (−28.3 to +36.7 ms); after shifting, every one measures within ±1.1 ms of its kicks. A second run shifts by under 2.1 ms (mostly 0.0), so re-running is safe. A database backup from before the shift was kept in the scratchpad.
- **Not shifted:** the 3 songs where the self-test fails, #16 Remember The Future (−56 ms measured), #29 Special Touch (+12) and #36 Join Me (−11). Their measured offset can't be trusted.
- **Still open:** shifting fixes a constant offset only. #25 ResuRection and #33 Free Mind still show loose and drifting beats (spread about 9–11 ms, drift about 28–38 ms), so their tempo may not be constant.
- Deleted the two Drive download zips (3.5 GB) after confirming all 160 stems were extracted.

## 2026-12-28 — Automatic beat-grid check on the Demucs drum stem

**Stems on disk:** the Drive web download split the 3.3 GB `stems` folder into two zips, each with a random half of the files. Extracting both (after checking for unsafe paths and running `testzip`) gave all 160 FLACs and 40 `stems.json`, every one full length, 44.1 kHz stereo. Stems line up with the locally decoded MP3s at a cross-correlation lag of 0.0 ms, so different MP3 decoders didn't shift anything.

**`check_grid.py`** (39 s for 40 songs):
- **Method:** for every grid beat, find the kick attack on the drum stem: the first point where a ~1 ms drum envelope reaches half of the peak within ±0.2 beat, counting only clear hits (3× louder than just before).
- **Measures:** offset (kick minus beat), spread, drift between eighths of the song, and share of beats with a kick.
- **Self-test:** the grid is re-measured shifted by +20 and −30 ms. The check must follow the shift within 3 ms, or the song is marked "check unreliable".
- **Results** are stored in `songs.grid_kick_*`. `_add_missing_columns()` in `db.py` now adds new SCHEMA columns to an existing database.

**How the detector got there**

| Version | Problem | Result |
|---|---|---|
| Low-pass (< 150 Hz) steepest rise on the drum stem | Hard trance kicks have a sub "boom" that peaks up to 90 ms *after* the attack: Play It Louder's full-band attack sits exactly on the grid, but its sub peaks at +90 ms | Offsets +4…+98 ms, shift test 32/40 |
| Full-band attack (chosen) | | Shift test 35/40, spread mostly under 4 ms |
| + only hits within 25 ms of the main offset count as kicks | Breakdowns and intros have no kick, so the search picked other drum sounds at −50…−80 ms and faked a "drift" of up to 106 ms, even on the reference song | **31 ok, 6 flagged, 3 unreliable** |

**Findings**
- **The grids are very steady.** Within a song's kick sections the offset barely moves (Together Again −12.0 → −12.9 ms over 6.5 min; Let It All Blur −14.9 → −19.3 ms over 5.5 min, a real but tiny tempo error).
- **Each grid sits at a constant song-specific offset from the kick attack,** mostly −18 to +19 ms. Beat This! seems to mark the perceived beat, not the attack start. *This matters for mixing:* two songs on their grids can be out by the difference between their offsets, e.g. Moonfire +18.7 vs Tell Me −26.4 = 45 ms, which is a clear flam.
- **Flagged:**
  - #39 Satellite: grid 37 ms early.
  - #21 Shivers, #24 Tell Me: about 27 ms late.
  - #28 U Got 2 Know: +20 ms, loose.
  - #25 ResuRection, #33 Free Mind: loose and drifting; maybe their tempo isn't constant.
- **Check unreliable:** #16 Remember The Future (offset −56 ms; the self-test fails, probably because the kick sits near the window edge), #29 Special Touch, #36 Join Me.
- **Not covered:** whether the "1" (downbeat) is right. That still relies on the beat model's own agreement score.

## 2026-12-28 — Stems with Demucs on free Colab; automatic grid checks parked

**Stems:** `colab/stems_demucs.ipynb` (its code is also in `colab/separate_stems.py`, so it can be read and tested outside Colab) splits every MP3 in `My Drive/AI DJ Mixer/downloaded_mp3s` into drums, bass, vocals and other, with Demucs v4 `htdemucs` on Colab's free T4 GPU.
- **Format:** FLAC 16-bit, 44.1 kHz stereo, at `stems/<song file name>/<stem>.flac`.
- **Restarts:** songs that already have stems are skipped, so a disconnected session can just be rerun. Each stem is written to a temp file and renamed, so a cut-off run never leaves half-written stems.
- **Clipping:** separated stems can peak above full scale (1.08 on Play It Louder), which FLAC would clip. All 4 stems of a song are turned down by the same gain (0.99 / peak), saved in `stems.json`; the original is stems / gain.
- **Tested locally** on a 3 s clip: 4 stems, the rerun skips, and the stems sum back to the original within 1.8% mean relative error (Demucs isn't exactly additive).
- **Why Colab:** Demucs on this PC's CPU takes 224 s per 30 s of audio (7.5× the song's length), so about 37 min per song and about 25 h for 40 songs. A matmul benchmark shows about 27 GFLOP/s, a slow CPU, which also explains the 74 s/song analysis. Per-song cloud options compared: Replicate (about $0.02–0.04 a song, easiest to automate), rented GPU by the hour (cheapest per song at scale), Colab free ($0, manual). Colab free is enough for 40 songs; FLAC for 40 songs is about 3.5–4 GB.

**First Colab run (T4):**
- **Speed:** 40 songs in 997 s, about 25 s a song (13–47 s; the first song includes warm-up). That's about 90× faster than this PC's CPU.
- **Memory:** about 1 GB of GPU memory and 3.8 GB of RAM.
- **Clipping:** 39 of 40 songs needed turning down to avoid clipping, with gains from 0.61 to 0.98. Separated stems often peak above a loud master's full scale, so the gain step was necessary, not just cautious. At the lowest gain (−4.3 dB), 16-bit still leaves more than 90 dB of range.

**Automatic grid checks: not reliable yet, so not committed.** Tried:
1. **Kick offset from a low-band (< 150 Hz) onset envelope.** Every song "failed", including the reference song, with a +20–80 ms bias. The 93 ms analysis window smears timing.
2. **Low-passed envelope with a steepest-rise attack.** It tracked deliberate ±20/30 ms grid shifts on 3 of 5 songs. On sidechain-pumped tracks it locks onto the bass swelling back after each kick, because kick and bass share the low end.
3. **Bar start from section-change novelty** (beat-synchronous mel + chroma, 4/8/16-beat windows): summing over all beats gave margins of about 1.0. Voting with only the top novelty peaks split between two neighbouring phases on most songs. Trance sections often start with a one-beat pickup or fill, so changes smear by ±1 beat.

**Next:** check kick timing on the Demucs drum stem, with no bass to confuse it. For the bar start, the beat model's own downbeat agreement stays the best signal; low-agreement songs get a 4-choice listening clip.

## 2026-12-26 — Click tracks for checking the beat grid by ear

`click_tracks.py` writes the song (turned down to 60%) plus a short 3 kHz tick on every grid beat and a louder 1 kHz "tock" on every bar start, to `renders/clicks/` (git-ignored). With no arguments it renders the songs whose grid looks shaky (downbeat agreement or grid fit under 70%): #3, #16, #24, #30 and #42. Set positions can be given instead. #10 Breathless (95% on grid, 99% downbeat agreement) was rendered as a "known good" reference. soundfile writes MP3 directly (libsndfile 1.2.2), with no ffmpeg needed. About 1 min per song.

## 2026-12-26 — SQLite library and Beat This! neural beat tracking (analysis v5)

**SQLite instead of the JSON cache.** `db.py` holds the library in one file, `data/library.db` (git-ignored, because it can be rebuilt from the audio and the CSVs). Tables:
- `songs`: one row per file, with every analysis result.
- `sets`: one row per DJ set.
- `set_tracks`: the tracks of each set in order. `song_id` is NULL when we have no audio.

Arrays (beat grid, downbeats, energy curve) are stored as float32 BLOBs. Tracklist CSVs stay as the human-readable source and are re-imported on every `analyse.py` run. `check_tempo.py` and `order.py` now read from the database.
- **Why SQLite:** built into Python, no server, one file, queryable ("all songs 138–142 BPM in 8A"), and enough for hundreds of thousands of rows. Rekordbox uses it too. A vector index (sqlite-vec / FAISS) can come later for similarity search, if brute-force numpy gets too slow.

**Beat This! (CPJKU, ISMIR 2024), `final0` checkpoint, CPU, no DBN.**
- Gives beats *and* downbeats (bar starts), which mixing needs.
- The 81 MB checkpoint downloads from the authors' university server at about 18 KB/s (it took 67 min).
- Its sha256 `8c328b45…8331` matches the value published by an independent ONNX export of the same checkpoint. Unofficial mirrors were not used: a checkpoint is a pickle and could run code (beat_this does load with `weights_only=True`).
- Inference takes about 17 s for a 4.4-min song. Full analysis is now about 74 s per song (49 min for 40), up from about 33 s.

**Experiment: tempo against Spotify's per-track BPM** (`check_tempo.py`, 40 songs)

| Method | Median error | Within 1 BPM | Within 3% | More than 6% off |
|---|---|---|---|---|
| v3: librosa tracker seeded by autocorrelation | 0.57 | 62% | 90% | 5% |
| v4: Beat This! raw beats, mean of consistent gaps | same as v3* | 62% | 92% | 5% |
| **v5: Beat This! + constant-tempo grid fit (chosen)** | **0.40** | **68%** | **92%** | **5%** |

\*The true median (`np.median`) was 0.53 for both v3 and v4, and 0.32 for v5. `check_tempo.py` reports the upper middle value of 40, which is why its numbers are higher.

**The raw Beat This! output was messy on about half the songs.**
- Some sections have extra beats: Lost Vagueness has 877 beats against about 705 expected; Remember The Future has 1351 against about 1121.
- Bar starts disagree with each other: lots of "1-beat" and "3-beat" bars, which can't exist in 4/4 trance.

The fix is what DJ software does, one constant grid per track:
1. Rough period from the beat gaps.
2. Scan ±3% in 0.005 BPM steps for the period where the beats' phases line up best (coherence R).
3. Least-squares refine on the beats within 10% of a period of the grid.
4. Bar start by majority vote of the model's downbeats.

Stored per song:
- the grid (`beats`, `downbeats`);
- the raw model output (`beats_raw`, `downbeats_raw`), so the grid can be refitted without rerunning the model;
- two quality checks: `grid_fit` (share of raw beats on the grid) and `downbeat_confidence` (share of raw downbeats agreeing).

**Learning notes**
- **A local fit isn't enough.** The first grid fit (rough period, then iterative fitting from the middle) left 30–45% of beats on the grid for about 15 songs. A period only 0.2% off drifts by a whole beat over 600 beats, so the fit locks onto the wrong beats far from the middle. The global coherence scan fixed it: most songs now have 80–100% of beats on the grid.
- **Fitted tempos land on whole numbers** (128.00, 138.00, 145.00, 150.00), which is how producers set them. That's a good sign the grid is right.
- **Two independent methods** (librosa v3 and Beat This!) agree within 1 BPM on 36/40 songs. So where both differ from Spotify (#12, #22, #27, #28, #41), Spotify's "mixed version" BPM is the likelier odd one out.
- **Shaky downbeats** (vote under 70%): #3 Lost Vagueness 48%, #24 Tell Me 46%, #30 Vibe Regulator 53%, #16 Remember The Future 66%. Messiest grids (under 70% on grid): #42 Go All Night, #16, #3, #24. These need checking by ear before they're used for mixing.

**Not checked yet:** whether the downbeats are right at all. There's no ground truth; it needs listening, e.g. a click track on the grid.

**Migration note:** v5 was built from the v4 run's stored raw beats (refitted, other features copied), not by rerunning the model for 49 minutes. Same file stamps, same model output.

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
