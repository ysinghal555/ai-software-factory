"""The factory runs the project's tests itself and parses real counts.

Agents never report test numbers; they ask the factory to run the suite. The
factory picks the code directory (repo_path for existing repos, the workspace
for new projects), prepares a project-local virtualenv, runs the suite with
JUnit XML output, and parses passed/failed/errors from the XML. "0 tests
collected" is a failure, never a pass.

Suites:
  unit - tests/   (pytest; or `npm test` for JS-only projects)
  e2e  - e2e/     (pytest + Playwright; the app is started via factory.json
                   and its URL is passed in APP_BASE_URL)
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from typing import Any, Dict, Optional

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))

from tools import app_runner  # noqa: E402

TAIL = 6000


def _log_dir(ws: str) -> str:
    d = os.path.join(ws, ".factory", "logs", "tests")
    os.makedirs(d, exist_ok=True)
    return d


def ensure_env(ws: str, timeout: int = 900) -> Dict[str, Any]:
    """Create .venv (with system site-packages so pytest/playwright are
    available) and install requirements.txt when it changed."""
    req = os.path.join(ws, "requirements.txt")
    if not os.path.isfile(req):
        return {"ok": True, "python": sys.executable, "note": "no requirements.txt"}
    venv = os.path.join(ws, ".venv")
    py = app_runner.venv_python(ws)
    if py == sys.executable:
        r = subprocess.run([sys.executable, "-m", "venv", "--system-site-packages", venv],
                           capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            return {"ok": False, "python": sys.executable, "error": f"venv failed: {r.stderr[-800:]}"}
        py = app_runner.venv_python(ws)
    with open(req, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    marker = os.path.join(venv, ".factory-req-sha256")
    if os.path.isfile(marker) and open(marker).read().strip() == digest:
        return {"ok": True, "python": py, "note": "requirements unchanged"}
    r = subprocess.run([py, "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", req],
                       cwd=ws, capture_output=True, text=True, timeout=timeout)
    log = os.path.join(_log_dir(ws), "pip-install.log")
    with open(log, "w", encoding="utf-8") as f:
        f.write((r.stdout or "") + "\n" + (r.stderr or ""))
    if r.returncode != 0:
        return {"ok": False, "python": py, "error": f"pip install failed (see {log}): {r.stderr[-800:]}"}
    with open(marker, "w") as f:
        f.write(digest)
    return {"ok": True, "python": py, "note": "requirements installed"}


def parse_junit(path: str) -> Optional[Dict[str, int]]:
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return None
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    tot = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    for s in suites:
        for k in tot:
            try:
                tot[k] += int(s.get(k, 0) or 0)
            except ValueError:
                pass
    passed = tot["tests"] - tot["failures"] - tot["errors"] - tot["skipped"]
    return {"collected": tot["tests"], "passed": max(passed, 0),
            "failed": tot["failures"] + tot["errors"], "skipped": tot["skipped"]}


_JEST = re.compile(r"Tests:\s+(?:(\d+)\s+failed,\s+)?(?:\d+\s+skipped,\s+)?(?:(\d+)\s+passed,\s+)?(\d+)\s+total")


# Vitest summary "Tests  2 failed | 10 passed (12)". In a pnpm workspace every line is prefixed
# ("apps/api test:   Tests  37 passed (37)") and there is one per package: sum them all. Never
# the "Test Files  5 passed" line (found live: a 46-test run was recorded as 5).
_VITEST = re.compile(r"(?:^|[:\s])Tests\s+(?:(\d+) failed)?\s*\|?\s*(?:(\d+) passed)?", re.M)


def node_commands(code_dir: str) -> Dict[str, str]:
    """Install/test commands for a Node repo: FACTORY_CMD_* env, else pnpm/npm by lockfile."""
    pm = "pnpm" if os.path.isfile(os.path.join(code_dir, "pnpm-lock.yaml")) else "npm"
    return {"install": os.environ.get("FACTORY_CMD_INSTALL") or (
                "pnpm install --frozen-lockfile" if pm == "pnpm" else "npm install"),
            "test": os.environ.get("FACTORY_CMD_TEST") or f"{pm} test"}


def parse_text_counts(output: str) -> Optional[Dict[str, int]]:
    vs = [v for v in _VITEST.finditer(output) if v.group(1) or v.group(2)]
    if vs:  # Vitest, one summary per workspace package
        fl = sum(int(v.group(1) or 0) for v in vs)
        p = sum(int(v.group(2) or 0) for v in vs)
        return {"collected": p + fl, "passed": p, "failed": fl, "skipped": 0}
    m = _JEST.search(output)
    if m:
        failed = int(m.group(1) or 0)
        passed = int(m.group(2) or 0)
        return {"collected": int(m.group(3)), "passed": passed, "failed": failed, "skipped": 0}
    m = re.search(r"(\d+) passed", output)
    f = re.search(r"(\d+) failed", output)
    if m or f:
        p, fl = int(m.group(1)) if m else 0, int(f.group(1)) if f else 0
        return {"collected": p + fl, "passed": p, "failed": fl, "skipped": 0}
    return None


def _has_python_tests(d: str) -> bool:
    if not os.path.isdir(d):
        return False
    for root, _, files in os.walk(d):
        if any(fn.startswith("test_") and fn.endswith(".py") or fn.endswith("_test.py") for fn in files):
            return True
    return False


def _result(kind: str, cmd: str, code: int, counts: Optional[Dict[str, int]], output: str,
            log_path: str, note: str = "") -> Dict[str, Any]:
    counts = counts or {"collected": 0, "passed": 0, "failed": 0, "skipped": 0}
    failed = counts["failed"]
    if counts["collected"] == 0:
        failed = max(failed, 1)
        note = (note + "; " if note else "") + "0 tests collected (counts as failure)"
    elif code != 0 and failed == 0:
        failed = 1
        note = (note + "; " if note else "") + f"exit code {code} with no failing test reported"
    return {"kind": kind, "command": cmd, "exit_code": code, "collected": counts["collected"],
            "passed": counts["passed"], "failed": failed, "skipped": counts.get("skipped", 0),
            "ok": failed == 0 and counts["collected"] > 0, "note": note,
            "log_path": log_path, "tail": output[-TAIL:]}


def run_suite(code_dir: str, kind: str, timeout: int = 1200) -> Dict[str, Any]:
    """Run 'unit' or 'e2e' in code_dir and return parsed real results."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    log_path = os.path.join(_log_dir(code_dir), f"{kind}-{stamp}.log")
    env_res = ensure_env(code_dir)
    if not env_res["ok"]:
        with open(log_path, "w", encoding="utf-8") as f:
            f.write(env_res["error"])
        return _result(kind, "pip install -r requirements.txt", 1, None, env_res["error"], log_path,
                       "dependency installation failed")
    py = env_res["python"]
    test_dir = "tests" if kind == "unit" else "e2e"
    env = dict(os.environ, PYTHONPATH=code_dir + os.pathsep + os.environ.get("PYTHONPATH", ""),
               PYTHONDONTWRITEBYTECODE="1")
    app_started: Optional[Dict[str, Any]] = None

    pkg = os.path.join(code_dir, "package.json")
    use_npm = (kind == "unit" and not _has_python_tests(os.path.join(code_dir, "tests"))
               and os.path.isfile(pkg) and '"test"' in open(pkg, encoding="utf-8").read())
    if not use_npm and not _has_python_tests(os.path.join(code_dir, test_dir)):
        msg = f"no test files found under {test_dir}/ (expected test_*.py)"
        with open(log_path, "w", encoding="utf-8") as f:
            f.write(msg)
        return _result(kind, f"pytest {test_dir}", 5, None, msg, log_path)

    try:
        if kind == "e2e":
            fj_path = os.path.join(code_dir, "factory.json")
            app_cfg = {}
            if os.path.isfile(fj_path):
                app_cfg = json.load(open(fj_path, encoding="utf-8")).get("app") or {}
            if not app_cfg.get("start"):
                msg = "e2e needs factory.json app.start / app.health to launch the app"
                with open(log_path, "w", encoding="utf-8") as f:
                    f.write(msg)
                return _result(kind, "app start", 1, None, msg, log_path)
            app_started = app_runner.start(code_dir, app_cfg)
            if not app_started["ok"]:
                msg = "app failed to start: " + app_started["error"]
                with open(log_path, "w", encoding="utf-8") as f:
                    f.write(msg)
                return _result(kind, app_cfg["start"], 1, None, msg, log_path)
            env["APP_BASE_URL"] = app_started["base_url"]

        if use_npm:
            nc = node_commands(code_dir)
            env["CI"] = "true"
            pre = ""
            if not os.path.isdir(os.path.join(code_dir, "node_modules")):
                i = subprocess.run(nc["install"], cwd=code_dir, shell=True, capture_output=True,
                                   text=True, timeout=timeout, env=env)
                pre = f"$ {nc['install']} (exit {i.returncode})\n{(i.stdout or '')[-1500:]}{(i.stderr or '')[-1500:]}\n"
            cmd = [nc["test"]]
            r = subprocess.run(nc["test"], cwd=code_dir, shell=True, capture_output=True,
                               text=True, timeout=timeout, env=env)
            out = pre + (r.stdout or "") + "\n" + (r.stderr or "")
            counts = parse_text_counts(out)
        else:
            junit = os.path.join(_log_dir(code_dir), f"junit-{kind}-{stamp}.xml")
            cmd = [py, "-m", "pytest", test_dir, "-q", "-rfE", "-p", "no:cacheprovider",
                   f"--junitxml={junit}"]
            r = subprocess.run(cmd, cwd=code_dir, capture_output=True, text=True,
                               timeout=timeout, env=env)
            out = (r.stdout or "") + "\n" + (r.stderr or "")
            counts = parse_junit(junit) or parse_text_counts(out)
        with open(log_path, "w", encoding="utf-8") as f:
            f.write(f"$ {' '.join(cmd)}\n(exit {r.returncode})\n{out}")
            if app_started:
                f.write(f"\n[app] {app_started['base_url']} log={app_started['log']}\n")
        return _result(kind, " ".join(cmd), r.returncode, counts, out, log_path)
    except subprocess.TimeoutExpired:
        msg = f"{kind} suite timed out after {timeout}s"
        with open(log_path, "w", encoding="utf-8") as f:
            f.write(msg)
        return _result(kind, test_dir, 124, None, msg, log_path)
    finally:
        if app_started:
            app_runner.stop(code_dir)
