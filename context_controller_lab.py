"""Opt-in loopback Learning Lab backed by one persistent repository engine.

The ordinary application imports this module lazily. Merely opening its normal
UI never prepares models, starts the experimental native process, or changes a
production setting. A separately launched Lab owns its own loopback listener.
"""

from __future__ import annotations

import argparse
import atexit
import http.server
import json
import os
import secrets
import threading
import time
from functools import partial
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from context_controller_contract import ControllerError

ROOT = Path(__file__).resolve().parent
MAX_BODY = 2 * 1024 * 1024
NATIVE_CONTROLLER_OPERATIONS = frozenset(
    {"run", "lab_run", "lab_replay", "lab_transfer"}
)


class LearningLab:
    """Serialize Lab lifecycle and lazily prepare exactly one native engine."""

    def __init__(
        self,
        repo: Path,
        binary: Path | None = None,
        *,
        engine=None,
        capture_learning: bool = True,
        use_source_snapshot: bool | Literal["compact"] = False,
    ):
        if not repo.is_absolute() or repo.is_symlink() or repo.resolve() != repo:
            raise ControllerError("Lab requires an exact canonical repository")
        self.repo = repo
        if (ROOT / "CONTEXT_RUNTIME.json").exists():
            from scripts.prepare_context_runtime import verify

            try:
                self.runtime_identity = verify(ROOT)
            except (ValueError, OSError) as error:
                raise ControllerError(
                    f"Frozen context runtime refused: {error}"
                ) from error
            bundled = ROOT / "gem-core"
            if binary is not None and binary.resolve() != bundled:
                raise ControllerError(
                    "Frozen context runtime requires its bundled native binary"
                )
            binary = bundled
        else:
            self.runtime_identity = None
        # A source application uses its canonical runtime, never a dated
        # recovery artifact. Frozen hosts already selected their bundled binary.
        # Explicit test/replay binaries remain caller-controlled.
        if binary is None:
            from anisguard.platform.runtime_resolver import resolve_runtime

            runtime = resolve_runtime(ROOT)
            if not runtime["available"]:
                raise ControllerError(
                    "Application native build unavailable; "
                    "refusing a target repository or historical recovery executable"
                )
            binary = Path(runtime["command"])
        self.binary = binary
        self.engine = engine
        self.capture_learning = capture_learning
        self.use_source_snapshot = use_source_snapshot
        self.lock = threading.RLock()

    def status(self) -> dict:
        if os.name != "posix":
            return {
                "route": "anisguard-experimental-controller",
                "repo_scope": str(self.repo),
                "state": "unavailable",
                "enabled": False,
                "native_available": False,
                "engine_started": False,
                "production_default_changed": False,
                "reason": "Experimental learning currently requires POSIX file locks",
            }
        from anisguard.controller.context_controller_config import MODULES

        presets = json.loads((ROOT / "context_controller_presets.json").read_text())
        engine_present = self.engine is not None
        native = getattr(self.engine, "native", None)
        native_health = (
            native.process_health
            if native is not None and hasattr(native, "process_health")
            else {
                "state": "not_started",
                "pid": None,
                "returncode": None,
                "failure": None,
            }
        )
        process_alive = native_health["state"] == "running"
        return {
            "route": "anisguard-experimental-controller",
            "repo_scope": str(self.repo),
            "state": (
                "running"
                if process_alive
                else "degraded"
                if engine_present
                else "ready_to_start"
                if self.binary.is_file()
                else "unavailable"
            ),
            "native_available": self.binary.is_file(),
            "engine_started": process_alive,
            "engine_instance_present": engine_present,
            "native_process_health": native_health,
            "production_default_changed": False,
            "module_choices": MODULES,
            "profiles": list(presets["profiles"]),
            "persistence": (
                "Lab learning is repository scoped; engine is process persistent"
            ),
        }

    def _engine_for_dispatch(self, operation: str, defer_native_readiness: bool):
        with self.lock:
            if self.engine is None:
                from anisguard.controller.context_controller_engine import (
                    ControllerEngine,
                )

                if not self.binary.is_file():
                    raise ControllerError(
                        "Experimental native build unavailable. "
                        "Start this Lab with its matching native build."
                    )
                self.engine = ControllerEngine(
                    self.repo,
                    self.binary,
                    enable_learning=True,
                    capture_learning=self.capture_learning,
                    **(
                        {"use_source_snapshot": self.use_source_snapshot}
                        if self.use_source_snapshot
                        else {}
                    ),
                    **(
                        {"defer_native_readiness": True}
                        if defer_native_readiness
                        and not self.capture_learning
                        and operation == "open"
                        else {}
                    ),
                )
            return self.engine

    def dispatch(self, message: dict, *, defer_native_readiness: bool = False) -> dict:
        if not isinstance(message, dict) or message.get("repo_scope") != str(self.repo):
            raise ControllerError("Exact Lab repository scope required")
        operation = message.get("op")
        if operation == "status":
            return self.status()
        if os.name != "posix":
            raise ControllerError(
                "Experimental learning currently requires POSIX file locks"
            )
        engine = self._engine_for_dispatch(operation, defer_native_readiness)
        # The engine owns request serialization and starts its deadline before
        # waiting. An outer service lock would hide queue time from that budget
        # and unnecessarily block independent configuration readback.
        # A transport failure closes NativeEvidence deliberately. Do not retry
        # that failed turn; recover a process closed by an earlier turn before
        # starting the next native request's deadline.
        native = getattr(engine, "native", None)
        recovery_total_ms = self._recover_native_before_dispatch(
            operation, engine, native
        )
        recovered = recovery_total_ms is not None
        try:
            result = engine.dispatch(message)
        except Exception as error:
            if operation == "open" and getattr(native, "startup_pending", False):
                self.close()
            if recovered:
                error.native_process_recovered_before_request = True
                startup = getattr(getattr(engine, "native", None), "startup_ms", None)
                if isinstance(startup, (int, float)):
                    error.native_recovery_startup_ms = float(startup)
                error.native_recovery_total_ms = recovery_total_ms
            raise
        if operation == "close" and getattr(native, "startup_pending", False):
            self.close()
        if recovered and isinstance(result, dict):
            result = {
                **result,
                "native_process_recovered_before_request": True,
                "native_recovery_startup_ms": float(engine.native.startup_ms),
                "native_recovery_total_ms": recovery_total_ms,
            }
        return result

    def _recover_native_before_dispatch(
        self, operation, engine, native
    ) -> float | None:
        if (
            operation in NATIVE_CONTROLLER_OPERATIONS
            and native is not None
            and hasattr(native, "process_alive")
            and not getattr(native, "startup_pending", False)
            and not native.process_alive
        ):
            recovery_started = time.perf_counter()
            try:
                engine.dispatch({"op": "refresh", "repo_scope": str(self.repo)})
                recovery_total_ms = (time.perf_counter() - recovery_started) * 1000
                return recovery_total_ms
            except Exception as recovery_error:
                recovery_total_ms = (time.perf_counter() - recovery_started) * 1000
                recovery_error.native_process_recovery_failed = True
                recovery_error.native_recovery_total_ms = recovery_total_ms
                raise recovery_error
        return None

    def close(self) -> None:
        with self.lock:
            if self.engine is not None:
                self.engine.close()
                self.engine = None


