"""Thread-safe bounded live presence heartbeat registry for AnisGuard console clients."""

from __future__ import annotations

import threading
import time

_PRESENCE_LOCK = threading.RLock()
_PRESENCE_SESSIONS: dict[str, dict] = {}
PRESENCE_LEASE_SECONDS = 45.0
MAX_TRACKED_SESSIONS = 32


def update_presence(params: dict) -> dict:
    if not isinstance(params, dict):
        params = {}
    with _PRESENCE_LOCK:
        now = time.time()
        session_id = str(params.get("session_id") or "default")[:64]
        action = str(params.get("action", "ping"))

        if action == "closing":
            if session_id in _PRESENCE_SESSIONS:
                _PRESENCE_SESSIONS[session_id].update(
                    {
                        "is_active": False,
                        "state": "offline",
                        "focused": False,
                        "last_seen": now,
                    }
                )
            else:
                _PRESENCE_SESSIONS[session_id] = {
                    "is_active": False,
                    "state": "offline",
                    "focused": False,
                    "client": str(params.get("client", "browser")),
                    "last_seen": now,
                    "repo_scope": params.get("repo_scope"),
                }
        else:
            state = str(params.get("state", "active"))
            if state not in ("active", "idle", "background"):
                state = "active"
            focused = bool(params.get("focused", True))
            client = str(params.get("client", "browser"))
            repo = params.get("repo_scope")
            existing = _PRESENCE_SESSIONS.get(session_id, {})
            _PRESENCE_SESSIONS[session_id] = {
                "is_active": state == "active",
                "state": state,
                "focused": focused,
                "client": client,
                "last_seen": now,
                "repo_scope": repo or existing.get("repo_scope"),
            }

        # Bounded cleanup: prune sessions older than 2x lease
        if len(_PRESENCE_SESSIONS) > MAX_TRACKED_SESSIONS:
            stale_cutoff = now - (PRESENCE_LEASE_SECONDS * 2)
            expired_keys = [
                k
                for k, v in _PRESENCE_SESSIONS.items()
                if v.get("last_seen", 0) < stale_cutoff
            ]
            for k in expired_keys:
                _PRESENCE_SESSIONS.pop(k, None)
            if len(_PRESENCE_SESSIONS) > MAX_TRACKED_SESSIONS:
                sorted_items = sorted(
                    _PRESENCE_SESSIONS.items(),
                    key=lambda item: item[1].get("last_seen", 0),
                    reverse=True,
                )
                _PRESENCE_SESSIONS.clear()
                _PRESENCE_SESSIONS.update(sorted_items[:MAX_TRACKED_SESSIONS])

        return get_presence(now=now)


def get_presence(now: float | None = None) -> dict:
    if now is None:
        now = time.time()
    with _PRESENCE_LOCK:
        active_sessions = []
        for sid, sess in _PRESENCE_SESSIONS.items():
            last = sess.get("last_seen", 0.0)
            elapsed = now - last if last > 0 else 999999.0
            if sess.get("state") != "offline" and elapsed <= PRESENCE_LEASE_SECONDS:
                active_sessions.append((sid, sess, elapsed))

        if not active_sessions:
            most_recent_last_seen = max(
                (s.get("last_seen", 0.0) for s in _PRESENCE_SESSIONS.values()),
                default=0.0,
            )
            elapsed = (
                now - most_recent_last_seen if most_recent_last_seen > 0 else 999999.0
            )
            most_recent_repo = None
            if _PRESENCE_SESSIONS:
                latest_sess = max(
                    _PRESENCE_SESSIONS.values(),
                    key=lambda s: s.get("last_seen", 0.0),
                )
                most_recent_repo = latest_sess.get("repo_scope")

            return {
                "is_active": False,
                "is_online": False,
                "state": "offline",
                "focused": False,
                "client": "none",
                "seconds_since_heartbeat": (
                    round(elapsed, 2) if most_recent_last_seen > 0 else None
                ),
                "lease_seconds_remaining": 0.0,
                "repo_scope": most_recent_repo,
                "active_sessions_count": 0,
            }

        is_any_active = any(s.get("state") == "active" for _, s, _ in active_sessions)
        is_any_idle = any(s.get("state") == "idle" for _, s, _ in active_sessions)
        is_any_focused = any(s.get("focused") for _, s, _ in active_sessions)
        is_any_desktop = any(
            s.get("client") == "desktop" for _, s, _ in active_sessions
        )

        if is_any_active:
            aggregate_state = "active"
        elif is_any_idle:
            aggregate_state = "idle"
        else:
            aggregate_state = "background"

        min_elapsed = min(el for _, _, el in active_sessions)
        latest_active = max(
            active_sessions, key=lambda item: item[1].get("last_seen", 0.0)
        )
        repo_scope = latest_active[1].get("repo_scope")

        return {
            "is_active": is_any_active,
            "is_online": True,
            "state": aggregate_state,
            "focused": is_any_focused,
            "client": "desktop" if is_any_desktop else "browser",
            "seconds_since_heartbeat": round(min_elapsed, 2),
            "lease_seconds_remaining": max(
                0.0, round(PRESENCE_LEASE_SECONDS - min_elapsed, 2)
            ),
            "repo_scope": repo_scope,
            "active_sessions_count": len(active_sessions),
        }
