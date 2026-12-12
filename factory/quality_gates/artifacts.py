"""Deterministic structural checks for phase artifacts.

The model writes the documents; this module decides whether they are good
enough to advance. Every check returns a list of human-readable errors that
are fed back verbatim to the agent that must fix them.

Formats are defined by the templates in `templates/`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

CLASSIFICATIONS = ("CONFIRMED", "VERIFIED", "INFERRED", "PROPOSED", "UNKNOWN", "BLOCKED")
INTERFACES = ("web-ui", "api", "cli", "library")
ENGINEER_AGENTS = ("backend-engineer", "frontend-engineer")

ARCH_HEADINGS = ["overview", "components", "interfaces", "data", "error handling",
                 "security", "testing strategy", "run instructions"]

_REQ_HEADING = re.compile(r"^#{2,4}\s*(REQ-\d{3,})\b[\s:.\-–—]*(.*)$", re.M)
_CLASS = re.compile(r"classification\**\s*[:\-]\s*\**\s*([A-Z]+)", re.I)
_INTERFACE = re.compile(r"\binterface\**\s*[:\-]\s*\**\s*`?([a-z\-]+)", re.I)
_VERDICT = re.compile(r"verdict\**\s*[:\-]\s*\**\s*(PASS|FAIL|BLOCKED)\b", re.I)

UI_EXTS = (".html", ".htm", ".jsx", ".tsx", ".vue", ".svelte")
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "logs", ".pytest_cache",
             "dist", "build", ".factory"}
# Files that are factory/doc artifacts, not application source.
NON_SOURCE_FILES = {"requirements.md", "scenarios.md", "architecture.md", "tasks.json",
                    "factory.json", "VALIDATION_REPORT.md", "SECURITY_REVIEW.md",
                    "PROBLEM_STATEMENT.txt", "project-profile.json", "project-standards.md",
                    "delivery.json", "progress_report.json", "PROGRESS_REPORT.json",
                    "security_scan.json", "README.md"}
# Only these count as code for freshness / fingerprints. Runtime data the app
# writes while tests run (data.json, *.db, *.log, uploads) must never make
# tests look stale or invalidate a review.
CODE_EXTS = (".py", ".js", ".mjs", ".cjs", ".ts", ".jsx", ".tsx", ".vue", ".svelte", ".html", ".htm",
             ".css", ".scss", ".go", ".java", ".kt", ".rb", ".php", ".rs", ".cs", ".sh", ".ps1",
             ".sql", ".toml", ".cfg", ".ini", ".yml", ".yaml")
CODE_FILES = {"requirements.txt", "package.json", "package-lock.json", "pyproject.toml", "Dockerfile",
              "tsconfig.json", "factory.json"}


def _read(path: str) -> Optional[str]:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def _section(text: str, heading_word: str) -> Optional[str]:
    """Body of the first markdown section whose heading contains heading_word."""
    m = re.search(rf"^(#{{1,4}})\s*[^\n]*{re.escape(heading_word)}[^\n]*$", text, re.I | re.M)
    if not m:
        return None
    level = len(m.group(1))
    rest = text[m.end():]
    nxt = re.search(rf"^#{{1,{level}}}\s", rest, re.M)
    return rest[: nxt.start()] if nxt else rest


# --------------------------------------------------------------------------- requirements

def parse_requirements(path: str) -> Dict[str, Any]:
    text = _read(path)
    out: Dict[str, Any] = {"exists": text is not None, "interface": None, "reqs": [], "errors": []}
    if text is None:
        out["errors"].append(f"{os.path.basename(path)} does not exist")
        return out
    m = _INTERFACE.search(text)
    if m and m.group(1).lower() in INTERFACES:
        out["interface"] = m.group(1).lower()
    heads = list(_REQ_HEADING.finditer(text))
    seen = set()
    for i, h in enumerate(heads):
        rid = h.group(1)
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        block = text[h.end():end]
        # stop the block at the next non-REQ heading of level <= 3
        nb = re.search(r"^#{1,3}\s(?!.*REQ-)", block, re.M)
        if nb:
            block = block[: nb.start()]
        cm = _CLASS.search(block)
        classification = cm.group(1).upper() if cm else None
        acc = _section_items_after(block, "acceptance")
        out["reqs"].append({"id": rid, "title": h.group(2).strip(), "classification": classification,
                            "acceptance": acc, "duplicate": rid in seen})
        seen.add(rid)
    out["has_traceability"] = bool(re.search(r"^#{1,4}.*traceab", text, re.I | re.M))
    out["has_ui_workflows"] = bool(re.search(r"^#{1,4}.*ui workflows?", text, re.I | re.M))
    return out


def _section_items_after(block: str, word: str) -> List[str]:
    m = re.search(rf"{word}[^\n]*\n", block, re.I)
    if not m:
        return []
    items = []
    for line in block[m.end():].splitlines():
        s = line.strip()
        if not s:
            if items:
                continue
            continue
        if re.match(r"^([-*+]|\d+[.)])\s+\S", s):
            items.append(re.sub(r"^([-*+]|\d+[.)])\s+", "", s))
        elif items or s.startswith("#") or re.match(r"^\**[A-Za-z ]+\**\s*:", s):
            break
    return items


def check_requirements(ws: str) -> Tuple[List[str], Dict[str, Any]]:
    info = parse_requirements(os.path.join(ws, "requirements.md"))
    errs = list(info["errors"])
    if not info["exists"]:
        return errs, info
    if not info["interface"]:
        errs.append("missing '**Interface:** <web-ui|api|cli|library>' line")
    if not info["reqs"]:
        errs.append("no requirements found; each needs a heading like '### REQ-001: <title>'")
    for r in info["reqs"]:
        if r["duplicate"]:
            errs.append(f"{r['id']}: duplicate requirement id")
        if r["classification"] not in CLASSIFICATIONS:
            errs.append(f"{r['id']}: missing/invalid 'Classification:' (one of {', '.join(CLASSIFICATIONS)})")
        if r["classification"] != "BLOCKED" and not r["acceptance"]:
            errs.append(f"{r['id']}: needs an 'Acceptance Criteria:' list with at least one bullet")
    if not info.get("has_traceability"):
        errs.append("missing '## Traceability' section")
    if info["interface"] == "web-ui" and not info.get("has_ui_workflows"):
        errs.append("interface is web-ui: add a '## UI Workflows' section listing every user journey")
    return errs, info


# Requirements the factory must NOT build on its own judgement nor stop for: they are
# deferred (recorded as open scope in the delivery report) instead of escalated to a human.
DEFERRABLE_CLASSES = ("UNKNOWN", "PROPOSED", "BLOCKED")


def deferrable_req_ids(info: Dict[str, Any]) -> List[str]:
    return [r["id"] for r in info.get("reqs", []) if r.get("classification") in DEFERRABLE_CLASSES]


def active_req_ids(info: Dict[str, Any]) -> List[str]:
    return [r["id"] for r in info.get("reqs", []) if r.get("classification") != "BLOCKED"]


# --------------------------------------------------------------------------- scenarios

SPEC_SECTIONS = ("## Understanding", "## Stories", "## API contract", "## Edge cases",
                 "## Assumptions", "## Out of scope")


def check_spec(ws: str) -> List[str]:
    """SPEC.md: understanding before code. Needs its sections and testable criteria."""
    path = os.path.join(ws, "SPEC.md")
    if not os.path.isfile(path):
        return ["SPEC.md missing (write it from templates/SPEC.md)"]
    text = open(path, encoding="utf-8").read()
    errs = [f"SPEC.md missing section '{s}'" for s in SPEC_SECTIONS if s.lower() not in text.lower()]
    if not re.search(r"\bGiven\b.+\bWhen\b.+\bThen\b", text, re.I):
        errs.append("SPEC.md has no Given/When/Then acceptance criteria")
    return errs


def check_scenarios(ws: str, req_info: Dict[str, Any]) -> List[str]:
    text = _read(os.path.join(ws, "scenarios.md"))
    if text is None:
        return ["scenarios.md does not exist"]
    errs = []
    for rid in active_req_ids(req_info):
        if rid not in text:
            errs.append(f"scenarios.md has no scenarios for {rid}")
    low = text.lower()
    for word in ("positive", "negative", "boundary", "failure"):
        if word not in low:
            errs.append(f"scenarios.md must include {word} scenarios")
    return errs


# --------------------------------------------------------------------------- architecture + plan

def load_factory_json(ws: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    p = os.path.join(ws, "factory.json")
    text = _read(p)
    if text is None:
        return None, "factory.json does not exist"
    try:
        return json.loads(text), None
    except json.JSONDecodeError as e:
        return None, f"factory.json is not valid JSON: {e}"


def check_architecture(ws: str, interface: Optional[str]) -> List[str]:
    errs = []
    text = _read(os.path.join(ws, "architecture.md"))
    if text is None:
        errs.append("architecture.md does not exist")
    else:
        heads = [h.lower() for h in re.findall(r"^#{1,4}\s*(.+)$", text, re.M)]
        for need in ARCH_HEADINGS:
            if not any(need in h for h in heads):
                errs.append(f"architecture.md missing section '## {need.title()}'")
    fj, ferr = load_factory_json(ws)
    if ferr:
        errs.append(ferr)
    elif interface in ("web-ui", "api"):
        app = (fj or {}).get("app") or {}
        if not app.get("start"):
            errs.append("factory.json: 'app.start' command is required (use {port}; e.g. "
                        "\"{python} -m uvicorn app.main:app --port {port}\")")
        if not app.get("health"):
            errs.append("factory.json: 'app.health' path is required (e.g. \"/api/health\" or \"/\")")
    return errs


def load_tasks(ws: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    text = _read(os.path.join(ws, "tasks.json"))
    if text is None:
        return [], ["tasks.json does not exist"]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        return [], [f"tasks.json is not valid JSON: {e}"]
    if isinstance(data, dict):
        data = data.get("tasks", [])
    if not isinstance(data, list):
        return [], ["tasks.json must be a list of tasks (or {\"tasks\": [...]})"]
    return data, []


def check_tasks(ws: str, req_info: Dict[str, Any]) -> List[str]:
    tasks, errs = load_tasks(ws)
    if errs:
        return errs
    if not tasks:
        return ["tasks.json has no tasks"]
    if len(tasks) > 20:
        errs.append(f"tasks.json has {len(tasks)} tasks; keep it to 20 or fewer coarse-grained tasks")
    ids = set()
    covered = set()
    known_reqs = {r["id"] for r in req_info.get("reqs", [])}
    for i, t in enumerate(tasks):
        tid = t.get("id")
        where = f"task #{i + 1} ({tid or 'no id'})"
        if not tid or not re.match(r"^[A-Za-z0-9_\-]{1,40}$", str(tid)):
            errs.append(f"{where}: 'id' required (letters, digits, - or _)")
        elif tid in ids:
            errs.append(f"{where}: duplicate id")
        ids.add(tid)
        if not (t.get("description") or t.get("title")):
            errs.append(f"{where}: 'description' required")
        if t.get("agent") not in ENGINEER_AGENTS:
            errs.append(f"{where}: 'agent' must be one of {ENGINEER_AGENTS}")
        reqs = t.get("requirements") or []
        if not reqs:
            errs.append(f"{where}: 'requirements' must list at least one REQ id")
        for r in reqs:
            if r not in known_reqs:
                errs.append(f"{where}: unknown requirement {r}")
            covered.add(r)
        if not t.get("acceptance_criteria"):
            errs.append(f"{where}: 'acceptance_criteria' must be a non-empty list")
        if not t.get("files"):
            errs.append(f"{where}: 'files' (files this task creates/owns) must be a non-empty list")
    for t in tasks:
        for d in t.get("depends_on") or []:
            if d not in ids:
                errs.append(f"task {t.get('id')}: depends_on unknown task {d}")
    if _has_cycle(tasks):
        errs.append("tasks.json: dependency cycle detected")
    for rid in active_req_ids(req_info):
        if rid not in covered:
            errs.append(f"{rid} is not covered by any task")
    return errs


def _has_cycle(tasks: List[Dict[str, Any]]) -> bool:
    graph = {t.get("id"): list(t.get("depends_on") or []) for t in tasks}
    state: Dict[Any, int] = {}

    def visit(n) -> bool:
        if state.get(n) == 1:
            return True
        if state.get(n) == 2:
            return False
        state[n] = 1
        for m in graph.get(n, []):
            if m in graph and visit(m):
                return True
        state[n] = 2
        return False

    return any(visit(n) for n in graph)


# --------------------------------------------------------------------------- reports

def check_security_review(ws: str) -> Tuple[List[str], Optional[str]]:
    text = _read(os.path.join(ws, "SECURITY_REVIEW.md"))
    if text is None:
        return ["SECURITY_REVIEW.md does not exist"], None
    errs = []
    m = _VERDICT.search(text)
    verdict = m.group(1).upper() if m else None
    if not verdict:
        errs.append("SECURITY_REVIEW.md needs a 'Verdict: PASS' or 'Verdict: FAIL' line")
    if not re.search(r"^#{1,4}.*findings", text, re.I | re.M):
        errs.append("SECURITY_REVIEW.md needs a '## Findings' section")
    return errs, verdict


def check_validation_report(ws: str, req_info: Dict[str, Any], is_ui: bool) -> Tuple[List[str], Optional[str]]:
    text = _read(os.path.join(ws, "VALIDATION_REPORT.md"))
    if text is None:
        return ["VALIDATION_REPORT.md does not exist"], None
    errs = []
    m = _VERDICT.search(text)
    verdict = m.group(1).upper() if m else None
    if not verdict:
        errs.append("VALIDATION_REPORT.md needs a 'Verdict: PASS|FAIL|BLOCKED' line")
    for rid in active_req_ids(req_info):
        if rid not in text:
            errs.append(f"VALIDATION_REPORT.md does not cover {rid}")
    if "problem statement" not in text.lower():
        errs.append("VALIDATION_REPORT.md must compare against the original problem statement")
    if is_ui and "e2e" not in text.lower():
        errs.append("VALIDATION_REPORT.md must cite the executed e2e (browser) test evidence")
    return errs, verdict


# --------------------------------------------------------------------------- workspace inspection

def iter_files(ws: str):
    for root, dirs, files in os.walk(ws):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for fn in files:
            yield os.path.join(root, fn)


def has_ui_files(ws: str) -> bool:
    return any(p.lower().endswith(UI_EXTS) for p in iter_files(ws))


def _is_test_path(rel: str) -> bool:
    parts = rel.replace("\\", "/").split("/")
    return parts[0] in ("tests", "test", "e2e") or os.path.basename(rel).startswith("test_")


def source_files(ws: str, include_tests: bool = False) -> List[str]:
    out = []
    for p in iter_files(ws):
        rel = os.path.relpath(p, ws)
        base = os.path.basename(rel)
        if base in NON_SOURCE_FILES or rel.replace("\\", "/").startswith(("reviews/", "docs/")):
            continue
        if not include_tests and _is_test_path(rel):
            continue
        out.append(rel)
    return sorted(out)


def is_code(rel: str) -> bool:
    base = os.path.basename(rel)
    return base in CODE_FILES or base.lower().endswith(CODE_EXTS)


def code_files(ws: str, include_tests: bool = False) -> List[str]:
    """Source files that are code (see CODE_EXTS); the basis for freshness and fingerprints."""
    return [r for r in source_files(ws, include_tests) if is_code(r)
            and not r.replace("\\", "/").startswith(("data/", "uploads/", "tmp/"))]


def fingerprint(ws: str, include_tests: bool = False) -> str:
    """SHA-256 over (path, content) of application code files."""
    h = hashlib.sha256()
    for rel in code_files(ws, include_tests=include_tests):
        h.update(rel.replace("\\", "/").encode())
        try:
            with open(os.path.join(ws, rel), "rb") as f:
                h.update(hashlib.sha256(f.read()).digest())
        except OSError:
            pass
    return h.hexdigest()


def latest_change_mtime(ws: str) -> float:
    latest = 0.0
    for rel in code_files(ws, include_tests=True):
        try:
            latest = max(latest, os.path.getmtime(os.path.join(ws, rel)))
        except OSError:
            pass
    return latest
