"""Heartbeat daemon: one heartbeat every FACTORY_REPORT_INTERVAL_S, outside the agent loop.

Start:  python factory/floor/monitor.py         (run-factory.ps1 does this)
Stop:   python factory/core/cli.py board stop
It keeps running across agent restarts so the board never shows STALLED.
"""

from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from floor import board, config  # noqa: E402

PID_FILE = "heartbeat.pid"
STOP_FILE = "heartbeat.stop"


def pid_path() -> str:
    return os.path.join(config.STATE_DIR, PID_FILE)


def stop_path() -> str:
    return os.path.join(config.STATE_DIR, STOP_FILE)


def is_running() -> bool:
    """True if a daemon wrote its pid and that process is alive."""
    try:
        with open(pid_path(), encoding="utf-8") as fh:
            pid = int(fh.read().strip())
    except (OSError, ValueError):
        return False
    if os.name == "nt":
        import subprocess  # noqa: PLC0415

        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True,
                             text=True, check=False).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def main_reporter_active(max_age_s: float = 90) -> bool:
    """True when the build run's own heartbeat is live and reaching the board."""
    import glob
    import json
    now = time.time()
    for path in glob.glob(os.path.join(config.STATE_DIR, "heartbeat-*.json")):
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        beat = (data.get("last") or {}).get("heartbeat") or {}
        if now - float(data.get("tick") or 0) < max_age_s and beat.get("sent"):
            return True
    return False


def run_forever() -> None:
    os.makedirs(config.STATE_DIR, exist_ok=True)
    try:
        os.remove(stop_path())
    except OSError:
        pass
    with open(pid_path(), "w", encoding="utf-8") as fh:
        fh.write(str(os.getpid()))
    while not os.path.exists(stop_path()):
        cfg = config.load()  # re-read .env each beat
        try:
            if main_reporter_active():  # avoid a second heartbeat on the board
                print(f"[heartbeat] {time.strftime('%H:%M:%S')} skipped: build reporter is live",
                      flush=True)
                time.sleep(max(10, cfg.int("FACTORY_REPORT_INTERVAL_S")))
                continue
            ok, answer = board.heartbeat(cfg)
            print(f"[heartbeat] {time.strftime('%H:%M:%S')} {'OK' if ok else 'FAIL'} {answer[:120]}",
                  flush=True)
        except Exception as exc:  # the timer must never die
            print(f"[heartbeat] error {exc}", flush=True)
        interval = max(10, cfg.int("FACTORY_REPORT_INTERVAL_S"))
        for _ in range(interval):
            if os.path.exists(stop_path()):
                break
            time.sleep(1)
    try:
        os.remove(pid_path())
    except OSError:
        pass


if __name__ == "__main__":
    run_forever()
