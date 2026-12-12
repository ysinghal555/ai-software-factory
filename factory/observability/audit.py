"""Tamper-evident audit trail.

Append-only JSONL where every entry carries the SHA-256 of the previous entry
(`prev_hash`) and of itself (`hash`). Editing, inserting or deleting any line
breaks the chain and is detected by `verify()`.

Every value is passed through `redact()` before it is written, so tokens,
API keys and Bearer headers never reach disk.

Logs:
  factory/state/audit.jsonl               - factory-wide trail
  workspaces/<project>/logs/audit.jsonl   - per-project trail
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

GENESIS = "0" * 64

# Patterns for secrets that must never be written anywhere.
_SECRET_PATTERNS = [
    re.compile(r"nvapi-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{16,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"ft_[A-Za-z0-9_\-]{8,}"),
    re.compile(r"llm_[A-Za-z0-9]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    # JWTs (registry / API tokens): header.payload.signature, base64url, header+payload start "eyJ"
    re.compile(r"eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{8,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
]
_SECRET_ENV_NAMES = ("NVIDIA_API_KEY", "FACTORY_FLOOR_TOKEN", "GITHUB_TOKEN", "GH_TOKEN",
                     "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_COMPAT_API_KEY",
                     "LANGFUSE_SECRET_KEY", "BUILDATHON_LLM_API_KEY")
_SECRET_ENV_SUFFIXES = ("_API_KEY", "_TOKEN", "_SECRET", "_SECRET_KEY", "_PASSWORD")
_SENSITIVE_KEYS = re.compile(r"(?i)(token|api[_-]?key|secret|password|authorization)")


def _secret_values() -> List[str]:
    vals = []
    names = set(_SECRET_ENV_NAMES) | {k for k in os.environ if k.upper().endswith(_SECRET_ENV_SUFFIXES)}
    for name in names:
        v = os.environ.get(name)
        if v and len(v) >= 8:
            vals.append(v)
    return vals


def redact(value: Any) -> Any:
    """Recursively redact secrets from strings / dicts / lists."""
    if isinstance(value, str):
        out = value
        for v in _secret_values():
            out = out.replace(v, "***REDACTED***")
        for pat in _SECRET_PATTERNS:
            if pat.groups:
                out = pat.sub(lambda m: m.group(1) + "***REDACTED***", out)
            else:
                out = pat.sub("***REDACTED***", out)
        return out
    if isinstance(value, dict):
        res = {}
        for k, v in value.items():
            if isinstance(k, str) and _SENSITIVE_KEYS.search(k) and isinstance(v, str) and v:
                res[k] = "***REDACTED***"
            else:
                res[k] = redact(v)
        return res
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value


def contains_secret(text: str) -> bool:
    if any(v in text for v in _secret_values()):
        return True
    return any(p.search(text) for p in _SECRET_PATTERNS)


def _entry_hash(entry: Dict[str, Any]) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    payload = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class _FileLock:
    """Cross-process lock using an exclusive lock file (Windows + POSIX)."""

    def __init__(self, path: str, timeout: float = 10.0):
        self.path = path + ".lock"
        self.timeout = timeout
        self.fd: Optional[int] = None

    def __enter__(self):
        deadline = time.time() + self.timeout
        while True:
            try:
                self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                return self
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.path) > 30:
                        os.remove(self.path)  # stale lock from a crashed writer
                        continue
                except OSError:
                    pass
                if time.time() > deadline:
                    raise TimeoutError(f"audit lock timeout: {self.path}")
                time.sleep(0.02)

    def __exit__(self, *exc):
        if self.fd is not None:
            os.close(self.fd)
        try:
            os.remove(self.path)
        except OSError:
            pass


def _last_hash(path: str) -> str:
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        return GENESIS
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        block = min(size, 65536)
        f.seek(size - block)
        tail = f.read().decode("utf-8", errors="replace").strip().splitlines()
    for line in reversed(tail):
        line = line.strip()
        if not line:
            continue
        try:
            return json.loads(line)["hash"]
        except Exception:  # noqa: BLE001
            break
    return GENESIS


def append(path: str, actor: str, action: str, *, project_id: Optional[str] = None,
           args: Any = None, result: Any = None, duration_ms: Optional[int] = None,
           extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Append one chained entry. Never raises (audit must not crash the factory)."""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with _FileLock(path):
            entry: Dict[str, Any] = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "actor": actor,
                "action": action,
                "project_id": project_id,
                "args": redact(args),
                "result": redact(result),
                "duration_ms": duration_ms,
            }
            if extra:
                entry["extra"] = redact(extra)
            entry["prev_hash"] = _last_hash(path)
            entry["hash"] = _entry_hash(entry)
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            return entry
    except Exception as exc:  # noqa: BLE001
        try:
            with open(path + ".errors", "a", encoding="utf-8") as f:
                f.write(f"{datetime.now(timezone.utc).isoformat()} audit append failed: {exc}\n")
        except Exception:  # noqa: BLE001
            pass
        return {}


def verify(path: str) -> Tuple[bool, int, Optional[str]]:
    """Verify the hash chain. Returns (ok, entries_checked, problem)."""
    if not os.path.isfile(path):
        return True, 0, None
    prev = GENESIS
    n = 0
    with open(path, "r", encoding="utf-8") as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except Exception:  # noqa: BLE001
                return False, n, f"line {lineno}: not valid JSON"
            if entry.get("prev_hash") != prev:
                return False, n, f"line {lineno}: prev_hash mismatch (entry removed or reordered)"
            if _entry_hash(entry) != entry.get("hash"):
                return False, n, f"line {lineno}: hash mismatch (entry modified)"
            prev = entry["hash"]
            n += 1
    return True, n, None


def read(path: str, limit: Optional[int] = None) -> List[Dict[str, Any]]:
    if not os.path.isfile(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        rows = [json.loads(l) for l in f if l.strip()]
    return rows[-limit:] if limit else rows


class AuditLog:
    """Writes each entry to the factory-wide trail and, when a project is
    known, to that project's own trail."""

    def __init__(self, global_path: str, workspace_for: Optional[callable] = None):
        self.global_path = global_path
        self.workspace_for = workspace_for

    def project_path(self, project_id: str) -> Optional[str]:
        if not self.workspace_for:
            return None
        ws = self.workspace_for(project_id)
        return os.path.join(ws, ".factory", "logs", "audit.jsonl") if ws else None

    def log(self, actor: str, action: str, project_id: Optional[str] = None, **kw) -> None:
        append(self.global_path, actor, action, project_id=project_id, **kw)
        if project_id:
            p = self.project_path(project_id)
            if p:
                append(p, actor, action, project_id=project_id, **kw)
