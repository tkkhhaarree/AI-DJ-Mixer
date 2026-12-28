"""The song library database (SQLite, one file: data/library.db).

Tables
  songs      one row per audio file, with the analysis results
  sections   each song's intro, breakdowns, drops etc. (sections.py)
  sets       one row per DJ set (imported from data/tracklists/*.csv)
  set_tracks the tracks of each set in order; song_id links to songs when
             we have the audio (NULL for tracks we couldn't get)

Arrays (beat times, downbeats, energy curve) are stored as float32 bytes
(float32 keeps beat times to well under 0.1 ms over a 10-minute track);
use to_blob() / from_blob().

The database can be rebuilt at any time from the audio files and the CSVs,
so it is git-ignored like the cache.
"""

import csv
import sqlite3
from pathlib import Path

import numpy as np

ROOT = Path(__file__).parent
DB_FILE = ROOT / "data" / "library.db"
TRACKLIST_DIR = ROOT / "data" / "tracklists"

SCHEMA = """
CREATE TABLE IF NOT EXISTS songs (
    id                INTEGER PRIMARY KEY,
    file              TEXT NOT NULL UNIQUE,   -- file name inside the audio folder
    artist            TEXT,
    title             TEXT,
    file_size         INTEGER,
    file_mtime        INTEGER,
    analysis_version  INTEGER,                -- NULL = not analysed yet
    analysed_at       TEXT,
    duration_s        REAL,
    bpm               REAL,
    beats             BLOB,                   -- fitted beat grid, s (float32)
    downbeats         BLOB,                   -- bar starts ("the 1") on the grid, s
    beats_raw         BLOB,                   -- beat model's own beats, s
    downbeats_raw     BLOB,                   -- beat model's own downbeats, s
    grid_fit          REAL,                   -- share of raw beats on the grid
    downbeat_confidence REAL,                 -- share of raw downbeats agreeing
    key               TEXT,
    camelot           TEXT,
    key_confidence    REAL,
    loudness_db       REAL,
    loudness_mean_db  REAL,
    brightness_hz     REAL,
    onset_rate        REAL,
    energy            REAL,                   -- 0-1, relative to the library
    energy_curve_db   BLOB,                   -- one value per ~10 s (float32)
    grid_kick_offset_ms REAL,                 -- check_grid.py: kick minus beat, ms
    grid_kick_spread_ms REAL,                 --   how tightly beats sit on kicks
    grid_kick_drift_ms  REAL,                 --   offset change across the song
    grid_kick_hits      REAL,                 --   share of beats with a drum hit
    grid_kick_self_test INTEGER,              --   1 = the check tracked test shifts
    grid_shift_ms       REAL,                 -- total shift applied to beats/downbeats
    stem_bar_db       BLOB,                   -- sections.py: dB per stem per bar (4 x bars)
    phrase_offset     INTEGER                 --   bar (0-7) where 8-bar phrases start
);
CREATE INDEX IF NOT EXISTS songs_bpm ON songs(bpm);
CREATE INDEX IF NOT EXISTS songs_camelot ON songs(camelot);

CREATE TABLE IF NOT EXISTS sections (           -- sections.py: the song's parts, in order
    song_id    INTEGER NOT NULL REFERENCES songs(id),
    idx        INTEGER NOT NULL,
    label      TEXT NOT NULL,                 -- intro, main, breakdown, buildup, drop, outro
    start_bar  INTEGER NOT NULL,              -- index into downbeats
    end_bar    INTEGER NOT NULL,              -- exclusive
    start_s    REAL,
    end_s      REAL,
    PRIMARY KEY (song_id, idx)
);

CREATE TABLE IF NOT EXISTS sets (
    id     INTEGER PRIMARY KEY,
    name   TEXT NOT NULL UNIQUE               -- the CSV file name, e.g. asot_ibiza_2026
);

CREATE TABLE IF NOT EXISTS set_tracks (
    set_id      INTEGER NOT NULL REFERENCES sets(id),
    position    INTEGER NOT NULL,
    song_id     INTEGER REFERENCES songs(id),
    artist      TEXT,
    title       TEXT,
    set_version TEXT,                         -- the version the DJ played
    mix_bpm     REAL,                         -- BPM given by the source (e.g. Spotify)
    note        TEXT,
    PRIMARY KEY (set_id, position)
);
"""


def connect() -> sqlite3.Connection:
    DB_FILE.parent.mkdir(exist_ok=True)
    con = sqlite3.connect(DB_FILE)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA)
    _add_missing_columns(con)
    return con


def _add_missing_columns(con: sqlite3.Connection) -> None:
    """Bring an older database up to SCHEMA by adding new songs columns.

    CREATE TABLE IF NOT EXISTS leaves an existing table as it was, so columns
    added to SCHEMA later are added here (their values start as NULL).
    """
    body = SCHEMA.split("CREATE TABLE IF NOT EXISTS songs (")[1].split(");")[0]
    wanted = {}
    for line in body.splitlines():
        parts = line.split("--")[0].strip().rstrip(",").split()
        if len(parts) >= 2:
            wanted[parts[0]] = parts[1]
    have = {r["name"] for r in con.execute("PRAGMA table_info(songs)")}
    for col, kind in wanted.items():
        if col not in have:
            con.execute(f"ALTER TABLE songs ADD COLUMN {col} {kind}")
    con.commit()


def to_blob(values) -> bytes:
    return np.asarray(values, dtype=np.float32).tobytes()


def from_blob(blob: bytes | None) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float32) if blob else np.zeros(0, np.float32)


def song_id(con: sqlite3.Connection, file: str) -> int:
    """Id of the song row for this file, creating the row if needed."""
    con.execute("INSERT OR IGNORE INTO songs (file) VALUES (?)", (file,))
    return con.execute("SELECT id FROM songs WHERE file = ?", (file,)).fetchone()["id"]


def import_tracklists(con: sqlite3.Connection) -> None:
    """(Re)load every tracklist CSV. Also fills in artist/title of the songs."""
    for path in sorted(TRACKLIST_DIR.glob("*.csv")):
        con.execute("INSERT OR IGNORE INTO sets (name) VALUES (?)", (path.stem,))
        set_id = con.execute("SELECT id FROM sets WHERE name = ?", (path.stem,)).fetchone()["id"]
        con.execute("DELETE FROM set_tracks WHERE set_id = ?", (set_id,))
        with path.open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                sid = None
                if r["file"]:
                    sid = song_id(con, r["file"])
                    con.execute(
                        "UPDATE songs SET artist = ?, title = ? WHERE id = ?",
                        (r["artist"], r["title"], sid),
                    )
                con.execute(
                    "INSERT INTO set_tracks VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        set_id, int(r["position"]), sid, r["artist"], r["title"],
                        r["set_version"], float(r["mix_bpm_spotify"]) if r["mix_bpm_spotify"] else None,
                        r["note"],
                    ),
                )
    con.commit()


def set_songs(con: sqlite3.Connection, set_name: str) -> list[sqlite3.Row]:
    """The analysed songs of a set, in set order (tracks without audio skipped)."""
    return con.execute(
        """
        SELECT st.position, st.mix_bpm, s.*
        FROM set_tracks st JOIN sets ON sets.id = st.set_id JOIN songs s ON s.id = st.song_id
        WHERE sets.name = ? AND s.analysis_version IS NOT NULL
        ORDER BY st.position
        """,
        (set_name,),
    ).fetchall()
