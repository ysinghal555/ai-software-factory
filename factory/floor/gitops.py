"""Git for the target repo: clone, factory identity, commit, push to main.

The GitHub token is sent per command as an auth header; it is never written to .git/config.
"""

from __future__ import annotations

import base64
import os
import re
import subprocess

from floor.config import Config

GIT_TIMEOUT_S = 300


def _auth(cfg: Config) -> list[str]:
    token = cfg.get("FACTORY_GITHUB_TOKEN")
    if not token:
        return []  # use the machine's git credentials / gh / SSH key
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return ["-c", f"http.extraheader=AUTHORIZATION: basic {basic}"]


def git(cfg: Config, args: list[str], cwd: str, network: bool = False) -> tuple[bool, str]:
    cmd = ["git", *(_auth(cfg) if network else []), *args]
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=GIT_TIMEOUT_S,
                           encoding="utf-8", errors="replace", check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    out = (p.stdout or "") + (p.stderr or "")
    token = cfg.get("FACTORY_GITHUB_TOKEN")
    if token:
        out = out.replace(token, "***")
    return p.returncode == 0, out[-4000:]


def clone(cfg: Config) -> tuple[bool, str]:
    dest = cfg.repo
    if os.path.isdir(os.path.join(dest, ".git")):
        return True, f"exists: {dest}"
    if not cfg.get("FACTORY_REPO_URL"):
        return False, "FACTORY_REPO_URL is empty and the target repo does not exist"
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    return git(cfg, ["clone", "--branch", cfg.get("FACTORY_GIT_BRANCH"),
                     cfg.get("FACTORY_REPO_URL"), dest], os.path.dirname(dest), network=True)


def set_identity(cfg: Config) -> None:
    git(cfg, ["config", "user.name", cfg.get("FACTORY_GIT_NAME")], cfg.repo)
    git(cfg, ["config", "user.email", cfg.get("FACTORY_GIT_EMAIL")], cfg.repo)


def diff(cfg: Config) -> str:
    """Uncommitted changes including new files."""
    git(cfg, ["add", "-A", "--intent-to-add"], cfg.repo)
    return git(cfg, ["diff", "HEAD"], cfg.repo)[1]


def has_changes(cfg: Config) -> bool:
    return bool(git(cfg, ["status", "--porcelain"], cfg.repo)[1].strip())


def commit_all(cfg: Config, message: str) -> tuple[bool, str]:
    set_identity(cfg)
    git(cfg, ["add", "-A"], cfg.repo)
    if not git(cfg, ["diff", "--cached", "--quiet"], cfg.repo)[0]:
        return git(cfg, ["commit", "-m", message], cfg.repo)
    return True, "nothing to commit"


def push(cfg: Config) -> tuple[bool, str]:
    branch = cfg.get("FACTORY_GIT_BRANCH")
    ok, out = git(cfg, ["pull", "--rebase", "origin", branch], cfg.repo, network=True)
    if not ok:
        git(cfg, ["rebase", "--abort"], cfg.repo)
        return False, out
    return git(cfg, ["push", "origin", f"HEAD:{branch}"], cfg.repo, network=True)


def revert_uncommitted(cfg: Config) -> None:
    """Drop uncommitted edits (ignored files and factory-logs kept)."""
    git(cfg, ["checkout", "--", "."], cfg.repo)
    git(cfg, ["clean", "-fd", "-e", "factory-logs"], cfg.repo)


def owner_repo(cfg: Config) -> tuple[str, str] | None:
    url = cfg.get("FACTORY_REPO_URL") or git(cfg, ["remote", "get-url", "origin"], cfg.repo)[1]
    m = re.search(r"github\.com[:/]([^/]+)/([^/\s]+?)(?:\.git)?/?\s*$", url.strip())
    return (m.group(1), m.group(2)) if m else None
