"""Serialize cooperating preference writers across threads and backend processes.

A stable sibling lock file is required: locking config.json itself would lock the
old inode after atomic replacement. POSIX record locks and Windows byte locks
also interoperate with the PowerShell backend's FileStream.Lock(0, 1).
"""

import copy
import errno
import json
import math
import os
import stat
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from anisguard.platform.deployment_transaction import safe, snapshot

MAX_BYTES = 512 * 1024
LOCK_TIMEOUT = 10.0
_LOCKS = {}
_LOCKS_GUARD = threading.Lock()


class PreferenceError(ValueError):
    """Saved preferences cannot be safely read or merged."""


def parse(raw):
    if len(raw) > MAX_BYTES:
        raise PreferenceError("Saved preferences exceed the 512 KiB bound.")

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise PreferenceError("Saved preferences contain a duplicate JSON key.")
            result[key] = value
        return result

    def finite(_value):
        raise PreferenceError("Saved preferences contain a non-finite number.")

    def number(value):
        result = float(value)
        if not math.isfinite(result):
            finite(value)
        return result

    try:
        value = json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=unique,
            parse_constant=finite,
            parse_float=number,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise PreferenceError("Saved preferences must be valid bounded JSON.") from exc
    if not isinstance(value, dict):
        raise PreferenceError("Saved preferences must contain a JSON object.")
    return value


def _snapshot(path):
    try:
        path = safe(path)
        if path.exists() and path.stat().st_size > MAX_BYTES:
            raise PreferenceError("Saved preferences exceed the 512 KiB bound.")
        before, raw = snapshot(path)
        return before, raw
    except (ValueError, OSError) as exc:
        raise PreferenceError(str(exc)) from exc


def read(path):
    """Missing preferences have defaults; invalid existing preferences do not."""
    _before, raw = _snapshot(path)
    return {} if raw is None else parse(raw)


@contextmanager
def _process_locked(fd, deadline):
    """Hold the byte range shared with cooperating PowerShell writers."""
    acquired = False
    try:
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, 0)
                acquired = True
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                if time.monotonic() >= deadline:
                    raise PreferenceError(
                        "Preference save is busy; retry the save."
                    ) from exc
                time.sleep(0.02)
        yield
    finally:
        if acquired:
            if os.name == "nt":
                import msvcrt

                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.lockf(fd, fcntl.LOCK_UN, 1, 0)


@contextmanager
def _locked(path, *, validate_target=True):
    path = safe(path) if validate_target else Path(os.path.abspath(path))
    lock_path = safe(str(path) + ".lock")
    # lockf is process-owned on POSIX, so it must be paired with a thread lock.
    key = os.path.normcase(os.path.abspath(lock_path))
    with _LOCKS_GUARD:
        thread_lock = _LOCKS.setdefault(key, threading.Lock())
    deadline = time.monotonic() + LOCK_TIMEOUT
    if not thread_lock.acquire(timeout=LOCK_TIMEOUT):
        raise PreferenceError("Preference save is busy; retry the save.")
    fd = None
    try:
        lock_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        safe(lock_path)
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(lock_path, flags, 0o600)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise PreferenceError(
                "Preference lock must be a regular file with one link."
            )
        with _process_locked(fd, deadline):
            # The persistent lock path must still designate the locked file.
            safe(lock_path)
            live = os.stat(lock_path)
            if (info.st_dev, info.st_ino) != (live.st_dev, live.st_ino):
                raise PreferenceError("Preference lock changed; retry after review.")
            yield path
    finally:
        try:
            if fd is not None:
                os.close(fd)
        finally:
            thread_lock.release()


def update(path, transform, *, writer):
    """Validate and merge the latest snapshot under one thread/process lock.

    Same-key writes follow lock acquisition order; the last completed transaction
    wins. A response is successful only after disk readback. External writers
    that ignore the lock are refused when drift is observed before replacement.
    """
    with _locked(path) as path:
        before, raw = _snapshot(path)
        current = {} if raw is None else parse(raw)
        candidate = transform(copy.deepcopy(current))
        try:
            encoded = (json.dumps(candidate, indent=4, allow_nan=False) + "\n").encode()
        except (ValueError, TypeError, RecursionError) as exc:
            raise PreferenceError(
                "Preference update must contain valid finite JSON."
            ) from exc
        parse(encoded)
        if candidate == current and raw is not None:
            return current

        def guard():
            live, live_raw = _snapshot(path)
            if live != before or live_raw != raw:
                raise PreferenceError(
                    "Saved preferences changed during save; retry after review."
                )

        writer(str(path), candidate, pre_replace=guard)
        if read(path) != candidate:
            raise PreferenceError(
                "Saved preference readback differs; save is not confirmed."
            )
        return candidate