_shared_labs: dict[Path, LearningLab] = {}
_shared_lock = threading.Lock()
_MAX_SHARED_LABS = 4
_atexit_registered = False


def _close_all_shared_labs() -> None:
    with _shared_lock:
        labs = list(_shared_labs.values())
        _shared_labs.clear()
    for lab in labs:
        try:
            lab.close()
        except OSError:
            # silent-fallback-allow: process exit cleanup ignores already-closed handles
            pass


def shared_lab(repo: Path | str | None = None) -> LearningLab:
    global _atexit_registered
    target = ROOT if repo is None else Path(repo)
    with _shared_lock:
        if target in _shared_labs:
            lab = _shared_labs.pop(target)
            _shared_labs[target] = lab
            return lab
        lab = LearningLab(target)
        while len(_shared_labs) >= _MAX_SHARED_LABS:
            oldest = next(iter(_shared_labs))
            evicted = _shared_labs.pop(oldest)
            evicted.close()
        _shared_labs[target] = lab
        if not _atexit_registered:
            atexit.register(_close_all_shared_labs)
            _atexit_registered = True
        return lab


class _LabRequestHandler(http.server.BaseHTTPRequestHandler):
    def __init__(self, *args, lab: LearningLab, token: str, **kwargs):
        self.lab = lab
        self.token = token
        super().__init__(*args, **kwargs)

    def log_message(self, *_):
        pass

    def respond(self, value, status=200):
        body = json.dumps(value, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def local_authority(self):
        """Check the bound loopback origin before exposing its launch token."""
        port = self.server.server_port
        authorities = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if port == 80:
            authorities.update({"127.0.0.1", "localhost"})
        origins_allowed = {"http://" + value for value in authorities}
        hosts = self.headers.get_all("Host", [])
        origins = self.headers.get_all("Origin", [])
        valid = (
            len(hosts) == 1
            and hosts[0].lower() in authorities
            and len(origins) <= 1
            and (not origins or origins[0].lower() in origins_allowed)
        )
        if not valid:
            self.respond(
                {
                    "state": "refused",
                    "error": "Exact loopback request authority required",
                },
                403,
            )
        return valid

    def do_GET(self):
        if not self.local_authority():
            return
        path = urlparse(self.path).path
        if path == "/api/experimental-controller":
            self.respond({**self.lab.status(), "standalone": True})
            return
        allowed = {
            "/": "learning-lab.html",
            "/learning-lab.html": "learning-lab.html",
            "/learning-lab.js": "learning-lab.js",
            "/learning-lab.css": "learning-lab.css",
            "/theme-tokens.css": "theme-tokens.css",
        }
        name = allowed.get(path)
        if name is None:
            self.send_error(404)
            return
        content = (ROOT / "ui" / name).read_bytes()
        content_type = "text/html; charset=utf-8"
        if name.endswith(".html"):
            tag = f'<script>window.__ANISGUARD_TOKEN__="{self.token}";</script>'
            content = content.replace(b"</head>", tag.encode() + b"</head>")
        elif name.endswith(".js"):
            content_type = "text/javascript; charset=utf-8"
        else:
            content_type = "text/css; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_POST(self):
        if not self.local_authority():
            return
        if urlparse(self.path).path != "/api/experimental-controller":
            self.respond({"error": "Unknown experimental route"}, 404)
            return
        if self.headers.get("X-AnisGuard-Token") != self.token:
            self.respond({"error": "Exact per-launch token required"}, 403)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_BODY:
                raise ControllerError("Lab body exceeds bounded allowance")
            message = json.loads(self.rfile.read(size))
            self.respond(self.lab.dispatch(message))
        except (ValueError, OSError, RuntimeError, KeyError, TypeError) as error:
            self.respond({"state": "refused", "error": str(error)}, 400)


def make_server(lab: LearningLab, port: int = 8766):
    """Create an owned loopback server; never reuse or stop another listener."""
    handler = partial(_LabRequestHandler, lab=lab, token=secrets.token_hex(24))
    return http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--native", type=Path)
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args(argv)
    lab = LearningLab(args.repo, args.native)
    try:
        with make_server(lab, args.port) as server:
            print(
                json.dumps(
                    {**lab.status(), "url": f"http://127.0.0.1:{server.server_port}"}
                ),
                flush=True,
            )
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        lab.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
