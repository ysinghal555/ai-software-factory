"""Progress-board reporting per the event reporting guide. Stdlib only, never raises.

POST <FACTORY_REPORT_URL> (http://SERVER:8787/v1/events), Bearer <FACTORY_REPORT_TOKEN>, JSON.
Messages: pipeline (start), heartbeat (every 60 s), stage_change, human_intervention,
artifact, done (compulsory). Status: working | blocked | waiting_on_human | done.

The current status lives in factory/state/board.json, shared by the CLI (agent calls)
and the heartbeat daemon, so running totals survive restarts.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

from floor import config as cfgmod
from floor.config import STAGES, Config

NOW_MAX = 200
VALID_STATUS = ("working", "blocked", "waiting_on_human", "done")


def _iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def status_path() -> str:
    return os.path.join(cfgmod.STATE_DIR, "board.json")


def log_path() -> str:
    return os.path.join(cfgmod.STATE_DIR, "board_events.jsonl")


def load_status() -> dict[str, Any]:
    try:
        with open(status_path(), encoding="utf-8") as fh:
            data: dict[str, Any] = json.load(fh)
            return data
    except (OSError, json.JSONDecodeError):
        return {}


def save_status(data: dict[str, Any]) -> None:
    os.makedirs(cfgmod.STATE_DIR, exist_ok=True)
    tmp = status_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)
    os.replace(tmp, status_path())


def update(**fields: Any) -> dict[str, Any]:
    """Merge fields into the shared status (None = keep)."""
    data = load_status()
    for k, v in fields.items():
        if v is None:
            continue
        if k == "now":
            v = str(v)[:NOW_MAX]
        data[k] = v
    save_status(data)
    return data


# --- usage from OpenCode ------------------------------------------------------

_UNITS = {"": 1, "k": 1_000, "m": 1_000_000, "b": 1_000_000_000}


def _num(text: str) -> int:
    m = re.match(r"([\d.]+)\s*([kmb]?)", text.strip().lower())
    return int(float(m.group(1)) * _UNITS[m.group(2)]) if m else 0


def parse_opencode_stats(out: str) -> dict[str, int]:
    """input/output/cache-read token totals from `opencode stats --cost` text."""
    found = {"input": 0, "output": 0, "cache_read": 0}
    for line in out.splitlines():
        s = line.strip().lower()
        for key, label in (("input", "input "), ("output", "output "),
                           ("cache_read", "cache read ")):
            if s.startswith(label):
                found[key] = _num(s[len(label):])
    return found


def opencode_tokens() -> dict[str, int] | None:
    """Today's token totals for this factory folder (None if unavailable)."""
    try:
        proc = subprocess.run(
            ["opencode", "stats", "--days", "0", "--cost", "--project", "."],
            cwd=cfgmod.FACTORY_ROOT, capture_output=True, text=True, timeout=60,
            encoding="utf-8", errors="replace", shell=os.name == "nt",
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return parse_opencode_stats(proc.stdout or "")


def usage_block(cfg: Config, tokens: dict[str, int] | None = None) -> dict[str, Any] | None:
    """Running totals since the factory started (baseline subtracted)."""
    data = load_status()
    tokens = tokens if tokens is not None else opencode_tokens()
    if tokens is None:
        return data.get("usage")
    base = data.get("_usage_base")
    if base is None:
        base = tokens
        update(_usage_base=base)
    usage = {
        "by_model": [{
            "model": cfg.get("FACTORY_OPENCODE_MODEL") or "opencode",
            "input_tokens": max(0, tokens["input"] - base.get("input", 0)),
            "output_tokens": max(0, tokens["output"] - base.get("output", 0)),
            "cache_read_tokens": max(0, tokens["cache_read"] - base.get("cache_read", 0)),
        }]
    }
    update(usage=usage)
    return usage


# --- sending -------------------------------------------------------------------


def _rate_ok(cfg: Config) -> bool:
    data = load_status()
    now = time.time()
    sent = [t for t in data.get("_sent", []) if now - t < 60]  # noqa: PLR2004
    if len(sent) >= cfg.int("FACTORY_REPORT_RATE_PER_MIN"):
        return False
    sent.append(now)
    data["_sent"] = sent
    save_status(data)
    return True


def _append_log(record: dict[str, Any]) -> None:
    try:
        os.makedirs(cfgmod.STATE_DIR, exist_ok=True)
        with open(log_path(), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except OSError:
        pass


def post(cfg: Config, event: dict[str, Any], must: bool = False) -> tuple[bool, str]:
    """POST one event; never raises. Returns (ok, short answer)."""
    url = cfg.get("FACTORY_REPORT_URL")
    attempts = cfg.int("FACTORY_REPORT_DONE_RETRIES") if must else 1
    answer = "local only (FACTORY_REPORT_URL empty)"
    ok = not url
    for i in range(max(1, attempts)):
        if not url:
            break
        if not _rate_ok(cfg):
            answer = "skipped: rate limit"
        else:
            body = json.dumps(event).encode("utf-8")
            # Default Python-urllib User-Agent is blocked by the board's CDN (HTTP 403, code 1010)
            headers = {"Content-Type": "application/json", "User-Agent": "ai-software-factory/1.0"}
            token = cfg.get("FACTORY_REPORT_TOKEN")
            if token:
                headers["Authorization"] = f"Bearer {token}"
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=cfg.float("FACTORY_REPORT_TIMEOUT_S")) as r:
                    answer = f"{r.status} {r.read(300).decode('utf-8', 'replace')}"
                    ok = 200 <= r.status < 300  # noqa: PLR2004
            except urllib.error.HTTPError as exc:
                answer = f"{exc.code} {exc.read(300).decode('utf-8', 'replace')}"
            except Exception as exc:  # never crash the factory over a report
                answer = f"error: {exc}"
        if ok:
            break
        if i < attempts - 1:
            time.sleep(2 * (i + 1))
    _append_log({"ts": _iso(), "event": event, "ok": ok, "answer": answer})
    return ok, answer


def snapshot(event_type: str, cfg: Config, with_usage: bool = True) -> dict[str, Any]:
    """Event built from the shared status (only fields we have)."""
    data = load_status()
    event: dict[str, Any] = {"type": event_type}
    for key in ("stage", "status", "now", "progress", "tests", "agents_active",
                "human_interventions", "links"):
        if key in data:
            event[key] = data[key]
    if with_usage:
        usage = usage_block(cfg)
        if usage:
            event["usage"] = usage
    return event


# --- public actions (used by CLI and the heartbeat daemon) ---------------------------


def default_links(cfg: Config) -> dict[str, str]:
    links = {}
    if cfg.get("FACTORY_REPORT_LINK_REPO"):
        links["repo"] = cfg.get("FACTORY_REPORT_LINK_REPO")
    elif cfg.get("FACTORY_REPO_URL"):
        links["repo"] = re.sub(r"\.git$", "", cfg.get("FACTORY_REPO_URL"))
    if cfg.get("FACTORY_REPORT_LINK_DEPLOY"):
        links["deploy"] = cfg.get("FACTORY_REPORT_LINK_DEPLOY")
    return links


def pipeline(cfg: Config) -> tuple[bool, str]:
    """At the start. A second start (restart) keeps running totals and counts as a human action."""
    data = load_status()
    restarted = bool(data.get("started_at"))
    humans = int(data.get("human_interventions", 0))
    if restarted and cfg.bool("FACTORY_COUNT_RESTART_AS_INTERVENTION"):
        humans += 1
    update(started_at=data.get("started_at") or _iso(), stage=data.get("stage") or STAGES[0],
           status="working", human_interventions=humans, links=default_links(cfg),
           now="Factory restarted" if restarted else "Factory starting")
    usage_block(cfg)  # sets the token baseline on a fresh start
    current = load_status()["stage"]
    return post(cfg, {"type": "pipeline", "stages": STAGES, "stage": current})


def heartbeat(cfg: Config) -> tuple[bool, str]:
    return post(cfg, snapshot("heartbeat", cfg))


def stage(cfg: Config, name: str, now: str | None) -> tuple[bool, str]:
    if name.lower() not in STAGES:
        return False, f"unknown stage {name}; use one of {STAGES}"
    update(stage=name.lower(), status="working", now=now)
    return post(cfg, snapshot("stage_change", cfg, with_usage=False))


def set_status(cfg: Config, status: str, now: str | None) -> tuple[bool, str]:
    if status not in VALID_STATUS or status == "done":
        return False, "status must be working, blocked or waiting_on_human (use 'done' command)"
    update(status=status, now=now)
    return post(cfg, snapshot("heartbeat", cfg, with_usage=False))


def human(cfg: Config, message: str) -> tuple[bool, str]:
    data = load_status()
    update(human_interventions=int(data.get("human_interventions", 0)) + 1)
    event = snapshot("human_intervention", cfg, with_usage=False)
    event["message"] = message[:NOW_MAX]
    return post(cfg, event)


def artifact(cfg: Config, message: str) -> tuple[bool, str]:
    event = snapshot("artifact", cfg, with_usage=False)
    event["message"] = message[:NOW_MAX]
    return post(cfg, event)


def done(cfg: Config, message: str) -> tuple[bool, str]:
    """Compulsory. Retried. First done received = finish time."""
    update(status="done", now=message)
    event = snapshot("done", cfg)
    event["message"] = message[:NOW_MAX]
    return post(cfg, event, must=True)


def reset() -> None:
    """Clear status + totals (run once before the reveal)."""
    for p in (status_path(),):
        try:
            os.remove(p)
        except OSError:
            pass
