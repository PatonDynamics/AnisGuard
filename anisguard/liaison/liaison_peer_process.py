"""Explicit local peer-process transport. No launcher/profile discovery or defaults.

This is not wired to Peer Workstation's production _connect. Callers must supply and
qualify a launcher manifest, environment and dedicated state paths separately.
"""

from __future__ import annotations

import json
import os
import re
import select
import signal
import subprocess
import sys
import time
from pathlib import Path

import liaison

MAX_FRAME = 264192
MAX_REQUEST = 96 * 1024
MAX_DIAGNOSTICS = 8192
CHROMIUM_DIAGNOSTIC = re.compile(rb"^\[\d+:\d+/\d+\.\d+:[A-Z]+:[^\]\r\n]+\] ")


class PeerProcessError(liaison.LiaisonError):
    pass


class PeerProcess:
    """Single-threaded, sequential bounded request/reply client, no retries.

    stdin EOF asks peer to finish admitted work. A forced local shutdown does not
    prove provider cancellation. All errors are content-free to avoid echoing input.
    Chromium startup diagnostics are discarded under a separate byte cap; all other
    non-JSON output fails closed. JSON messages are never discarded as diagnostics.
    """

    def __init__(
        self,
        command: list[str],
        *,
        cwd: Path,
        environment: dict[str, str],
        timeout: float,
    ):
        if sys.platform != "linux":
            raise PeerProcessError("Peer process transport currently requires Linux")
        if (
            not command
            or not all(isinstance(arg, str) and "\0" not in arg for arg in command)
            or not Path(command[0]).is_absolute()
            or not 0 < timeout <= 125
        ):
            raise PeerProcessError("Explicit peer launch and bounded timeout required")
        self.closed = False
        self.timeout = timeout
        self.pending = bytearray()
        self.diagnostics = 0
        self.process = subprocess.Popen(
            command,
            cwd=cwd,
            env=environment,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            shell=False,
            start_new_session=True,
        )
        os.set_blocking(self.process.stdin.fileno(), False)
        os.set_blocking(self.process.stdout.fileno(), False)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.process.stdin.close()
        # Keep the leader unreaped while signalling its session group. This
        # prevents PID reuse from redirecting cleanup at an unrelated group.
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            exited = os.waitid(
                os.P_PID, self.process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT
            )
            if exited is not None:
                break
            time.sleep(0.01)
        try:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(self.process.pid, sig)
                except ProcessLookupError:
                    break
                if sig == signal.SIGTERM:
                    time.sleep(0.1)
            self.process.wait(timeout=2)
        finally:
            self.process.stdout.close()

    def _next_response(self):
        while b"\n" in self.pending:
            line, _, rest = self.pending.partition(b"\n")
            self.pending = bytearray(rest)
            if CHROMIUM_DIAGNOSTIC.match(line):
                self.diagnostics += len(line) + 1
                if self.diagnostics > MAX_DIAGNOSTICS:
                    raise PeerProcessError("Peer diagnostic bound exceeded")
                continue
            try:
                response = json.loads(line)
            except (ValueError, UnicodeError) as exc:
                raise PeerProcessError("Peer protocol output invalid") from exc
            if not isinstance(response, dict):
                raise PeerProcessError("Peer protocol response invalid")
            return response
        return None

    def _read_response_bytes(self):
        chunk = os.read(self.process.stdout.fileno(), 16384)
        if not chunk:
            raise PeerProcessError("Peer reply lost; outcome uncertain")
        self.pending.extend(chunk)
        if len(self.pending) > MAX_FRAME:
            raise PeerProcessError("Peer output frame exceeds bound")

    def request(self, message):
        if self.closed:
            raise PeerProcessError("Peer transport is closed")
        raw = liaison._json(message) + b"\n"
        if len(raw) > MAX_REQUEST:
            raise PeerProcessError("Peer input frame exceeds bound")
        deadline = time.monotonic() + self.timeout
        offset = 0
        while True:
            if offset == len(raw):
                response = self._next_response()
                if response is not None:
                    return response
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise PeerProcessError("Peer request timed out; outcome uncertain")
            readable, writable, _ = select.select(
                [self.process.stdout],
                [self.process.stdin] if offset < len(raw) else [],
                [],
                remaining,
            )
            if writable:
                try:
                    offset += os.write(self.process.stdin.fileno(), raw[offset:])
                except OSError as exc:
                    raise PeerProcessError(
                        "Peer delivery failed; outcome uncertain"
                    ) from exc
            if readable:
                self._read_response_bytes()
