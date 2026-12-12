"""Observability & reporting.

Maintains a structured local event log (JSONL + SQLite) and a pluggable
remote reporting adapter. Reporting never blocks development when the remote
endpoint is unavailable: events are persisted locally, retried with bounded
exponential backoff, and tracked as locally-recorded vs remotely-acknowledged.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from typing import Any, Dict, List, Optional

from core.state import FactoryState  # noqa: E402


class Reporter:
    def __init__(self, state: FactoryState, event_log_path: str):
        self.state = state
        self.event_log_path = event_log_path
        os.makedirs(os.path.dirname(event_log_path), exist_ok=True)
        self.enabled = False
        self.url: Optional[str] = None
        self.token: Optional[str] = None
        self.interval_seconds = 60

    # ---- configuration ----

    def configure(self, enabled: bool = False, url: Optional[str] = None,
                  token: Optional[str] = None, interval_seconds: int = 60) -> None:
        self.enabled = enabled
        self.url = url
        self.token = token  # NEVER logged
        self.interval_seconds = interval_seconds

    # ---- event recording ----

    def record(self, project_id: Optional[str], event_type: str,
               data: Optional[Dict[str, Any]] = None,
               immediate: bool = False) -> str:
        eid = self.state.record_event(project_id, event_type, data, event_id=f"evt_{uuid.uuid4().hex[:12]}")
        # Append to local JSONL log.
        entry = {
            "event_id": eid, "project_id": project_id,
            "timestamp": data.get("timestamp") if isinstance(data, dict) else None,
            "type": event_type, "data": data or {},
            "acknowledged": False,
        }
        # fill timestamp if missing
        from datetime import datetime, timezone
        if not entry["timestamp"]:
            entry["timestamp"] = datetime.now(timezone.utc).isoformat()
        with open(self.event_log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
        if immediate and self.enabled:
            self._attempt_delivery(eid, entry)
        return eid

    def mark_acknowledged(self, event_id: str) -> None:
        # Best-effort: mark in SQLite as acknowledged.
        try:
            self.state.conn.execute(
                "UPDATE events SET acknowledged = 1 WHERE event_id = ?", (event_id,)
            )
            self.state.conn.commit()
        except Exception:
            pass

    # ---- remote delivery (plugs into organizer endpoint when provided) ----

    def _attempt_delivery(self, event_id: str, entry: Dict[str, Any]) -> bool:
        if not self.enabled or not self.url:
            return False
        try:
            import urllib.request
            payload = json.dumps(entry).encode("utf-8")
            req = urllib.request.Request(
                self.url, data=payload,
                headers={"Content-Type": "application/json",
                         "Authorization": f"Bearer {self.token}" if self.token else ""},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                if 200 <= resp.status < 300:
                    self.mark_acknowledged(event_id)
                    return True
        except Exception:  # noqa: BLE001
            # Reporting must not block development; retry later via backoff.
            pass
        return False

    def flush_pending(self) -> int:
        """Retry unacknowledged events with bounded exponential backoff."""
        sent = 0
        for ev in self.state.list_events(limit=500):
            if ev.get("acknowledged"):
                continue
            entry = {
                "event_id": ev["event_id"], "project_id": ev["project_id"],
                "timestamp": ev["timestamp"], "type": ev["type"],
                "data": json.loads(ev["data"] or "{}"),
                "acknowledged": False,
            }
            if self._attempt_delivery(ev["event_id"], entry):
                sent += 1
            time.sleep(min(2 ** (sent % 5), 30))  # bounded backoff
        return sent

    def generate_report(self, project_id: Optional[str] = None) -> Dict[str, Any]:
        projects = self.state.list_projects()
        target = project_id or (projects[0]["project_id"] if projects else None)
        if not target:
            return {"error": "no project"}
        p = self.state.get_project(target)
        tasks = self.state.list_tasks(target)
        events = self.state.list_events(target, limit=50)
        return {
            "project_id": target,
            "run_id": target,
            "name": p["name"],
            "status": p["status"],
            "current_phase": p["current_phase"],
            "problem_statement": p["problem_statement"],
            "task_counts": {
                "total": len(tasks),
                "complete": sum(1 for t in tasks if t["status"] == "complete"),
                "failed": sum(1 for t in tasks if t["status"] == "failed"),
                "pending": sum(1 for t in tasks if t["status"] == "pending"),
            },
            "recent_events": events,
            "reporting_enabled": self.enabled,
            "token_usage": "NOT_AVAILABLE",  # evidence-based only
            "cost": "NOT_AVAILABLE",
        }
