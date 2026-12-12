"""Langfuse tracing for the factory (local self-hosted Langfuse, v3/v4).

Secrets come ONLY from the environment:
    LANGFUSE_HOST        e.g. http://localhost:3000
    LANGFUSE_PUBLIC_KEY  pk-lf-...
    LANGFUSE_SECRET_KEY  sk-lf-...
When any is missing, tracing is a silent no-op. Like Factory Floor reporting,
tracing NEVER raises and never blocks the factory (short timeout, errors swallowed).

Transport: OpenTelemetry OTLP/HTTP JSON to POST {host}/api/public/otel/v1/traces
(basic auth pk:sk). Langfuse v4 only accepts traces this way (the legacy
/api/public/ingestion endpoint is scores-only), and OTLP also works on v3.
No SDK dependency.

Model:
    trace       = one project run (trace id derived from project_id, stable across resumes/processes)
    span        = phase / task / test run / review / delivery gate
    generation  = one LLM step from `opencode run` (model + token usage + cost)
    event       = point-in-time marker
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import sys
import time
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from urllib import error, request

TIMEOUT = 5.0
SERVICE = "ai-software-factory"


def trace_id_for(project_id: str) -> str:
    """32-hex OTel trace id derived from the project id: every process joins one trace."""
    return uuid.uuid5(uuid.NAMESPACE_URL, f"ai-software-factory/{project_id}").hex


def _ns(ts: Optional[Any]) -> str:
    """Accept None (now), epoch seconds, or ISO-8601 string; return unix nanos as a string."""
    if ts is None:
        return str(time.time_ns())
    if isinstance(ts, (int, float)):
        return str(int(ts * 1e9))
    try:
        return str(int(datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp() * 1e9))
    except ValueError:
        return str(time.time_ns())


def _val(v: Any) -> Dict[str, Any]:
    if isinstance(v, bool):
        return {"boolValue": v}
    if isinstance(v, int):
        return {"intValue": str(v)}
    if isinstance(v, float):
        return {"doubleValue": v}
    if isinstance(v, (list, tuple)) and all(isinstance(x, str) for x in v):
        return {"arrayValue": {"values": [{"stringValue": x} for x in v]}}
    if isinstance(v, str):
        return {"stringValue": v}
    return {"stringValue": json.dumps(v, default=str)}


def _attrs(d: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [{"key": k, "value": _val(v)} for k, v in d.items() if v is not None]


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

    def _http_post(self, url: str, body: bytes, headers: Dict[str, str]):
        req = request.Request(url, data=body, headers=headers, method="POST")
        with request.urlopen(req, timeout=self.timeout) as r:
            return r.status, r.read()

    def _export(self, span: Dict[str, Any]) -> Dict[str, Any]:
        if not self.enabled:
            return {"sent": False, "skipped": "langfuse env not set"}
        try:
            payload = {"resourceSpans": [{
                "resource": {"attributes": _attrs({"service.name": SERVICE})},
                "scopeSpans": [{"scope": {"name": "factory.tracing", "version": "1"}, "spans": [span]}],
            }]}
            status, raw = self._post(f"{self.host}/api/public/otel/v1/traces",
                                     json.dumps(payload, default=str).encode("utf-8"),
                                     {"Content-Type": "application/json", "Authorization": self._auth})
            res: Dict[str, Any] = {"sent": 200 <= status < 300, "status": status}
            try:  # OTLP partial success => some spans rejected
                ps = (json.loads(raw or b"{}") or {}).get("partialSuccess") or {}
                if int(ps.get("rejectedSpans") or 0) > 0:
                    res.update(sent=False, error=str(ps.get("errorMessage"))[:200])
            except (ValueError, AttributeError):
                pass
            return res
        except error.HTTPError as e:
            return {"sent": False, "status": e.code}
        except Exception as e:  # noqa: BLE001 - tracing must never break the factory
            return {"sent": False, "error": type(e).__name__}

    def _span(self, project_id: str, name: str, obs_type: str, start: Any, end: Any,
              attrs: Dict[str, Any], level: str = "DEFAULT", status_message: Optional[str] = None,
              trace_name: Optional[str] = None) -> Dict[str, Any]:
        base = {
            "langfuse.observation.type": obs_type,
            "langfuse.session.id": project_id,
            "langfuse.trace.name": trace_name or project_id,
            "langfuse.observation.level": level,
            "langfuse.observation.status_message": status_message,
        }
        base.update(attrs)
        span = {"traceId": trace_id_for(project_id), "spanId": secrets.token_hex(8), "name": name,
                "kind": 1, "startTimeUnixNano": _ns(start), "endTimeUnixNano": _ns(end if end else start),
                "attributes": _attrs(base),
                "status": {"code": 2 if level == "ERROR" else 1}}
        return self._export(span)

    # ------------------------------------------------------------ API

    def trace(self, project_id: str, name: Optional[str] = None, input: Any = None,
              output: Any = None, metadata: Optional[Dict[str, Any]] = None,
              tags: Optional[List[str]] = None) -> Dict[str, Any]:
        """Set trace-level name/input/output/tags (recorded on a root 'project' span)."""
        a = {"langfuse.trace.input": input, "langfuse.trace.output": output,
             "langfuse.trace.tags": tags or [SERVICE]}
        for k, v in (metadata or {}).items():
            a[f"langfuse.trace.metadata.{k}"] = v
        return self._span(project_id, "project", "span", None, None, a, trace_name=name)

    def span(self, project_id: str, name: str, start_time: Any = None, end_time: Any = None,
             input: Any = None, output: Any = None, metadata: Optional[Dict[str, Any]] = None,
             level: str = "DEFAULT", status_message: Optional[str] = None) -> Dict[str, Any]:
        """A completed (or instantaneous) span: phase, task, test run, review, gate."""
        a = {"langfuse.observation.input": input, "langfuse.observation.output": output}
        for k, v in (metadata or {}).items():
            a[f"langfuse.observation.metadata.{k}"] = v
        return self._span(project_id, name, "span", start_time, end_time, a, level, status_message)

    def generation(self, project_id: str, name: str, model: str,
                   input_tokens: int = 0, output_tokens: int = 0, cache_read_tokens: int = 0,
                   cost_usd: Optional[float] = None, start_time: Any = None, end_time: Any = None,
                   input: Any = None, output: Any = None,
                   metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """One LLM step (e.g. an opencode `step_finish` event)."""
        usage = {"input": int(input_tokens), "output": int(output_tokens)}
        if cache_read_tokens:
            usage["cache_read"] = int(cache_read_tokens)
        a = {"langfuse.observation.model.name": model, "gen_ai.request.model": model,
             "gen_ai.usage.input_tokens": int(input_tokens),
             "gen_ai.usage.output_tokens": int(output_tokens),
             "langfuse.observation.usage_details": usage,
             "langfuse.observation.input": input, "langfuse.observation.output": output}
        if cost_usd:  # omitted for local/free models
            a["langfuse.observation.cost_details"] = {"total": float(cost_usd)}
        for k, v in (metadata or {}).items():
            a[f"langfuse.observation.metadata.{k}"] = v
        return self._span(project_id, name, "generation", start_time, end_time, a)

    def event(self, project_id: str, name: str, metadata: Optional[Dict[str, Any]] = None,
              level: str = "DEFAULT") -> Dict[str, Any]:
        a = {f"langfuse.observation.metadata.{k}": v for k, v in (metadata or {}).items()}
        return self._span(project_id, name, "event", None, None, a, level)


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
    print("trace:", t.trace(pid, name=f"smoke {pid}", input="tracing smoke test", tags=["smoke"]))
    print("span:", t.span(pid, "phase.intake", output={"ok": True}, metadata={"phase": "intake"}))
    print("generation:", t.generation(pid, "llm.step", "nvidia/nemotron-test", 120, 30, 10))
    print("event:", t.event(pid, "smoke.done"))
    print("trace_id:", trace_id_for(pid))
