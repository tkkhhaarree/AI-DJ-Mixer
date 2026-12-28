"""Find each song's sections (intro, main, breakdown, buildup, drop, outro).

Works on the Demucs stems: the level of the drums, bass, "other" (melodies,
pads) and vocals in every bar. Each stem is measured relative to its own
loud parts (90th percentile of its bars), so a stem counts as "on" when it is
within ON_DB of its usual full level, whatever the mastering.

How a song is cut up:
  1. Phrase grid. Trance changes things every 8 bars (often 16/32), but not
     always from the first downbeat: some songs open with a lead-in bar. The
     8-bar offset with the most change in stem levels is taken as the phrase
     start, and the song is split into 4-bar blocks on that grid. So every
     section boundary sits on a phrase boundary, where a DJ would cut.
  2. Each block has drums or not (most of its bars). Drum gaps shorter than
     MIN_BREAK_BARS are fills or short drum cuts before a drop, not sections:
     they join the drums around them.
  3. A block is "full" when drums and melodies ("other") both play.
     intro = from the start until the first full block, or until the drums
             stop after having played (a drum intro that runs straight into
             a breakdown), whichever comes first.
     outro = the same, from the end backwards.
  4. In between: stretches with drums are "main" before the first breakdown
     and "drop" after one; stretches without drums are "breakdown". When the
     drums come back early in a breakdown (snare rolls, risers on the drum
     stem) and keep going into the next drop, that tail is the "buildup".
     The drop starts where the bass comes in: drums that are back while the
     bass is still out (the classic bass cut before a drop) are buildup too.

Results go into the sections table (bars and seconds) and songs.phrase_offset.
The stem bar levels are kept in songs.stem_bar_db, so relabelling after a
rule change takes a second; measuring them takes about 15 s per song.

Run:  .venv\\Scripts\\python sections.py          (all songs with stems)
      .venv\\Scripts\\python sections.py 31 24    (also print these in detail)
"""

import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

import db

ROOT = Path(__file__).parent
STEMS_DIR = ROOT / "stems"
SET_NAME = "asot_ibiza_2026"
STEMS = ["drums", "bass", "other", "vocals"]
BEATS_PER_BAR = 4
ON_DB = -8.0  # a stem is "on" within this of its usual full level
ROLL_DB = -20.0  # drums this loud in a breakdown are a build (snare roll, riser)
PHRASE_BARS = 8
BLOCK_BARS = 4
MIN_BREAK_BARS = 8  # shorter drum gaps are fills, not breakdowns
BUILD_SHARE = 0.75  # share of a buildup's bars that must have that drum level


def stem_bar_levels(song) -> np.ndarray:
    """Level (dB) of each stem in each bar: shape (4 stems, bars)."""
    folder = STEMS_DIR / Path(song["file"]).stem
    downbeats = db.from_blob(song["downbeats"]).astype(float)
    edges = np.append(downbeats, downbeats[-1] + 60 / song["bpm"] * BEATS_PER_BAR)
    levels = []
    for stem in STEMS:
        x, sr = sf.read(folder / f"{stem}.flac", dtype="float32")
        power = (x**2).mean(axis=1)
        csum = np.concatenate([[0.0], np.cumsum(power, dtype=np.float64)])
        i = np.clip((edges * sr).astype(int), 0, len(power))
        mean = (csum[i[1:]] - csum[i[:-1]]) / np.maximum(1, i[1:] - i[:-1])
        levels.append(10 * np.log10(mean + 1e-10))
    return np.array(levels, dtype=np.float32)


def phrase_offset(rel: np.ndarray) -> int:
    """Bar (0-7) where 8-bar phrases start: where stem levels change most."""
    change = np.r_[0.0, np.abs(np.diff(rel, axis=1)).sum(axis=0)]
    return int(np.argmax([change[p::PHRASE_BARS].sum() for p in range(PHRASE_BARS)]))


