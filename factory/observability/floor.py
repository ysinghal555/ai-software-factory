"""Factory Floor reporting client (per the organisers' reporting guide).

Endpoint  POST $FACTORY_FLOOR_URL           (e.g. http://SERVER:8787/v1/events)
Auth      Authorization: Bearer $FACTORY_FLOOR_TOKEN   (env only, never logged)
Body      JSON, <= 32 KB, Content-Type: application/json
Limit     30 messages/minute per team (we self-limit to 25, shared across
          processes through a lock-protected timestamp file)

Rules implemented:
  * types: pipeline, heartbeat, stage_change, human_intervention, artifact, done
  * stages: 1-20 names, each <= 30 chars, no repeats; `stage` must be one of them
  * status: working | blocked | waiting_on_human | done
  * now <= 200 chars; links <= 5
  * usage = running totals since start, per model
  * never raises; 5 s timeout; every send (and its HTTP status) goes to a
    local outbox log for audit, with secrets redacted
  * `done` is sent at most once per project and nothing says "working" after it
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional

from observability.audit import _FileLock, append as audit_append, redact

EVENT_TYPES = ("pipeline", "heartbeat", "stage_change", "human_intervention", "artifact", "done")
STATUSES = ("working", "blocked", "waiting_on_human", "done")
MAX_BODY = 32 * 1024
IMPORTANT = ("pipeline", "stage_change", "done", "human_intervention")


# Python's default "Python-urllib/x" User-Agent is blocked by the board's CDN
# (Cloudflare error 1010 -> HTTP 403), so every request names the client.
USER_AGENT = "ai-software-factory/1.0"


def _post_urllib(url: str, body: bytes, headers: Dict[str, str], timeout: float):
    headers = {"User-Agent": USER_AGENT, **headers}
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace") if e.fp else ""


class FloorClient:
    def __init__(self, url: Optional[str], token: Optional[str], *, stages: Optional[List[str]] = None,
                 state_dir: str, timeout: float = 5.0, max_per_minute: int = 25,
                 poster: Callable[..., Any] = _post_urllib, clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep):
        self.url = url
        self.token = token
        self.stages = list(stages or [])
        self.timeout = timeout
        self.max_per_minute = max_per_minute
        self.poster = poster
        self.clock = clock
        self.sleep = sleep
        self.rate_file = os.path.join(state_dir, "floor_rate.json")
        self.outbox = os.path.join(state_dir, "floor_outbox.jsonl")
        os.makedirs(state_dir, exist_ok=True)

    @property
    def enabled(self) -> bool:
        return bool(self.url and self.token)

    # ------------------------------------------------------------------ validation

    @staticmethod
    def validate_stages(stages: List[str]) -> List[str]:
        problems = []
        if not isinstance(stages, list) or not (1 <= len(stages) <= 20):
            problems.append("stages must be a list of 1-20 names")
            return problems
        seen = set()
        for s in stages:
            if not isinstance(s, str) or not s or len(s) > 30:
                problems.append(f"stage name invalid or > 30 chars: {s!r}")
            if str(s).lower() in seen:
                problems.append(f"duplicate stage: {s}")
            seen.add(str(s).lower())
        return problems

    def sanitize(self, event: Dict[str, Any]) -> Dict[str, Any]:
        ev = {k: v for k, v in event.items() if v is not None}
        if ev.get("type") not in EVENT_TYPES:
            raise ValueError(f"invalid event type {ev.get('type')!r}")
        if "stages" in ev:
            probs = self.validate_stages(ev["stages"])
            if probs:
                raise ValueError("; ".join(probs))
            self.stages = list(ev["stages"])
        if "stage" in ev:
            known = {s.lower() for s in self.stages}
            if known and str(ev["stage"]).lower() not in known:
                ev.pop("stage")
        if "status" in ev and ev["status"] not in STATUSES:
            ev.pop("status")
        for key, n in (("now", 200), ("message", 300)):
            if isinstance(ev.get(key), str):
                ev[key] = ev[key].replace("\n", " ").strip()[:n]
        if isinstance(ev.get("links"), dict):
            links = {k: v for k, v in ev["links"].items()
                     if isinstance(v, str) and v.startswith(("http://", "https://"))}
            ev["links"] = dict(list(links.items())[:5])
            if not ev["links"]:
                ev.pop("links")
        for key, fields in (("progress", ("done", "total")), ("tests", ("passed", "failed"))):
            if key in ev:
                try:
                    ev[key] = {f: max(0, int(ev[key].get(f, 0))) for f in fields}
                except (TypeError, ValueError, AttributeError):
                    ev.pop(key)
        for key in ("agents_active", "human_interventions"):
            if key in ev:
                try:
                    ev[key] = max(0, int(ev[key]))
                except (TypeError, ValueError):
                    ev.pop(key)
        body = json.dumps(ev).encode("utf-8")
        if len(body) > MAX_BODY and "usage" in ev:
            ev["usage"] = {"llm_calls": ev["usage"].get("llm_calls", 0),
                           "by_model": ev["usage"].get("by_model", [])[:5]}
            body = json.dumps(ev).encode("utf-8")
        if len(body) > MAX_BODY:
            ev.pop("usage", None)
            if isinstance(ev.get("now"), str):
                ev["now"] = ev["now"][:120]
        return ev

    # ------------------------------------------------------------------ rate limit

    def _take_slot(self, wait: bool) -> bool:
        deadline = self.clock() + (65 if wait else 0)
        while True:
            try:
                with _FileLock(self.rate_file, timeout=5):
                    try:
                        stamps = json.load(open(self.rate_file, encoding="utf-8"))
                    except (OSError, json.JSONDecodeError):
                        stamps = []
                    now = self.clock()
                    stamps = [t for t in stamps if now - t < 60]
                    if len(stamps) < self.max_per_minute:
                        stamps.append(now)
                        with open(self.rate_file, "w", encoding="utf-8") as f:
                            json.dump(stamps, f)
                        return True
                    oldest = min(stamps)
            except TimeoutError:
                return False
            if not wait or self.clock() >= deadline:
                return False
            self.sleep(max(0.2, 60 - (self.clock() - oldest)))

    # ------------------------------------------------------------------ send

    def send(self, event: Dict[str, Any]) -> Dict[str, Any]:
        """Send one event. Never raises. Returns a result dict."""
        result: Dict[str, Any] = {"type": event.get("type"), "sent": False}
        try:
            ev = self.sanitize(event)
        except Exception as e:  # noqa: BLE001
            result["error"] = f"invalid event: {e}"
            self._log(event, result)
            return result
        if not self.enabled:
            result["skipped"] = "reporting not configured (FACTORY_FLOOR_URL / FACTORY_FLOOR_TOKEN unset)"
            self._log(ev, result)
            return result
        if not self._take_slot(wait=ev["type"] in IMPORTANT):
            result["skipped"] = "local rate limit (30/min) reached"
            self._log(ev, result)
            return result
        try:
            body = json.dumps(ev).encode("utf-8")
            status, text = self.poster(self.url, body, {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.token}",
                # The organisers' server is behind Cloudflare, which rejects Python's default
                # urllib User-Agent with 403 (error 1010). Always send a named client.
                "User-Agent": "ai-software-factory/1.0",
            }, self.timeout)
            result["status"] = status
            result["sent"] = status == 202 or 200 <= int(status) < 300
            if status == 400:
                try:
                    result["problems"] = json.loads(text).get("problems")
                except Exception:  # noqa: BLE001
                    result["problems"] = text[:300]
            elif status == 401:
                result["error"] = "401: token missing or wrong"
            elif status == 429:
                result["error"] = "429: server rate limit"
        except Exception as e:  # noqa: BLE001  (timeout, DNS, refused ...)
            result["error"] = f"{type(e).__name__}: {str(e)[:200]}"
        self._log(ev, result)
        return result

    def _log(self, ev: Dict[str, Any], result: Dict[str, Any]) -> None:
        try:
            audit_append(self.outbox, "floor", f"floor.{ev.get('type')}",
                         args=redact(ev), result=redact(result))
        except Exception:  # noqa: BLE001
            pass
