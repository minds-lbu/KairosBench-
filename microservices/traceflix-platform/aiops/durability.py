"""
Crash-safe file primitives shared by every pipeline that writes durable state.

``streaming.window_store`` answers the ACID question for the live engines' window
cache by handing it to SQLite. Everything else in this repo still writes plain
files -- the campaign record, the ground-truth labels, the resume checkpoints and
every result table the paper and the dashboard read -- and each of those was
written the way a script writes a file: open, write, let the process exit.

Three failure modes follow from that, and all three are reachable here rather
than theoretical:

  * **A reader can see a half-written file.** ``webui.backend.app`` serves
    ``/api/results/*`` by ``pd.read_csv`` on the same paths that
    ``/api/offline/run`` launches an experiment to rewrite. ``to_csv`` truncates
    the file and then streams into it, so a poll landing in that gap parses a
    table that has no relation to either the old run or the new one, and reports
    it as a result. ``atomic_path`` closes the gap: the new table is built beside
    the old one under a temporary name and moved into place with ``os.replace``,
    which is atomic on both POSIX and NTFS. A reader sees the previous file or
    the next one, never a torn one.

  * **An acknowledged write can be lost.** ``flush()`` moves bytes from Python's
    buffer to the OS, not to the disk. The campaign recorder ran for thirty
    hours in-pod against a cluster it was also perturbing; an evicted node loses
    whatever the page cache had not written back. ``fsync`` is what makes a
    record survive that, and it is cheap at these rates -- one per instant every
    fifteen seconds, or one per episode every few minutes.

  * **A crash mid-record leaves a torn one.** A nine-service instant written as
    nine ``write()`` calls can be interrupted after four, leaving a timestamp
    that looks complete and is not. ``append_record`` issues the whole group as a
    single write, so the tear can only ever be at the very end of the file, where
    ``iter_jsonl`` finds it and stops -- rather than in the middle, where a
    reader would silently accept a partial observation.

The reading side matters as much as the writing side, so it lives here too.
``iter_jsonl`` streams a record log a line at a time and tolerates a torn tail
instead of wrapping a whole file in one ``try``, which is how the caches this
replaces could lose every record *after* the first bad line -- and in an append
log, that is the newest data.

Memory is the other half of the brief. Every helper here streams: a table goes to
the temporary file through pandas' own writer rather than through a string in
memory, and a record log is iterated rather than read. Nothing in this module
holds a file's worth of anything.
"""
from __future__ import annotations

import contextlib
import json
import math
import os
import tempfile
from pathlib import Path
from typing import Any, Iterator


# --------------------------------------------------------------------------- #
# atomic replace                                                               #
# --------------------------------------------------------------------------- #
def fsync_dir(path: Path) -> None:
    """Flush the directory entry, so a rename survives a power cut.

    POSIX only. Windows offers no handle to a directory that ``FlushFileBuffers``
    will accept, and Python cannot open one, so this is a no-op there: the file's
    own contents are still fsynced before the rename, and ``os.replace`` is
    atomic on NTFS. The difference is confined to a power cut in the instant
    between the two, which is a narrower window than the whole-file truncation
    this replaces.
    """
    if os.name != "posix":
        return
    fd = os.open(str(path), os.O_RDONLY)
    try:
        os.fsync(fd)
    except OSError:
        pass                                  # some filesystems refuse; not fatal
    finally:
        os.close(fd)


