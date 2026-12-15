"""
The collected-window store: a transactional, bounded replacement for appending
JSON lines to ``data/live_stream_cache.jsonl``.

The cluster engine collects nine windows every cadence and they are the training
set that decides which observability configurations can honestly be fitted (see
``streaming.cluster_detect``). That makes this file the one piece of durable state
the live pages own, and an append-only text log was the wrong shape for it twice
over.

**It was not transactional.** Each of the nine services was a separate
``write()`` and the flush came after all nine, so a crash mid-instant left some
services recorded and others not, at a timestamp that then looked complete. A
torn final line was worse than losing it: the reader wrapped a whole file in one
``try``, so a bad line discarded every window *after* it -- and in an append log
the newest data is exactly what follows. Nothing was ever fsynced, so a power cut
lost whatever the OS had not got round to. The de-duplication that the reader did
with a dict was not a constraint but a coin toss: whichever copy of a
``(service, ts)`` was read last won, silently. And provenance -- whether a window
was collected at the present instant or reconstructed historically, which is the
whole basis on which C2-C4 are allowed to be fitted at all -- was inferred from
*which file a line was found in*, so copying the record into a ``results_live_*``
directory would have relabelled 1,962 live windows as replayed with no diagnostic
at all.

**It was unbounded, at both ends.** Nine windows every ten seconds is 77,760 a
day, 623 bytes each on disk and 2,651 in memory as ``Window`` objects. The page's
``/info`` endpoint re-read and re-parsed the entire file on every poll, so after
four days of collection a single page load would have materialised 300,000
windows and 800 MB, and after a month, 5.3 GB. The store answers the counting
questions in SQL instead, so the poll path allocates nothing per window, and
caps what a fit is allowed to materialise.

SQLite, in WAL mode, because the properties wanted here are precisely the ones a
database already has, and the alternative was reimplementing fsync ordering,
torn-record recovery, uniqueness and cross-process locking by hand:

  * **Atomic.** One instant -- all nine services, or none of them -- is one
    transaction. There is no longer a state in which an instant is half recorded.
  * **Consistent.** ``UNIQUE(service, ts)`` is enforced at write time rather than
    reconstructed by the reader. ``origin`` is stamped by the writer that knows
    the answer and constrained by CHECK, never re-derived from a path. ``anom``
    is derived from ``fault`` by the schema, so the label and the flag the counts
    are taken from cannot drift apart. NaNs are repaired on the way in, once,
    instead of on every read.
  * **Isolated.** WAL lets the page's readers run concurrently with the engine's
    writer without either blocking the other, and a reader never sees a partly
    written instant. Two backend processes pointed at the same store serialise
    instead of interleaving lines.
  * **Durable.** ``synchronous=FULL`` fsyncs the commit, so an acknowledged
    instant survives a power cut. At one commit per cadence this costs nothing
    measurable.

Bounds, both disclosed rather than silent:

  * ``FIT_CAP`` windows is the most a fit may materialise -- a limit set by how
    long a refit may block the scoring loop, not by memory, and far below it.
    Sampling is stratified: every eligible anomalous window up to
    ``FIT_ANOM_CAP``, then normal ones to fill, spread evenly over the pool's
    history rather than taken newest-first (``sample`` says why). With the
    measured campaign imported the cap binds, and ``sample_stats`` reports the
    sampled prevalence beside the store's true one so the shift is visible on the
    page.
  * ``KEEP_NORMAL`` bounds the store on disk by deleting the oldest *normal*
    windows. Anomalous windows are never pruned at any age: they are the scarce
    observation, they are what ``_MIN_ANOM`` gates on, and the telemetry backends'
    retention means a discarded one cannot be re-collected.
"""
from __future__ import annotations

import glob
import json
import math
import os
import sqlite3
import threading
import time
from pathlib import Path

from collectors.telemetry import Window

_AIOPS = Path(__file__).resolve().parents[1]

DB_PATH = _AIOPS / "data" / "live_windows.db"

# JSONL sources imported into the store, with the provenance each carries. These
# are read incrementally and never written: `live_replay` owns its resume
# checkpoints, and the original record log is left exactly as it was so the
# migration cannot lose anything it has not already stored.
#
# The measured campaign is admitted as "live" because that is what the origin
# rule asks about: `record_campaign` collected all four pillars at the instant
# each window is labelled, from this cluster, with the same `collect_window`.
# Only v3 is named, and by exact path. v1 predates the trace-pillar fix (its
# trace features are a constant and its error_spans structurally zero) and v2 is
# an 18-window smoke file; a glob would admit both.
SOURCES: tuple[tuple[str, str], ...] = (
    ("data/results_live*/live_windows_cache.jsonl", "replay"),
    ("data/live_stream_cache.jsonl", "live"),
    ("data/campaign_windows_v3.jsonl", "live"),
)

