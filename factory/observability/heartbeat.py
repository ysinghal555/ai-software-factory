"""60-second Factory Floor heartbeat sidecar.

Runs as a detached process OUTSIDE the agent loop (reporting guide: "run the
heartbeat on a timer, separate from the agent loop"), so the board keeps
updating while a model is thinking or a long test runs. All values come from
the state DB and OpenCode stats via FloorReporter; nothing is invented.

  python factory/observability/heartbeat.py --project <id> [--once] [--interval N]
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from typing import Any, Dict, Optional

_HERE = os.path.dirname(os.path.abspath(__file__))
if os.path.dirname(_HERE) not in sys.path:
    sys.path.insert(0, os.path.dirname(_HERE))

from core import config as fconfig  # noqa: E402
from core.state import FactoryState  # noqa: E402
from observability.audit import AuditLog  # noqa: E402
from observability.floor_reporter import FloorReporter  # noqa: E402


def _pid_file(project_id: str) -> str:
    return os.path.join(fconfig.state_dir(), f"heartbeat-{project_id}.json")


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True)
        return str(pid) in r.stdout
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def is_running(project_id: str, interval: int = 60) -> bool:
    try:
        with open(_pid_file(project_id), encoding="utf-8") as f:
            info = json.load(f)
    except (OSError, json.JSONDecodeError):
        return False
    if info.get("stopped"):
        return False
    # A recent tick is not enough: a killed sidecar leaves a fresh-looking file behind, and
    # trusting it would leave the board silent (STALLED). The process must exist too.
    if info.get("pid") and not pid_alive(int(info["pid"])):
        return False
    return time.time() - float(info.get("tick", 0)) < 3 * interval + 10


def ensure_running(project_id: str, interval: Optional[int] = None) -> bool:
    """Start the detached heartbeat for a project unless one is alive. Never raises."""
    try:
        cfg = fconfig.load_config()
        interval = interval or int(cfg["reporting"].get("interval_seconds", 60))
        if is_running(project_id, interval):
            return False
        kw: Dict[str, Any] = {}
        if os.name == "nt":
            kw["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        else:
            kw["start_new_session"] = True
        os.makedirs(fconfig.state_dir(), exist_ok=True)
        log = open(os.path.join(fconfig.state_dir(), f"heartbeat-{project_id}.log"), "a", encoding="utf-8")
        proc = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--project", project_id,
                          "--interval", str(interval)],
                         stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         close_fds=True, env=os.environ.copy(), **kw)
        # Mark as starting so a second call within the first tick does not double-start.
        with open(_pid_file(project_id), "w", encoding="utf-8") as f:
            json.dump({"tick": time.time(), "starting": True, "pid": proc.pid}, f)
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[heartbeat] could not start sidecar: {e}", file=sys.stderr)
        return False


def stop(project_id: str) -> None:
    try:
        with open(_pid_file(project_id), "w", encoding="utf-8") as f:
            json.dump({"tick": 0, "stopped": True}, f)
    except OSError:
        pass


def tick(state: FactoryState, reporter: FloorReporter, project_id: str) -> Dict[str, Any]:
    """One beat: pipeline if never sent; heartbeat; retry `done` if delivered but unsent."""
    p = state.get_project(project_id)
    if not p:
        return {"exit": True, "reason": "project not found"}
    out: Dict[str, Any] = {}
    if reporter.endpoint_changed(project_id):
        # New Floor server: its record of this team starts empty, so announce the stages again.
        state.conn.execute("UPDATE projects SET floor_pipeline_sent = 0, floor_done_sent = 0 "
                           "WHERE project_id = ?", (project_id,))
        state.conn.commit()
        p = state.get_project(project_id)
    if not p.get("floor_pipeline_sent") and not p.get("floor_done_sent"):
        out["pipeline"] = reporter.pipeline(project_id)
    if p.get("status") == "delivered":
        if not p.get("floor_done_sent"):
            out["done"] = reporter.done(project_id, p.get("current_activity") or "delivered")
        out["exit"] = bool(state.get_project(project_id).get("floor_done_sent"))
        return out
    out["heartbeat"] = reporter.heartbeat(project_id)
    return out


def run(project_id: str, interval: int = 60, once: bool = False) -> int:
    stopped_by_file = False
    while True:
        t0 = time.time()
        try:
            cfg = fconfig.load_config()
            state = FactoryState(fconfig.db_path())
            try:
                reporter = FloorReporter(state, cfg, fconfig.state_dir(), fconfig.factory_root())
                res = tick(state, reporter, project_id)
                audit = AuditLog(os.path.join(fconfig.state_dir(), "audit.jsonl"),
                                 lambda pid: (state.get_project(pid) or {}).get("workspace_path"))
                audit.log("heartbeat", "tick", project_id,
                          result={k: (v.get("sent"), v.get("status"), v.get("error") or v.get("skipped"))
                                  if isinstance(v, dict) else v for k, v in res.items()})
            finally:
                state.close()
        except Exception as e:  # noqa: BLE001 - never die on a bad tick
            res = {"error": str(e)[:300]}
            print(f"[heartbeat] tick error: {e}", file=sys.stderr)
        try:
            with open(_pid_file(project_id), encoding="utf-8") as f:
                stopped_by_file = bool(json.load(f).get("stopped"))
        except (OSError, json.JSONDecodeError):
            stopped_by_file = False
        if stopped_by_file:
            return 0
        try:
            with open(_pid_file(project_id), "w", encoding="utf-8") as f:
                json.dump({"pid": os.getpid(), "tick": time.time(), "last": res}, f, default=str)
        except OSError:
            pass
        print(f"[heartbeat] {time.strftime('%H:%M:%S')} {json.dumps(res, default=str)[:400]}", flush=True)
        if once or res.get("exit"):
            return 0
        time.sleep(max(1.0, interval - (time.time() - t0)))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--interval", type=int, default=None)
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args(argv)
    interval = a.interval or int(fconfig.load_config()["reporting"].get("interval_seconds", 60))
    return run(a.project, interval, a.once)


if __name__ == "__main__":
    raise SystemExit(main())