@contextlib.contextmanager
def atomic_path(path: str | Path, suffix: str = "") -> Iterator[Path]:
    """Yield a temporary path that becomes ``path`` atomically, or not at all.

    The writer is handed a real path rather than a file object on purpose:
    ``DataFrame.to_csv`` and ``matplotlib.savefig`` want somewhere to write, and
    routing them through a buffer first would mean holding the whole artefact in
    memory to gain nothing. The temporary lives in the destination's own
    directory so the final move is a rename within one filesystem, which is what
    makes it atomic; ``/tmp`` would silently turn it into a copy.

    An exception anywhere inside the block leaves the previous file untouched and
    removes the temporary, so a failed run cannot half-replace a committed result.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent),
                               prefix=f".{path.name}.", suffix=suffix or ".tmp")
    os.close(fd)
    tmp_p = Path(tmp)
    try:
        yield tmp_p
        # The data reaches the platter before the rename publishes it, so the
        # name can never point at a file whose contents are still only in the
        # page cache. Reopened read-write rather than read-only: Windows refuses
        # to flush a handle that was not opened for writing.
        fd = os.open(str(tmp_p), os.O_RDWR)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp_p, path)
        fsync_dir(path.parent)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_p)
        raise


def atomic_write(path: str | Path, data: str | bytes,
                 encoding: str = "utf8") -> None:
    """Replace ``path`` with ``data`` in one indivisible step."""
    with atomic_path(path) as tmp:
        with open(tmp, "wb") as fh:
            fh.write(data.encode(encoding) if isinstance(data, str) else data)


def atomic_json(path: str | Path, obj: Any, indent: int = 2) -> None:
    """Write a JSON document atomically, with non-finite values made explicit.

    ``json.dumps`` writes NaN and Infinity as bare tokens that Python reads back
    and nothing else does -- so a summary carrying one is valid only to the
    process that wrote it. They are mapped to ``null`` here, which every parser
    understands as "no value", which is what a NaN in a summary means.
    """
    with atomic_path(path) as tmp:
        with open(tmp, "w", encoding="utf8", newline="\n") as fh:
            json.dump(_null_nonfinite(obj), fh, indent=indent, allow_nan=False)
            fh.write("\n")


def atomic_csv(df, path: str | Path, index: bool = False, **kw) -> None:
    """Write a DataFrame atomically, streaming through pandas' own writer.

    ``index=False`` is the default because every call site in this repo passes
    it; the artefacts are records, not indexed frames, and an accidental index
    column changes the schema the dashboard and the paper's tables read.
    """
    with atomic_path(path, suffix=".csv") as tmp:
        df.to_csv(tmp, index=index, **kw)


def atomic_savefig(fig, path: str | Path, **kw) -> None:
    """Save a matplotlib figure atomically.

    A figure is read by the dashboard's ``/api/results/figures/{name}`` while the
    experiment that draws it may be running, and a PNG truncated mid-write is not
    a partial image but an unreadable one.
    """
    with atomic_path(path, suffix=Path(path).suffix or ".png") as tmp:
        fig.savefig(tmp, **kw)


# --------------------------------------------------------------------------- #
# durable append                                                               #
# --------------------------------------------------------------------------- #
def append_record(fh, text: str) -> None:
    """Append one record -- however many lines it spans -- and make it durable.

    One ``write`` for the whole group, so an interrupted append can only truncate
    the tail of the file rather than interleave a partial record into the middle
    of it, and one ``fsync``, so a record the caller has been told was written is
    on the platter rather than in the page cache. Both are what separate "the
    process wrote it" from "the record exists".

    The cost is one fsync per call, which is why callers batch a whole instant or
    a whole episode into one call rather than calling it per line.
    """
    fh.write(text)
    fh.flush()
    os.fsync(fh.fileno())


def json_line(obj: Any) -> str:
    """One JSON record plus its newline, with every non-finite value repaired.

    ``histogram_quantile`` over an empty bucket rate returns NaN, and a collector
    that returns one would otherwise put the bare token ``NaN`` into a record log
    that is meant to be readable by anything. Repaired to 0.0 here -- the same
    repair ``streaming.window_store`` makes on the way into the database, so the
    two stores of the same window agree -- and ``allow_nan=False`` turns anything
    this misses into an error at the write rather than a value that poisons a fit
    weeks later.
    """
    return json.dumps(_zero_nonfinite(obj), allow_nan=False) + "\n"


def _zero_nonfinite(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _zero_nonfinite(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_zero_nonfinite(v) for v in obj]
    if isinstance(obj, float) and not math.isfinite(obj):
        return 0.0
    return obj


def _null_nonfinite(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _null_nonfinite(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_null_nonfinite(v) for v in obj]
    if isinstance(obj, float) and not math.isfinite(obj):
        return None
    return obj


# --------------------------------------------------------------------------- #
# streaming, tear-tolerant reads                                               #
# --------------------------------------------------------------------------- #
def iter_jsonl(path: str | Path) -> Iterator[dict]:
    """Yield each parseable record of a JSONL log, oldest first.

    Streams: the file is never materialised, so a campaign record of any length
    costs one line at a time rather than its own size twice over -- once as the
    text and once as the parsed objects.

    A line that does not parse costs that line and nothing else. The readers this
    replaces wrapped a whole file in one ``try``, which discards every record
    *after* the first bad one; since a torn record can only be the last one, that
    is the difference between losing the final instant of a run and losing
    everything the run collected after its first hiccup.
    """
    p = Path(path)
    if not p.exists():
        return
    with p.open("r", encoding="utf8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except ValueError:
                continue


def count_lines(path: str | Path) -> int:
    """Non-empty lines in a file, without reading it into memory."""
    p = Path(path)
    if not p.exists():
        return 0
    with p.open("r", encoding="utf8", errors="replace") as fh:
        return sum(1 for line in fh if line.strip())