ORIGINS = ("live", "replay")

# How much a fit may materialise. Set by refit *time*, not memory: 2,493 windows
# already cost 28-41 s of which the LSTM is most, and a switch that blocks the
# scoring loop for minutes is not a switch anyone will use. 6,000 windows is
# ~16 MB, two orders below anything that would trouble the process.
FIT_CAP = int(os.getenv("TF_FIT_CAP", "6000"))
# At most a third of a capped sample may be anomalous, so stratifying to keep
# rare faults can shift the base rate but cannot invert it.
FIT_ANOM_CAP = int(os.getenv("TF_FIT_ANOM_CAP", "2000"))
# Normal windows retained on disk; ~5 days at the default cadence, ~250 MB.
# 0 disables pruning entirely. Anomalous windows are outside this budget.
KEEP_NORMAL = int(os.getenv("TF_KEEP_NORMAL", "400000"))

# Knuth's multiplicative constant and the least prime above 2**32, for thinning a
# class without aligning to the nine-row instant (see `_pick`). A rowid below
# ~3e9 keeps the product inside SQLite's 64-bit integers.
_SCRAMBLE = 2654435761
_PRIME = 4294967311

_SCHEMA = """
CREATE TABLE IF NOT EXISTS windows (
    service TEXT    NOT NULL,
    ts      REAL    NOT NULL,
    fault   TEXT    NOT NULL,
    -- Derived by the schema, not by the caller: the counts the page reports are
    -- taken from this column and a row whose flag disagreed with its label would
    -- be counted as one class and fitted as the other.
    anom    INTEGER NOT NULL GENERATED ALWAYS AS (fault != 'normal') STORED,
    -- Stamped by the writer that knows how the window was collected. The rule
    -- that C2-C4 may only be fitted on live-collected windows rests entirely on
    -- this being a recorded fact rather than a guess from a file path.
    origin  TEXT    NOT NULL CHECK (origin IN ('live', 'replay')),
    metrics TEXT    NOT NULL,
    logs    TEXT    NOT NULL,
    traces  TEXT    NOT NULL,
    events  TEXT    NOT NULL,
    UNIQUE (service, ts)
);
-- Covers the poll path: counts and prevalence per origin without touching a row.
CREATE INDEX IF NOT EXISTS idx_windows_stats ON windows (origin, anom);
-- Covers the fit path: (origin, class) lookups, and the rowid thinning.
CREATE INDEX IF NOT EXISTS idx_windows_pick  ON windows (origin, anom, ts DESC);

-- How far each JSONL source has been imported, so start-up re-reads only what
-- has been appended since rather than the whole file.
CREATE TABLE IF NOT EXISTS sources (
    path     TEXT PRIMARY KEY,
    origin   TEXT NOT NULL,
    size     INTEGER NOT NULL,
    mtime    REAL    NOT NULL,
    offset   INTEGER NOT NULL,
    rows     INTEGER NOT NULL DEFAULT 0,
    synced_at REAL   NOT NULL
);
"""

_PILLARS = ("metrics", "logs", "traces", "events")


def _clean(pillar: dict | None) -> str:
    """One pillar as JSON, with every non-finite value mapped to 0.0.

    ``histogram_quantile`` over an empty bucket rate returns NaN, which
    GradientBoosting refuses to fit on, and ``json.dumps`` writes as the bare
    token ``NaN`` -- accepted by Python's parser but not JSON, so the log was not
    reliably readable by anything else. Repairing on the way in means it is done
    once per window rather than once per read, and ``allow_nan=False`` turns any
    case this misses into an error at the write instead of a value that silently
    poisons a fit weeks later.
    """
    out = {}
    for k, v in (pillar or {}).items():
        try:
            f = float(v)
        except (TypeError, ValueError):
            f = 0.0
        out[k] = 0.0 if not math.isfinite(f) else f
    return json.dumps(out, allow_nan=False)


