"""LLM usage totals for Factory Floor `usage` (running totals since run start).

Primary source: `opencode stats --all --models --json --project .`, which
includes subagent sessions. A baseline is captured at run start; the reported
value is (current - baseline) per model. Secondary source: token counts the
supervisor accumulates from the `opencode run --format json` stream
(`step_finish` events). For each model and field the larger of the two is
reported, and values never decrease between heartbeats.

Fields per model: input_tokens, output_tokens (output + reasoning),
cache_read_tokens, cost_usd (only when > 0; open/local models report 0).
llm_calls = number of model steps.
"""

from __future__ import annotations

import json
import subprocess
from typing import Any, Dict, Optional

FIELDS = ("input_tokens", "output_tokens", "cache_read_tokens", "llm_calls", "cost_usd")


def read_opencode_stats(cwd: str, timeout: int = 60) -> Optional[Dict[str, Dict[str, float]]]:
    """Per-model cumulative totals from OpenCode, or None on any failure."""
    try:
        from core.config import opencode_bin
        r = subprocess.run([opencode_bin(), "stats", "--standalone", "--all", "--models", "--json",
                            "--project", "."], cwd=cwd, capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            return None
        data = json.loads(r.stdout)
    except Exception:  # noqa: BLE001
        return None
    out: Dict[str, Dict[str, float]] = {}
    for m in data.get("models") or []:
        mid = (m.get("model") or {}).get("id") or "unknown"
        t = m.get("tokens") or {}
        cache = t.get("cache") or {}
        out[mid] = {
            "input_tokens": float(t.get("input") or 0),
            "output_tokens": float((t.get("output") or 0) + (t.get("reasoning") or 0)),
            "cache_read_tokens": float(cache.get("read") or 0),
            "llm_calls": float(m.get("steps") or 0),
            "cost_usd": float(m.get("cost") or 0),
        }
    return out


def stream_add(acc: Dict[str, Dict[str, float]], model: str, step_finish_part: Dict[str, Any]) -> None:
    """Accumulate one `step_finish` event from `opencode run --format json`."""
    t = step_finish_part.get("tokens") or {}
    cache = t.get("cache") or {}
    m = acc.setdefault(model, {f: 0.0 for f in FIELDS})
    m["input_tokens"] += float(t.get("input") or 0)
    m["output_tokens"] += float((t.get("output") or 0) + (t.get("reasoning") or 0))
    m["cache_read_tokens"] += float(cache.get("read") or 0)
    m["llm_calls"] += 1
    m["cost_usd"] += float(step_finish_part.get("cost") or 0)


def delta(current: Dict[str, Dict[str, float]], baseline: Dict[str, Dict[str, float]]) -> Dict[str, Dict[str, float]]:
    out = {}
    for mid, vals in current.items():
        base = baseline.get(mid, {})
        d = {f: max(0.0, vals.get(f, 0.0) - base.get(f, 0.0)) for f in FIELDS}
        if any(d.values()):
            out[mid] = d
    return out


def merge_max(*sources: Optional[Dict[str, Dict[str, float]]]) -> Dict[str, Dict[str, float]]:
    out: Dict[str, Dict[str, float]] = {}
    for src in sources:
        for mid, vals in (src or {}).items():
            cur = out.setdefault(mid, {f: 0.0 for f in FIELDS})
            for f in FIELDS:
                cur[f] = max(cur[f], float(vals.get(f, 0.0)))
    return out


def _short(mid: str) -> str:
    """One name per model: drop the OpenCode provider prefix ('buildathon/qwen3-coder-next' ->
    'qwen3-coder-next', 'nvidia/nvidia/nemotron-x' -> 'nvidia/nemotron-x'), which is also the id
    `opencode stats` reports, so the same model never appears twice on the board."""
    return mid.split("/", 1)[1] if "/" in mid else mid


def normalize(totals: Dict[str, Dict[str, float]]) -> Dict[str, Dict[str, float]]:
    out: Dict[str, Dict[str, float]] = {}
    for mid, v in (totals or {}).items():
        cur = out.setdefault(_short(mid), {f: 0.0 for f in FIELDS})
        for f in FIELDS:
            cur[f] += float(v.get(f, 0.0))
    return out


def to_floor(totals: Dict[str, Dict[str, float]]) -> Optional[Dict[str, Any]]:
    if not totals:
        return None
    by_model = []
    calls = 0
    for mid, v in sorted(totals.items()):  # callers pass normalize()d totals
        entry: Dict[str, Any] = {
            "model": mid,
            "input_tokens": int(v["input_tokens"]),
            "output_tokens": int(v["output_tokens"]),
            "cache_read_tokens": int(v["cache_read_tokens"]),
        }
        if v.get("cost_usd", 0) > 0:
            entry["cost_usd"] = round(v["cost_usd"], 4)
        by_model.append(entry)
        calls += int(v["llm_calls"])
    return {"llm_calls": calls, "by_model": by_model}
