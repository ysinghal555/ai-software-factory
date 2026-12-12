"""Langfuse tracing for the factory (local self-hosted Langfuse).

Secrets come ONLY from the environment:
    LANGFUSE_HOST        e.g. http://localhost:3000
    LANGFUSE_PUBLIC_KEY  pk-lf-...
    LANGFUSE_SECRET_KEY  sk-lf-...
When any is missing, tracing is a silent no-op. Like Factory Floor reporting,
tracing NEVER raises and never blocks the factory (short timeout, errors swallowed).

Uses the Langfuse public ingestion API (POST /api/public/ingestion, basic auth),
so no SDK dependency is required and it works across Langfuse versions.

Model:
    trace  = one project run      (id derived from project_id -> stable across resumes)
    span   = phase / task / test run / review / delivery gate
    generation = one LLM step from `opencode run` (model + token usage + cost)
"""

from __future__ import annotations

import base64
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib import error, request

TIMEOUT = 5.0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def trace_id_for(project_id: str) -> str:
    """Deterministic trace id so every process (CLI, supervisor, heartbeat) joins one trace."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"ai-software-factory/{project_id}"))


class Tracer:
    def __init__(self, host: Optional[str] = None, public_key: Optional[str] = None,
                 secret_key: Optional[str] = None, timeout: float = TIMEOUT, poster=None):
        self.host = (host if host is not None else os.environ.get("LANGFUSE_HOST", "")).rstrip("/")
        pk = public_key if public_key is not None else os.environ.get("LANGFUSE_PUBLIC_KEY", "")
        sk = secret_key if secret_key is not None else os.environ.get("LANGFUSE_SECRET_KEY", "")
        self.enabled = bool(self.host and pk and sk)
        self._auth = "Basic " + base64.b64encode(f"{pk}:{sk}".encode()).decode() if self.enabled else ""
        self.timeout = timeout
        self._post = poster or self._http_post

    # ------------------------------------------------------------ transport

    def _http_post(self, url: str, body: bytes, headers: Dict[str, str]) -> int:
        req = request.Request(url, data=body, headers=headers, method="POST")
        with request.urlopen(req, timeout=self.timeout) as r:
            return r.status

    def _send(self, events: List[Dict[str, Any]]) -> Dict[str, Any]:
        if not self.enabled:
            return {"sent": False, "skipped": "langfuse env not set"}
        try:
            body = json.dumps({"batch": events}, default=str).encode("utf-8")
            status = self._post(f"{self.host}/api/public/ingestion", body,
                                {"Content-Type": "application/json", "Authorization": self._auth})
            return {"sent": status in (200, 201, 207), "status": status}
        except error.HTTPError as e:
            return {"sent": False, "status": e.code}
        except Exception as e:  # noqa: BLE001 - tracing must never break the factory
            return {"sent": False, "error": type(e).__name__}

    @staticmethod
    def _ev(kind: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return {"id": str(uuid.uuid4()), "type": kind, "timestamp": _now(),
                "body": {k: v for k, v in body.items() if v is not None}}

    # ------------------------------------------------------------ API

    def trace(self, project_id: str, name: Optional[str] = None, input: Any = None,
              output: Any = None, metadata: Optional[Dict[str, Any]] = None,
              tags: Optional[List[str]] = None) -> Dict[str, Any]:
        """Create/update the project trace (upsert by deterministic id)."""
        return self._send([self._ev("trace-create", {
            "id": trace_id_for(project_id), "name": name or project_id, "sessionId": project_id,
            "input": input, "output": output, "metadata": metadata, "tags": tags or ["ai-software-factory"],
            "timestamp": _now()})])

    def span(self, project_id: str, name: str, start_time: Optional[str] = None,
             end_time: Optional[str] = None, input: Any = None, output: Any = None,
             metadata: Optional[Dict[str, Any]] = None, level: str = "DEFAULT",
             status_message: Optional[str] = None, span_id: Optional[str] = None) -> Dict[str, Any]:
        """Record a completed (or instantaneous) span: phase, task, test run, review, gate."""
        return self._send([self._ev("span-create", {
            "id": span_id or str(uuid.uuid4()), "traceId": trace_id_for(project_id), "name": name,
            "startTime": start_time or _now(), "endTime": end_time or _now(),
            "input": input, "output": output, "metadata": metadata, "level": level,
            "statusMessage": status_message})])

    def generation(self, project_id: str, name: str, model: str,
                   input_tokens: int = 0, output_tokens: int = 0, cache_read_tokens: int = 0,
                   cost_usd: Optional[float] = None, start_time: Optional[str] = None,
                   end_time: Optional[str] = None, input: Any = None, output: Any = None,
                   metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Record one LLM step (e.g. an opencode `step_finish` event)."""
        usage = {"input": int(input_tokens), "output": int(output_tokens),
                 "total": int(input_tokens) + int(output_tokens), "unit": "TOKENS"}
        meta = dict(metadata or {})
        if cache_read_tokens:
            meta["cache_read_tokens"] = int(cache_read_tokens)
        body = {"id": str(uuid.uuid4()), "traceId": trace_id_for(project_id), "name": name,
                "model": model, "startTime": start_time or _now(), "endTime": end_time or _now(),
                "usage": usage, "input": input, "output": output, "metadata": meta or None}
        if cost_usd:
            body["usage"]["totalCost"] = float(cost_usd)
        return self._send([self._ev("generation-create", body)])

    def event(self, project_id: str, name: str, metadata: Optional[Dict[str, Any]] = None,
              level: str = "DEFAULT") -> Dict[str, Any]:
        return self._send([self._ev("event-create", {
            "id": str(uuid.uuid4()), "traceId": trace_id_for(project_id), "name": name,
            "startTime": _now(), "metadata": metadata, "level": level})])


_default: Optional[Tracer] = None


def get_tracer() -> Tracer:
    global _default
    if _default is None:
        _default = Tracer()
    return _default


if __name__ == "__main__":  # smoke test: python factory/observability/tracing.py <project_id>
    pid = sys.argv[1] if len(sys.argv) > 1 else "smoke-test"
    t = Tracer()
    print("enabled:", t.enabled)
    print("trace:", t.trace(pid, name=f"smoke {pid}", input="tracing smoke test"))
    print("span:", t.span(pid, "phase.intake", output={"ok": True}))
    print("generation:", t.generation(pid, "llm.step", "nvidia/nemotron-test", 120, 30, 10))
    print("event:", t.event(pid, "smoke.done"))