class WindowStore:
    """Transactional store for collected windows. One per process, per path."""

    def __init__(self, path: Path = DB_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._sync_lock = threading.Lock()
        with self._conn() as c:
            c.executescript(_SCHEMA)

    # -- connections -------------------------------------------------------- #
    def _conn(self) -> sqlite3.Connection:
        """One connection per thread.

        The engine writes from its own thread while FastAPI answers ``/info`` on
        others, and a sqlite3 connection may not cross threads. WAL is what makes
        that concurrency free rather than a queue: readers see the last committed
        instant and never block the writer, which on a rollback-journal database
        they would.
        """
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=30.0, isolation_level="DEFERRED")
            conn.execute("PRAGMA journal_mode=WAL")
            # The point of the exercise: an acknowledged instant is on the platter.
            conn.execute("PRAGMA synchronous=FULL")
            conn.execute("PRAGMA foreign_keys=ON")
            # A writer that finds the database locked waits instead of raising;
            # 30 s is far beyond anything a 9-row commit can hold it for.
            conn.execute("PRAGMA busy_timeout=30000")
            self._local.conn = conn
        return conn

    def close(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None

    # -- writing ------------------------------------------------------------ #
    def append(self, windows: list[Window], origin: str = "live") -> int:
        """Record one instant. All of it commits, or none of it does.

        Returns how many rows were new. A window whose ``(service, ts)`` is
        already stored is ignored rather than overwriting: a replay resuming from
        its checkpoint re-offers instants it has already contributed, and the
        stored copy is by definition the one earlier decisions were made on.
        """
        if origin not in ORIGINS:
            raise ValueError(f"unknown origin {origin!r}")
        if not windows:
            return 0
        rows = [(w.service, float(w.ts), w.fault, origin,
                 *(_clean(getattr(w, p, None)) for p in _PILLARS))
                for w in windows]
        conn = self._conn()
        with conn:                      # BEGIN .. COMMIT, or ROLLBACK on raise
            cur = conn.executemany(
                "INSERT OR IGNORE INTO windows "
                "(service, ts, fault, origin, metrics, logs, traces, events) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
            return cur.rowcount

    # -- importing the JSONL sources ---------------------------------------- #
    def sync_sources(self, sources: tuple[tuple[str, str], ...] = SOURCES) -> dict:
        """Ingest whatever the JSONL sources have gained since the last call.

        Incremental by byte offset, so a start-up after the first costs a stat per
        file rather than a re-parse of everything. A file that has shrunk has been
        rewritten rather than appended to, so its offset is reset and it is read
        again from the top -- which is safe to do at any time because the insert
        ignores rows already stored.

        A malformed line costs that line and nothing else. The log this replaces
        wrapped a whole file in one ``try``, so a single bad line discarded every
        window after it; in an append log that is the newest data.
        """
        imported = {"rows": 0, "skipped": 0, "files": 0}
        with self._sync_lock:
            conn = self._conn()
            for pattern, origin in sources:
                for path in sorted(glob.glob(str(_AIOPS / pattern))):
                    try:
                        st = os.stat(path)
                    except OSError:
                        continue
                    key = str(Path(path).resolve())
                    row = conn.execute(
                        "SELECT size, mtime, offset FROM sources WHERE path = ?",
                        (key,)).fetchone()
                    offset = 0
                    if row is not None:
                        size, mtime, offset = row
                        if st.st_size == size and st.st_mtime == mtime:
                            continue                     # untouched since last sync
                        if st.st_size < offset:
                            offset = 0                   # truncated / rewritten
                    n, bad, offset = self._ingest(conn, path, origin, offset)
                    imported["rows"] += n
                    imported["skipped"] += bad
                    imported["files"] += 1
                    with conn:
                        conn.execute(
                            "INSERT INTO sources "
                            "(path, origin, size, mtime, offset, rows, synced_at) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?) "
                            "ON CONFLICT(path) DO UPDATE SET "
                            "size=excluded.size, mtime=excluded.mtime, "
                            "offset=excluded.offset, rows=rows+excluded.rows, "
                            "synced_at=excluded.synced_at",
                            (key, origin, st.st_size, st.st_mtime, offset, n,
                             time.time()))
        return imported

    def _ingest(self, conn: sqlite3.Connection, path: str, origin: str,
                offset: int) -> tuple[int, int, int]:
        """Read one source from ``offset``, returning (inserted, skipped, offset).

        The offset advances only over lines that parsed, so a partially flushed
        final line is re-read whole on the next sync rather than being consumed
        broken and skipped forever.
        """
        inserted = bad = 0
        batch: list[tuple] = []
        with open(path, "rb") as fh:
            fh.seek(offset)
            for raw in fh:
                if not raw.endswith(b"\n"):
                    break                       # still being written; leave it
                offset += len(raw)
                line = raw.decode("utf8", "replace").strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                    batch.append((
                        str(d["service"]), float(d["ts"]), str(d["fault"]), origin,
                        *(_clean(d.get(p)) for p in _PILLARS)))
                except Exception:
                    bad += 1
                    continue
                if len(batch) >= 2000:
                    inserted += self._flush(conn, batch)
                    batch = []
        if batch:
            inserted += self._flush(conn, batch)
        return inserted, bad, offset

    @staticmethod
    def _flush(conn: sqlite3.Connection, batch: list[tuple]) -> int:
        with conn:
            cur = conn.executemany(
                "INSERT OR IGNORE INTO windows "
                "(service, ts, fault, origin, metrics, logs, traces, events) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", batch)
            return cur.rowcount

    # -- counting (the page-poll path: allocates nothing per window) --------- #
    def stats(self) -> dict[str, dict]:
        """Rows and anomalous rows per origin, from the covering index.

        This is what the ``/info`` endpoint needs, and answering it in SQL is the
        difference between a poll that allocates nothing and one that materialised
        the entire store as ``Window`` objects -- 800 MB after four days of
        collection, 5.3 GB after a month.
        """
        out = {o: {"windows": 0, "anomalous": 0} for o in ORIGINS}
        for origin, n, anom in self._conn().execute(
                "SELECT origin, COUNT(*), COALESCE(SUM(anom), 0) "
                "FROM windows GROUP BY origin"):
            out[origin] = {"windows": int(n), "anomalous": int(anom)}
        return out

    def pool_stats(self, origins: tuple[str, ...]) -> tuple[int, int]:
        """(windows, anomalous) over the given origins."""
        s = self.stats()
        return (sum(s[o]["windows"] for o in origins),
                sum(s[o]["anomalous"] for o in origins))

    def size_bytes(self) -> int:
        total = 0
        for suffix in ("", "-wal", "-shm"):
            try:
                total += os.path.getsize(str(self.path) + suffix)
            except OSError:
                pass
        return total

    # -- sampling (the fit path: bounded by construction) ------------------- #
    def sample_stats(self, origins: tuple[str, ...], cap: int = FIT_CAP,
                     anom_cap: int = FIT_ANOM_CAP) -> dict:
        """What ``sample`` would return, without materialising it.

        Lets the page state up front how large the training sample will be and
        whether the cap bound it -- and, when it did, what the sample's prevalence
        will be beside the store's true one, because stratifying to keep rare
        faults shifts the base rate and that must be visible rather than inferred
        from a smaller number somewhere else.
        """
        n, anom = self.pool_stats(origins)
        take_anom = min(anom, anom_cap, cap)
        take_norm = min(n - anom, max(0, cap - take_anom))
        total = take_anom + take_norm
        return {
            "windows": total,
            "anomalous": take_anom,
            "store_windows": n,
            "store_anomalous": anom,
            "capped": total < n,
            "cap": cap,
            "anom_cap": anom_cap,
            "prevalence": round(take_anom / total, 4) if total else 0.0,
            "store_prevalence": round(anom / n, 4) if n else 0.0,
        }

    def sample(self, origins: tuple[str, ...], cap: int = FIT_CAP,
               anom_cap: int = FIT_ANOM_CAP) -> list[Window]:
        """The windows a fit may see: stratified, capped, returned in ts order.

        Two index-driven queries with LIMITs rather than one scan, so the peak
        allocation is a function of ``cap`` and not of the store. Every eligible
        anomalous window is offered before any normal one, because they are the
        scarce class and the newest ``cap`` windows outright would drop a fault
        injected an hour ago in favour of an hour of quiet.

        Normal windows are taken at an even stride across the pool, not newest
        first. Newest-first handed the fit whatever the mesh was doing in its
        last few hours of collection -- with the measured campaign imported and a
        pause in collection after it, that was 4,500 windows from one morning of
        one regime, and the model then called a median healthy window on another
        day anomalous (p = 0.63; 544 false alarms in an 801-window session). A
        stride over the whole pool cut that to 23, against 15 for the uncapped
        pool (measured 2026-09-16, C1).
        """
        if not origins:
            return []
        take_anom = min(anom_cap, cap)
        rows = self._pick(origins, 1, take_anom)
        limit = max(0, cap - len(rows))
        n, anom = self.pool_stats(origins)
        rows += self._pick(origins, 0, limit, stride=max(1, (n - anom) // max(1, limit)))
        rows.sort(key=lambda r: r[1])                   # oldest first, as a fit expects
        return [Window(ts=r[1], service=r[0], fault=r[2],
                       **{p: json.loads(r[3 + i]) for i, p in enumerate(_PILLARS)})
                for r in rows]

    def iter_signals(self, origins: tuple[str, ...]):
        """Every eligible window, per service in time order, as ``Window`` objects.

        For the one computation that needs contiguity rather than a sample: a
        rolling per-service reference (``streaming.relative``) has to walk each
        service's history in order, and a stratified sample has holes exactly
        around the faults. Streamed from a cursor over the ``(service, ts)``
        unique index, so nothing is held beyond the row being yielded -- the
        caller decides what to keep.
        """
        if not origins:
            return
        places = ",".join("?" * len(origins))
        cur = self._conn().execute(
            f"SELECT service, ts, fault, metrics, logs, traces, events "
            f"FROM windows WHERE origin IN ({places}) ORDER BY service, ts",
            origins)
        for r in cur:
            yield Window(ts=r[1], service=r[0], fault=r[2],
                         **{p: json.loads(r[3 + i]) for i, p in enumerate(_PILLARS)})

    def _pick(self, origins: tuple[str, ...], anom: int, limit: int,
              stride: int = 1) -> list[tuple]:
        """Newest ``limit`` rows of one class, thinned to about one in ``stride``.

        The thinning is applied inside a subquery the covering index answers on
        its own, so a large pool is thinned without reading the rows it drops. It
        is a scrambled rowid (multiplied modulo a prime), not ``rowid % stride``:
        an instant is nine consecutive rowids, so a plain stride of 3 or 9 would
        keep the same services at every instant. Rowids follow insertion order,
        which is time order for every source, so the kept rows are spread evenly
        over time. The stride is the floor of pool/limit, so on average at least
        ``limit`` rows survive; a shortfall is a handful of rows, not a class.
        """
        if limit <= 0:
            return []
        places = ",".join("?" * len(origins))
        thin = "" if stride <= 1 else f" AND ((rowid * {_SCRAMBLE}) % {_PRIME}) % {int(stride)} = 0"
        return self._conn().execute(
            f"SELECT service, ts, fault, metrics, logs, traces, events "
            f"FROM windows WHERE rowid IN ("
            f"  SELECT rowid FROM windows WHERE origin IN ({places}) AND anom = ?{thin}) "
            f"ORDER BY ts DESC LIMIT ?",
            (*origins, anom, limit)).fetchall()

    # -- retention ---------------------------------------------------------- #
    def prune(self, keep_normal: int = KEEP_NORMAL) -> int:
        """Bound the store on disk by deleting the oldest *normal* windows.

        Anomalous windows are never pruned, at any age. They are ~2% of the store,
        they are what the minimum-anomalous gate is measured against, and Loki,
        Tempo and the Kubernetes event API have all long since dropped the
        telemetry a discarded one was built from -- so unlike a normal window it
        cannot be collected again by waiting.

        One transaction, so a crash leaves the store either as it was or as it
        should be. ``keep_normal=0`` disables pruning.
        """
        if keep_normal <= 0:
            return 0
        conn = self._conn()
        (n_norm,) = conn.execute(
            "SELECT COUNT(*) FROM windows WHERE anom = 0").fetchone()
        if n_norm <= keep_normal:
            return 0
        with conn:
            cur = conn.execute(
                "DELETE FROM windows WHERE rowid IN ("
                "  SELECT rowid FROM windows WHERE anom = 0 "
                "  ORDER BY ts ASC LIMIT ?)", (n_norm - keep_normal,))
            return cur.rowcount


# --------------------------------------------------------------------------- #
# process-wide singleton                                                       #
# --------------------------------------------------------------------------- #
_STORE: WindowStore | None = None
_STORE_LOCK = threading.Lock()


def store() -> WindowStore:
    """The shared store. First caller opens it and imports the JSONL sources."""
    global _STORE
    with _STORE_LOCK:
        if _STORE is None:
            s = WindowStore()
            s.sync_sources()
            _STORE = s
        return _STORE
