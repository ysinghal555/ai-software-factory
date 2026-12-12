"""New GitHub issues (REST with FACTORY_GITHUB_TOKEN, else the gh CLI). Handled ones are remembered."""

from __future__ import annotations

import json
import os
import subprocess
import urllib.request
from typing import Any

from floor import config as cfgmod
from floor import gitops
from floor.config import Config


def _handled_path() -> str:
    return os.path.join(cfgmod.STATE_DIR, "handled_issues.json")


def handled() -> set[int]:
    try:
        with open(_handled_path(), encoding="utf-8") as fh:
            return set(json.load(fh))
    except (OSError, json.JSONDecodeError):
        return set()


def mark_handled(number: int) -> None:
    done = handled() | {number}
    os.makedirs(cfgmod.STATE_DIR, exist_ok=True)
    with open(_handled_path(), "w", encoding="utf-8") as fh:
        json.dump(sorted(done), fh)


def open_issues(cfg: Config) -> list[dict[str, Any]]:
    """Open issues (no PRs), oldest first; [] on any error."""
    ref = gitops.owner_repo(cfg)
    if not ref:
        return []
    owner, name = ref
    token = cfg.get("FACTORY_GITHUB_TOKEN")
    try:
        if token:
            req = urllib.request.Request(
                f"https://api.github.com/repos/{owner}/{name}/issues?state=open&per_page=100",
                headers={"Authorization": f"Bearer {token}",
                         "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = [i for i in json.load(r) if "pull_request" not in i]
        else:
            p = subprocess.run(["gh", "issue", "list", "--repo", f"{owner}/{name}", "--state",
                                "open", "--json", "number,title,body", "--limit", "100"],
                               capture_output=True, text=True, timeout=30, check=True)
            raw = json.loads(p.stdout or "[]")
    except Exception:
        return []
    items = [{"number": int(i["number"]), "title": i.get("title") or "",
              "body": i.get("body") or ""} for i in raw]
    return sorted(items, key=lambda i: i["number"])


def new_issues(cfg: Config) -> list[dict[str, Any]]:
    seen = handled()
    return [i for i in open_issues(cfg) if i["number"] not in seen]
