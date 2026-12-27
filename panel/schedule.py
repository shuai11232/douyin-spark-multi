"""Persistent, per-member schedules. Public timestamps use Beijing time."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import secrets
import tempfile
import threading


_CST = timezone(timedelta(hours=8))
_DAY = timedelta(days=1)
_MUTEX = threading.Lock()


def _now():
    return datetime.now(_CST).replace(tzinfo=None, microsecond=0)


def _load(home):
    try:
        return json.loads((home / "schedule.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return dict(active=False, start="20:00", end="", next="", last="", result="")


@contextmanager
def _locked(home):
    with _MUTEX:
        if os.name == "posix":
            import fcntl
            fd = os.open(home / ".schedule.lock", os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                yield
            finally:
                os.close(fd)
        else:
            yield


def _save(home, row):
    # mkstemp creates the file with mode 0600 on Linux.
    fd, temp = tempfile.mkstemp(dir=home, prefix=".schedule-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(row, output, ensure_ascii=False)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temp, home / "schedule.json")
        if os.name == "posix":
            directory = os.open(home, os.O_DIRECTORY | os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        Path(temp).unlink(missing_ok=True)


def _next(row, now):
    first = datetime.fromisoformat(f"{now.date()} {row['start']}")
    delay = 0
    if row["end"]:
        end = datetime.fromisoformat(f"{now.date()} {row['end']}")
        delay = secrets.randbelow(int((end - first).total_seconds()))
    if first < now or row["last"][:10] == str(now.date()):
        first += _DAY
    return str(first + timedelta(seconds=delay))


def prepare(home: Path, active: bool, start="20:00", end=""):
    with _locked(home):
        row = _load(home)
        if active:
            row.update(start=start, end=end)
        row.update(active=active, next=_next(row, _now()) if active else "")
        _save(home, row)
        return row


def _stale(row, now):
    return row["active"] and row["next"][:10] < str(now.date())


def get(home: Path):
    row = _load(home)
    if _stale(row, _now()):
        with _locked(home):
            row = _load(home)
            now = _now()
            if _stale(row, now):
                row["next"] = _next(row, now)
                _save(home, row)
    return row


def _due(row, now):
    today = str(now.date())
    return (row["active"] and row["last"][:10] != today
            and row["next"][:10] == today and row["next"] <= str(now))


def due(home: Path) -> bool:
    return _due(get(home), _now())


def claim(home: Path) -> bool:
    with _locked(home):
        row = _load(home)
        now = _now()
        if _stale(row, now):
            row["next"] = _next(row, now)
            _save(home, row)
        if not _due(row, now):
            return False
        row.update(last=str(now), result="running")
        row["next"] = _next(row, now)
        _save(home, row)
        return True


def finish(home: Path, success: bool):
    with _locked(home):
        row = _load(home)
        if row["result"] == "running":
            row["result"] = "success" if success else "failed"
            _save(home, row)
        return row
