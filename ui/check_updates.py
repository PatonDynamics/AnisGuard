#!/usr/bin/env python3
import json
import os
import secrets
import stat
import sys


def get_home_dir():
    configured = os.environ.get("ANISGUARD_USER_HOME")
    return os.path.abspath(os.path.expanduser(configured or "~"))


def _write_status(status_path, status):
    status_dir = os.path.dirname(status_path)
    try:
        destination = os.lstat(status_path)
    except FileNotFoundError:
        destination = None

    if destination is not None and not stat.S_ISREG(destination.st_mode):
        raise OSError(
            f"Refusing to replace non-regular update status file: {status_path}"
        )

    staged_path = None
    fd = None
    for _ in range(100):
        staged_path = os.path.join(
            status_dir, f".update_status.{secrets.token_hex(12)}.tmp"
        )
        try:
            fd = os.open(
                staged_path,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o666,
            )
            break
        except FileExistsError:
            continue
    else:
        raise FileExistsError("Could not allocate a unique update status staging file")

    try:
        if destination is not None:
            mode = stat.S_IMODE(destination.st_mode)
            if hasattr(os, "fchmod"):
                os.fchmod(fd, mode)
            else:
                os.chmod(staged_path, mode)

        with os.fdopen(fd, "w", encoding="utf-8") as f:
            fd = None
            json.dump(status, f, indent=4)
            f.flush()
            os.fsync(f.fileno())

        os.replace(staged_path, status_path)
        staged_path = None
    finally:
        if fd is not None:
            os.close(fd)
        if staged_path is not None:
            try:
                os.unlink(staged_path)
            except FileNotFoundError:
                pass


def check_updates():
    status = {"status": "up_to_date", "warnings": [], "last_checked": ""}

    # NOTE: This used to also ping an unverified third-party Cloud Run URL
    # ("auto-updater manifest") on every launch. That endpoint was never
    # referenced anywhere else in this project (no docs, no memory logs) and
    # had no confirmed legitimate owner, so it was removed outright rather
    # than merely gated - a privacy-shield tool should never ship a hardcoded
    # call to an unverified remote endpoint, opt-in or not. If a real update
    # channel is needed later, point it at this project's own GitHub Releases
    # API (github.com/<org>/<repo>/releases/latest) instead.

    # Check local config for deprecations (e.g., Gemini 2.0 retired config settings)
    # This part is 100% local - no network involved, safe to run unconditionally.
    home = get_home_dir()
    config_path = os.path.join(home, ".gemini", "config", "config.json")
    mcp_path = os.path.join(home, ".gemini", "config", "mcp_config.json")

    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                cfg = json.loads(f.read())
                # If using outdated settings or keys
                user_settings = cfg.get("userSettings", {})
                if user_settings.get("useAiCredits") is False:
                    status["warnings"].append(
                        "AI Credits are currently disabled in config.json. "
                        "Paid models may fail to load."
                    )
                    status["status"] = "warning"
        except (OSError, json.JSONDecodeError) as exc:
            status["warnings"].append(f"Could not parse config.json: {exc}")
            status["status"] = "warning"

    if os.path.exists(mcp_path):
        try:
            with open(mcp_path, "r", encoding="utf-8") as f:
                mcp = json.loads(f.read())
                # Check for deprecated blender-mcp configurations
                mcp_servers = mcp.get("mcpServers", {})
                if "blender" in mcp_servers:
                    cmd = mcp_servers["blender"].get("command", "")
                    if ".venv-blender-mcp" not in cmd and "blender-mcp" in cmd:
                        status["warnings"].append(
                            "Legacy Blender MCP path detected. Recommended to "
                            "upgrade to standard .venv version."
                        )
                        status["status"] = "warning"
        except (OSError, json.JSONDecodeError) as exc:
            status["warnings"].append(f"Could not parse mcp_config.json: {exc}")
            status["status"] = "warning"

    status_dir = os.path.abspath(
        os.environ.get("ANISGUARD_STATE_DIR", os.path.join(home, ".anisguard"))
    )
    os.makedirs(status_dir, exist_ok=True)
    status_path = os.path.join(status_dir, "update_status.json")

    try:
        _write_status(status_path, status)
        print(f"Update check complete. Status written to: {status_path}")
    except Exception as e:
        print(f"Error writing update status: {e}", file=sys.stderr)


if __name__ == "__main__":
    check_updates()
