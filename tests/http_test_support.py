"""Small helpers for subprocess-backed HTTP readiness checks."""

import errno
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path

_TRANSIENT_ERRNOS = {
    errno.ECONNREFUSED,
    errno.ECONNRESET,
    errno.ETIMEDOUT,
}


def _is_transient_startup_error(error):
    if isinstance(error, urllib.error.HTTPError):
        return False
    reason = error.reason if isinstance(error, urllib.error.URLError) else error
    return isinstance(reason, (TimeoutError, socket.timeout)) or (
        isinstance(reason, OSError) and reason.errno in _TRANSIENT_ERRNOS
    )


def _read_log(log_path):
    return Path(log_path).read_text(encoding="utf-8", errors="replace")


def _fail_startup(message, process, log_path):
    status = process.poll()
    raise AssertionError(
        f"{message} (exit={status})\n--- child log ---\n{_read_log(log_path)[-8000:]}"
    )


def wait_for_console_marker(
    process, log_path, marker, *, deadline, message, interval=0.05
):
    """Wait for a known startup line without probing a partially started listener."""
    while True:
        now = time.monotonic()
        if process.poll() is not None or now >= deadline:
            _fail_startup(message, process, log_path)
        if marker in _read_log(log_path):
            if process.poll() is not None or time.monotonic() >= deadline:
                _fail_startup(message, process, log_path)
            return
        time.sleep(min(interval, deadline - now))


def wait_for_http(process, url, log_path, *, deadline, message, interval=0.05):
    """Wait for a child listener and return its first successful response body."""
    while True:
        now = time.monotonic()
        if process.poll() is not None or now >= deadline:
            _fail_startup(message, process, log_path)
        remaining = deadline - now
        try:
            with urllib.request.urlopen(url, timeout=min(1, remaining)) as response:
                body = response.read()
            if time.monotonic() >= deadline:
                _fail_startup(message, process, log_path)
            return body
        except (OSError, urllib.error.URLError, TimeoutError) as error:
            if not _is_transient_startup_error(error):
                raise
            now = time.monotonic()
            if process.poll() is not None or now >= deadline:
                _fail_startup(message, process, log_path)
            time.sleep(min(interval, deadline - now))
