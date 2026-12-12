"""Start / stop / check the application under test.

Replaces ad-hoc "kill python, restart uvicorn, sleep" loops: picks a free port,
starts the app detached with its output in a log file, waits until the
health URL answers, and stops the whole process tree afterwards.

Config comes from the project's factory.json:
  {"app": {"start": "{python} -m uvicorn app.main:app --port {port}",
           "health": "/api/health", "url": "/"}}

Placeholders: {port}, {python} (the project's .venv python if present).

CLI:  python factory/tools/app_runner.py start|stop|status <workspace>
"""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

STATE_FILE = os.path.join(".factory", "app.json")


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def venv_python(ws: str) -> str:
    for cand in (os.path.join(ws, ".venv", "Scripts", "python.exe"),
                 os.path.join(ws, ".venv", "bin", "python")):
        if os.path.isfile(cand):
            return cand
    return sys.executable


def _state_path(ws: str) -> str:
    return os.path.join(ws, STATE_FILE)


def _load_state(ws: str) -> Optional[Dict[str, Any]]:
    try:
        with open(_state_path(ws), "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def _http_ok(url: str, timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:  # noqa: S310 (local URL)
            return 200 <= r.status < 500
    except urllib.error.HTTPError as e:
        return 200 <= e.code < 500
    except Exception:  # noqa: BLE001
        return False


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                             capture_output=True, text=True)
        return str(pid) in (out.stdout or "")
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def start(ws: str, app_cfg: Dict[str, Any], timeout: float = 90.0) -> Dict[str, Any]:
    """Start the app; returns {"ok", "base_url", "pid", "log", "error"}."""
    stop(ws)  # never leave a stale instance holding a port
    port = free_port()
    cmd = str(app_cfg["start"]).replace("{port}", str(port)).replace(
        "{python}", f'"{venv_python(ws)}"')
    base_url = f"http://127.0.0.1:{port}"
    health = base_url + "/" + str(app_cfg.get("health", "/")).lstrip("/")
    os.makedirs(os.path.join(ws, ".factory"), exist_ok=True)
    os.makedirs(os.path.join(ws, ".factory", "logs"), exist_ok=True)
    log_path = os.path.join(ws, ".factory", "logs", "app.log")
    log = open(log_path, "a", encoding="utf-8")
    log.write(f"\n=== start {time.strftime('%Y-%m-%d %H:%M:%S')} :: {cmd}\n")
    log.flush()
    env = dict(os.environ, PORT=str(port), APP_PORT=str(port), PYTHONUNBUFFERED="1")
    kwargs: Dict[str, Any] = {}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(cmd, cwd=ws, shell=True, stdout=log, stderr=subprocess.STDOUT,
                            env=env, **kwargs)
    state = {"pid": proc.pid, "port": port, "base_url": base_url, "health": health,
             "log": log_path, "cmd": cmd, "started_at": time.time()}
    with open(_state_path(ws), "w", encoding="utf-8") as f:
        json.dump(state, f)
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            return {"ok": False, "error": f"app exited with code {proc.returncode}; see {log_path}",
                    **state}
        # Dev servers (e.g. Vite) may bind 'localhost' only, which Windows can resolve to IPv6
        # (::1): the app is up but 127.0.0.1 is refused (found live). Try both hosts and use the
        # one that answers as the base URL for the tests and the crawl.
        for host in ("127.0.0.1", "localhost"):
            url = health.replace("127.0.0.1", host, 1)
            if _http_ok(url):
                if host != "127.0.0.1":
                    state["base_url"] = state["base_url"].replace("127.0.0.1", host, 1)
                    state["health"] = url
                    with open(_state_path(ws), "w", encoding="utf-8") as f:
                        json.dump(state, f)
                return {"ok": True, **state}
        time.sleep(0.5)
    stop(ws)
    return {"ok": False, "error": f"health check {health} did not answer within {timeout:.0f}s; "
                                  f"see {log_path}", **state}


def stop(ws: str) -> bool:
    st = _load_state(ws)
    if not st:
        return False
    pid = st.get("pid")
    if pid:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)],
                           capture_output=True, text=True)
        else:
            try:
                os.killpg(os.getpgid(pid), signal.SIGTERM)
            except OSError:
                pass
    try:
        os.remove(_state_path(ws))
    except OSError:
        pass
    return True


def status(ws: str) -> Dict[str, Any]:
    st = _load_state(ws)
    if not st:
        return {"running": False}
    alive = _pid_alive(st["pid"])
    return {"running": alive and _http_ok(st["health"]), "pid_alive": alive, **st}


def _main(argv) -> int:
    if len(argv) < 3 or argv[1] not in ("start", "stop", "status"):
        print(__doc__)
        return 2
    ws = os.path.abspath(argv[2])
    if argv[1] == "start":
        with open(os.path.join(ws, "factory.json"), "r", encoding="utf-8") as f:
            cfg = json.load(f)
        res = start(ws, cfg["app"])
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1
    if argv[1] == "stop":
        print("stopped" if stop(ws) else "not running")
        return 0
    print(json.dumps(status(ws), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv))
