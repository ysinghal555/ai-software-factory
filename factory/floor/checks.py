"""Target repo commands: install, DB reset, type check, tests, build; baseline and fresh clone."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field

from floor import config as cfgmod
from floor import gitops
from floor.config import Config

SCRIPT_CANDIDATES: dict[str, list[str]] = {
    "typecheck": ["typecheck", "type-check", "types", "tsc", "check-types"],
    "test": ["test", "test:all", "test:ci"],
    "build": ["build"],
    "db_reset": ["db:reset", "db:setup", "db:seed", "db:migrate"],
}


@dataclass
class Result:
    command: str
    ok: bool
    output: str


@dataclass
class Report:
    results: dict[str, Result] = field(default_factory=dict)

    def failed(self) -> list[str]:
        return [k for k, r in self.results.items() if not r.ok]

    def markdown(self) -> str:
        return "\n\n".join(
            f"## {k}: {'PASS' if r.ok else 'FAIL'}\n`{r.command}`\n```\n{r.output[-2000:]}\n```"
            for k, r in self.results.items()) or "No checks configured."


def run(cmd: str, cwd: str, timeout_s: int) -> Result:
    try:
        p = subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True,  # noqa: S602
                           timeout=timeout_s, encoding="utf-8", errors="replace", check=False)
    except subprocess.TimeoutExpired:
        return Result(cmd, False, f"timed out after {timeout_s}s")
    return Result(cmd, p.returncode == 0, ((p.stdout or "") + (p.stderr or ""))[-6000:])


def commands(repo: str, cfg: Config) -> dict[str, str]:
    """.env wins; otherwise package.json scripts via pnpm / npm."""
    try:
        with open(os.path.join(repo, "package.json"), encoding="utf-8") as fh:
            scripts = json.load(fh).get("scripts", {}) or {}
    except (OSError, json.JSONDecodeError):
        scripts = {}
    pnpm = any(os.path.exists(os.path.join(repo, f))
               for f in ("pnpm-lock.yaml", "pnpm-workspace.yaml"))
    runner = "pnpm" if pnpm else "npm run"
    found = {k: next((f"{runner} {n}" for n in names if n in scripts), "")
             for k, names in SCRIPT_CANDIDATES.items()}
    install = ("pnpm install --frozen-lockfile" if pnpm else
               "npm ci" if os.path.exists(os.path.join(repo, "package-lock.json")) else
               "npm install" if scripts else "")
    return {
        "install": cfg.get("FACTORY_CMD_INSTALL") or install,
        "db_reset": cfg.get("FACTORY_CMD_DB_RESET") or found["db_reset"],
        "typecheck": cfg.get("FACTORY_CMD_TYPECHECK") or found["typecheck"],
        "test": cfg.get("FACTORY_CMD_TEST") or found["test"],
        "build": cfg.get("FACTORY_CMD_BUILD") or found["build"],
    }


def prepare_env(repo: str, cfg: Config) -> list[str]:
    """The README's one-time steps, done by the factory (found live: setup failed because pnpm
    was missing, .env did not exist and the database container was not started):
    the declared package manager, .env from .env.example, and the repo's db:up script."""
    import shutil
    notes: list[str] = []
    try:
        with open(os.path.join(repo, "package.json"), encoding="utf-8") as fh:
            pkg = json.load(fh)
    except (OSError, json.JSONDecodeError):
        pkg = {}
    pm = str(pkg.get("packageManager") or "")
    if pm.startswith("pnpm@") and not shutil.which("pnpm"):
        r = run(f"npm install -g {pm.split('+')[0]}", repo, cfg.int("FACTORY_CHECK_TIMEOUT_S"))
        notes.append(f"installed {pm.split('+')[0]}: {'ok' if r.ok else 'FAILED'}")
    env, example = os.path.join(repo, ".env"), os.path.join(repo, ".env.example")
    if os.path.isfile(example) and not os.path.isfile(env):
        shutil.copyfile(example, env)
        notes.append(".env created from .env.example")
    scripts = pkg.get("scripts") or {}
    if "db:up" in scripts:
        runner = "pnpm" if pm.startswith("pnpm") or os.path.exists(os.path.join(repo, "pnpm-lock.yaml")) else "npm run"
        r = run(f"{runner} db:up", repo, cfg.int("FACTORY_CHECK_TIMEOUT_S"))
        notes.append(f"db:up: {'ok' if r.ok else 'FAILED ' + r.output[-200:]}")
    return notes


def run_gates(repo: str, cfg: Config) -> Report:
    """Type check, tests, build: what must pass before every push."""
    cmds = commands(repo, cfg)
    rep = Report()
    for name in ("typecheck", "test", "build"):
        if cmds[name]:
            rep.results[name] = run(cmds[name], repo, cfg.int("FACTORY_CHECK_TIMEOUT_S"))
    return rep


def count_tests(output: str) -> tuple[int, int]:
    """Vitest/Jest 'Tests  41 passed | 3 failed' (summed over workspaces)."""
    passed = failed = 0
    for line in output.splitlines():
        if re.search(r"\bTests?\b", line):
            p = re.search(r"(\d+)\s+passed", line)
            f = re.search(r"(\d+)\s+failed", line)
            passed += int(p.group(1)) if p else 0
            failed += int(f.group(1)) if f else 0
    return passed, failed


def baseline_path() -> str:
    return os.path.join(cfgmod.STATE_DIR, "baseline.json")


def save_baseline(failed: list[str]) -> None:
    os.makedirs(cfgmod.STATE_DIR, exist_ok=True)
    with open(baseline_path(), "w", encoding="utf-8") as fh:
        json.dump({"failed_before_changes": failed}, fh)


def load_baseline() -> list[str]:
    try:
        with open(baseline_path(), encoding="utf-8") as fh:
            data: list[str] = json.load(fh).get("failed_before_changes", [])
            return data
    except (OSError, json.JSONDecodeError):
        return []


def new_failures(rep: Report) -> list[str]:
    """Failures not already failing before the factory changed anything."""
    before = set(load_baseline())
    return [k for k in rep.failed() if k not in before]


def fresh_clone(cfg: Config) -> str:
    """Rule: main must work from a fresh clone (install, DB reset, test, build)."""
    tmp = tempfile.mkdtemp(prefix="factory-fresh-")
    dest = os.path.join(tmp, "clone")
    try:
        ok, out = gitops.git(cfg, ["clone", "--quiet", cfg.repo, dest], tmp)
        if not ok:
            return f"clone failed: {out[-300:]}"
        prepare_env(dest, cfg)
        cmds = commands(dest, cfg)
        for name in ("install", "db_reset"):
            if cmds[name]:
                r = run(cmds[name], dest, cfg.int("FACTORY_CHECK_TIMEOUT_S"))
                if not r.ok:
                    return f"{name} failed: {r.output[-300:]}"
        bad = new_failures(run_gates(dest, cfg))
        return "pass" if not bad else f"failing in fresh clone: {bad}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
