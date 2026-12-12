"""Builds Factory Floor messages from real factory state, and sends them.

Every field is derived from the state DB / workspace, never from what a
model says:
  stage               project.current_phase (one of PHASES)
  status              projects.run_status, downgraded to `blocked` when nothing
                      has happened for `inactivity_blocked_minutes` and no
                      supervisor is alive
  now                 projects.current_activity (set by every CLI action)
  progress            tasks complete/total (phases completed/12 before planning)
  tests               latest unit + e2e run totals
  agents_active       orchestrator (1 while a supervisor iteration runs)
                      + tasks in_progress + tasks awaiting review
  human_interventions COUNT(interventions)
  links               GitHub repo of the project + configured deploy URL
  usage               running totals since run start (observability.usage)
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from core.lifecycle import PHASES
from observability import usage as usage_mod
from observability.floor import FloorClient


def _parse_ts(ts: Optional[str]) -> Optional[float]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts).timestamp()
    except ValueError:
        return None


# ---------------------------------------------------------------- supervisor lease

def lease_path(state_dir: str, project_id: str) -> str:
    return os.path.join(state_dir, f"supervisor-{project_id}.json")


def write_lease(state_dir: str, project_id: str, iterating: bool) -> None:
    try:
        with open(lease_path(state_dir, project_id), "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "ts": time.time(), "iterating": iterating}, f)
    except OSError:
        pass


def read_lease(state_dir: str, project_id: str, max_age: float = 180) -> Optional[Dict[str, Any]]:
    try:
        d = json.load(open(lease_path(state_dir, project_id), encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if time.time() - float(d.get("ts", 0)) > max_age:
        return None
    return d


def clear_lease(state_dir: str, project_id: str) -> None:
    try:
        os.remove(lease_path(state_dir, project_id))
    except OSError:
        pass


# ---------------------------------------------------------------- payload

def compute_usage(state, project_id: str, factory_root: str,
                  live: Optional[Dict[str, Dict[str, float]]] = None) -> Optional[Dict[str, Any]]:
    p = state.get_project(project_id) or {}
    stream = usage_mod.normalize(json.loads(p.get("usage_stream") or "{}"))
    if stream:
        # Exact and per-project: every session the supervisor ran for THIS project. `opencode
        # stats` is directory-wide (other projects' and people's sessions leak in), so it is
        # only a fallback for runs without a supervisor stream.
        merged = stream
    else:
        baseline = json.loads(p.get("usage_baseline") or "{}")
        current = live if live is not None else usage_mod.read_opencode_stats(factory_root)
        merged = usage_mod.normalize(usage_mod.delta(current, baseline)
                                     if current is not None and baseline is not None else {})
    # Running totals never decrease (guide). usage_last only ever held stream-or-stats values
    # under the same normalized names, so merging keeps totals monotonic.
    last = json.loads(p.get("usage_last_v2") or "{}")
    merged = usage_mod.merge_max(merged, last)
    try:
        state.conn.execute("UPDATE projects SET usage_last_v2 = ? WHERE project_id = ?",
                           (json.dumps(merged), project_id))
        state.conn.commit()
    except Exception:  # noqa: BLE001
        pass
    return usage_mod.to_floor(merged)


def build_heartbeat(state, project_id: str, cfg: Dict[str, Any], *, state_dir: str,
                    factory_root: str, include_usage: bool = True,
                    live_usage: Optional[Dict[str, Dict[str, float]]] = None) -> Dict[str, Any]:
    p = state.get_project(project_id)
    if not p:
        return {"type": "heartbeat"}
    tasks = state.list_tasks(project_id)
    stage = p.get("current_phase") or "intake"
    status = p.get("run_status") or "working"
    if p.get("status") == "delivered":
        status = "done"
    now_text = p.get("current_activity") or f"{stage}"
    lease = read_lease(state_dir, project_id)
    last = _parse_ts(p.get("last_activity_at"))
    idle_min = cfg["reporting"].get("inactivity_blocked_minutes", 20)
    if status == "working" and not lease and last and time.time() - last > idle_min * 60:
        status = "blocked"
        now_text = f"No factory activity for {int((time.time() - last) / 60)} min - run `cli.py run --resume`"
    if tasks:
        built = [t for t in tasks if t["status"] != "deferred"]
        progress = {"done": sum(1 for t in built if t["status"] == "complete"), "total": len(built)}
    else:
        phases = {r["phase"]: r["status"] for r in state.conn.execute(
            "SELECT phase, status FROM phases WHERE project_id = ?", (project_id,))}
        progress = {"done": sum(1 for ph in PHASES if phases.get(ph) == "completed"), "total": len(PHASES)}
    passed = failed = 0
    for kind in ("unit", "e2e"):
        r = state.latest_test_result(project_id, kind)
        if r:
            passed += int(r["passed"] or 0)
            failed += int(r["failed"] or 0)
    agents = (1 if lease and lease.get("iterating") else 0) + sum(
        1 for t in tasks if t["status"] in ("in_progress", "implemented"))
    links: Dict[str, str] = {}
    repo = p.get("repo_url") or (cfg.get("links") or {}).get("repo")
    if repo:
        links["repo"] = repo
    deploy = (cfg.get("links") or {}).get("deploy")
    if deploy:
        links["deploy"] = deploy
    hb: Dict[str, Any] = {
        "type": "heartbeat", "stage": stage, "status": status, "now": now_text,
        "progress": progress, "tests": {"passed": passed, "failed": failed},
        "agents_active": agents, "human_interventions": state.count_interventions(project_id),
    }
    if links:
        hb["links"] = links
    if include_usage:
        u = compute_usage(state, project_id, factory_root, live_usage)
        if u:
            hb["usage"] = u
    return hb


# ---------------------------------------------------------------- facade

class FloorReporter:
    """High-level reporting used by the CLI, supervisor and heartbeat."""

    def __init__(self, state, cfg: Dict[str, Any], state_dir: str, factory_root: str,
                 client: Optional[FloorClient] = None):
        self.state = state
        self.cfg = cfg
        self.state_dir = state_dir
        self.factory_root = factory_root
        rep = cfg["reporting"]
        self.enabled = bool(rep.get("enabled", True))
        self.client = client or FloorClient(
            os.environ.get(rep.get("url_env", "FACTORY_FLOOR_URL")),
            os.environ.get(rep.get("token_env", "FACTORY_FLOOR_TOKEN")),
            stages=list(PHASES), state_dir=state_dir,
            timeout=float(rep.get("timeout_seconds", 5)),
            max_per_minute=int(rep.get("max_messages_per_minute", 25)))

    def _done_sent(self, project_id: str) -> bool:
        p = self.state.get_project(project_id) or {}
        return bool(p.get("floor_done_sent"))

    def _send(self, project_id: Optional[str], ev: Dict[str, Any]) -> Dict[str, Any]:
        if not self.enabled:
            return {"sent": False, "skipped": "reporting disabled in config"}
        if project_id and self._done_sent(project_id) and ev.get("type") != "done":
            return {"sent": False, "skipped": "done already sent; no further updates"}
        return self.client.send(ev)

    def pipeline(self, project_id: str) -> Dict[str, Any]:
        p = self.state.get_project(project_id) or {}
        res = self._send(project_id, {"type": "pipeline", "stages": list(PHASES),
                                      "stage": p.get("current_phase") or PHASES[0]})
        if res.get("sent"):
            self.state.conn.execute(
                "UPDATE projects SET floor_pipeline_sent = 1, floor_endpoint = ? WHERE project_id = ?",
                (self.client.url, project_id))
            self.state.conn.commit()
        return res

    def endpoint_changed(self, project_id: str) -> bool:
        """True when the pipeline went to a different Floor endpoint than the one configured now
        (e.g. a local mock, then the organisers' server): the new server must get `pipeline` first."""
        p = self.state.get_project(project_id) or {}
        return bool(self.client.url and p.get("floor_pipeline_sent")
                    and (p.get("floor_endpoint") or "") != self.client.url)

    def stage_change(self, project_id: str) -> Dict[str, Any]:
        p = self.state.get_project(project_id) or {}
        ev = {"type": "stage_change", "stage": p.get("current_phase"),
              "status": "working" if p.get("run_status") in (None, "working") else p.get("run_status"),
              "now": p.get("current_activity")}
        return self._send(project_id, ev)

    def heartbeat(self, project_id: str, include_usage: bool = True) -> Dict[str, Any]:
        hb = build_heartbeat(self.state, project_id, self.cfg, state_dir=self.state_dir,
                             factory_root=self.factory_root, include_usage=include_usage)
        return self._send(project_id, hb)

    def status_event(self, project_id: str) -> Dict[str, Any]:
        """Immediate update when status changes (guide: send straight away)."""
        hb = build_heartbeat(self.state, project_id, self.cfg, state_dir=self.state_dir,
                             factory_root=self.factory_root, include_usage=False)
        return self._send(project_id, hb)

    def artifact(self, project_id: str, message: str) -> Dict[str, Any]:
        return self._send(project_id, {"type": "artifact", "message": message})

    def intervention(self, project_id: str, message: str) -> Dict[str, Any]:
        n = self.state.count_interventions(project_id)
        return self._send(project_id, {"type": "human_intervention", "message": message,
                                       "status": "waiting_on_human", "human_interventions": n})

    def done(self, project_id: str, message: str) -> Dict[str, Any]:
        if self._done_sent(project_id):
            return {"sent": False, "skipped": "done already sent"}
        p = self.state.get_project(project_id) or {}
        hb = build_heartbeat(self.state, project_id, self.cfg, state_dir=self.state_dir,
                             factory_root=self.factory_root, include_usage=True)
        ev = {"type": "done", "status": "done", "message": message,
              "stage": p.get("current_phase"), "progress": hb.get("progress"),
              "tests": hb.get("tests"), "human_interventions": hb.get("human_interventions"),
              "links": hb.get("links"), "usage": hb.get("usage"), "agents_active": 0}
        res = self._send(project_id, ev)
        # Mark as sent even when reporting is unconfigured, so the run is
        # finished from the factory's point of view; the outbox keeps the record.
        if res.get("sent") or not self.client.enabled or not self.enabled:
            self.state.conn.execute("UPDATE projects SET floor_done_sent = 1 WHERE project_id = ?",
                                    (project_id,))
            self.state.conn.commit()
        return res