def find_sections(levels: np.ndarray) -> tuple[int, list[tuple[str, int, int]]]:
    """(phrase offset, [(label, start bar, end bar), ...]) covering the song."""
    rel = np.clip(levels - np.percentile(levels, 90, axis=1, keepdims=True), -40, 0)
    drums, bass, other, _vocals = rel
    n = rel.shape[1]
    offset = phrase_offset(rel)
    edges = sorted({0, n, *range(offset % BLOCK_BARS, n, BLOCK_BARS)})
    blocks = list(zip(edges[:-1], edges[1:]))
    has_drums = [bool((drums[a:b] > ON_DB).mean() >= 0.5) for a, b in blocks]
    has_other = [bool((other[a:b] > ON_DB).mean() >= 0.5) for a, b in blocks]
    has_bass = [bool((bass[a:b] > ON_DB).mean() >= 0.5) for a, b in blocks]

    # short drum gaps inside the song are fills: count them as drums
    k = 0
    while k < len(blocks):
        if not has_drums[k]:
            j = k
            while j < len(blocks) and not has_drums[j]:
                j += 1
            inside = k > 0 and j < len(blocks)
            if inside and blocks[j - 1][1] - blocks[k][0] < MIN_BREAK_BARS:
                has_drums[k:j] = [True] * (j - k)
            k = j
        else:
            k += 1
    full = [d and o for d, o in zip(has_drums, has_other)]

    def edge_end(order: list[int]) -> int:
        """Blocks from one end before the first full block, or before the
        drums stop after having played (a drum intro running into a breakdown)."""
        drums_seen = False
        for count, i in enumerate(order):
            if full[i] or (drums_seen and not has_drums[i]):
                return count
            drums_seen |= has_drums[i]
        return len(order)

    intro = edge_end(list(range(len(blocks))))
    outro = edge_end(list(range(len(blocks) - 1, -1, -1)))
    outro = min(outro, len(blocks) - intro)
    labels = ["intro"] * intro + [None] * (len(blocks) - intro - outro) + ["outro"] * outro

    runs = []  # [label or "drums"/"break", first block, end block]
    for i, lab in enumerate(labels):
        lab = lab or ("drums" if has_drums[i] else "break")
        if runs and runs[-1][0] == lab:
            runs[-1][2] = i + 1
        else:
            runs.append([lab, i, i + 1])

    sections: list[tuple[str, int, int]] = []
    seen_break = False
    for r, (lab, i0, i1) in enumerate(runs):
        a, b = blocks[i0][0], blocks[i1 - 1][1]
        if lab == "drums":
            sections.append(("drop" if seen_break else "main", a, b))
        elif lab == "break":
            seen_break = True
            build = b
            next_has_drums = r + 1 < len(runs) and runs[r + 1][0] == "drums"
            for i in range(i1 - 1, i0 - 1, -1):  # walk back while the drums keep building
                s, e = blocks[i][0], build
                if next_has_drums and (drums[s:e] > ROLL_DB).mean() >= BUILD_SHARE:
                    build = s
                else:
                    break
            if a < build:
                sections.append(("breakdown", a, build))
            if build < b:
                sections.append(("buildup", build, b))
        else:
            sections.append((lab, a, b))
    # the drop starts with the bass: move bassless drum blocks into the buildup
    block_at = {a: i for i, (a, _) in enumerate(blocks)}
    for k in range(1, len(sections)):
        lab, a, b = sections[k]
        prev, pa, _ = sections[k - 1]
        if lab not in ("main", "drop") or prev not in ("breakdown", "buildup"):
            continue
        i = block_at[a]
        while blocks[i][1] < b and not has_bass[i]:
            i += 1
        if blocks[i][0] > a:
            sections[k] = (lab, blocks[i][0], b)
            if prev == "buildup":
                sections[k - 1] = (prev, pa, blocks[i][0])
            else:
                sections.insert(k, ("buildup", a, blocks[i][0]))
    return offset, sections


def mmss(t: float) -> str:
    t = max(0.0, t)  # the bar grid can start a few ms before the file does
    return f"{int(t // 60)}:{t % 60:04.1f}"


def main() -> None:
    con = db.connect()
    detail = {int(a) for a in sys.argv[1:]}
    started = time.time()
    counts: dict[str, list[int]] = {}
    for song in db.set_songs(con, SET_NAME):
        if not (STEMS_DIR / Path(song["file"]).stem / "stems.json").exists():
            print(f"{song['position']:>3} no stems, skipped")
            continue
        downbeats = db.from_blob(song["downbeats"]).astype(float)
        stored = db.from_blob(song["stem_bar_db"])
        if stored.size == len(STEMS) * len(downbeats):
            levels = stored.reshape(len(STEMS), -1)
        else:
            levels = stem_bar_levels(song)
        offset, sections = find_sections(levels)

        bar_end = np.append(downbeats, downbeats[-1] + 60 / song["bpm"] * BEATS_PER_BAR)
        con.execute(
            "UPDATE songs SET stem_bar_db = ?, phrase_offset = ? WHERE id = ?",
            (db.to_blob(levels), offset, song["id"]),
        )
        con.execute("DELETE FROM sections WHERE song_id = ?", (song["id"],))
        con.executemany(
            "INSERT INTO sections (song_id, idx, label, start_bar, end_bar, start_s, end_s) VALUES (?,?,?,?,?,?,?)",
            [
                (song["id"], i, lab, a, b, float(bar_end[a]), float(bar_end[b]))
                for i, (lab, a, b) in enumerate(sections)
            ],
        )
        con.commit()
        for lab, a, b in sections:
            counts.setdefault(lab, []).append(b - a)

        short = " ".join(f"{lab[:5]} {a}" for lab, a, b in sections)
        print(f"{song['position']:>3} phrase +{offset}  {short}  ({song['title']})", flush=True)
        if song["position"] in detail:
            for lab, a, b in sections:
                print(f"      {mmss(bar_end[a])}-{mmss(bar_end[b])}  {lab:<9} bars {a}-{b} ({b - a})")

    print("\nsection lengths in bars (count, median):")
    for lab, lens in counts.items():
        print(f"  {lab:<9} {len(lens):>3} {np.median(lens):>5.0f}")
    print(f"({time.time() - started:.0f}s)")


if __name__ == "__main__":
    main()
