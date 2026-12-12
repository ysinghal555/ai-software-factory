"""Settings from <factory root>/.env (and real env vars, which win). Stdlib only."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

FACTORY_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STATE_DIR = os.path.join(FACTORY_ROOT, "factory", "state")

DEFAULTS: dict[str, str] = {
    # Progress board
    "FACTORY_REPORT_URL": "",
    "FACTORY_REPORT_TOKEN": "",
    "FACTORY_REPORT_INTERVAL_S": "60",
    "FACTORY_REPORT_TIMEOUT_S": "5",
    "FACTORY_REPORT_RATE_PER_MIN": "28",
    "FACTORY_REPORT_DONE_RETRIES": "5",
    "FACTORY_REPORT_LINK_REPO": "",
    "FACTORY_REPORT_LINK_DEPLOY": "",
    "FACTORY_COUNT_RESTART_AS_INTERVENTION": "true",
    # Target repo
    "FACTORY_REPO_URL": "",
    "FACTORY_GITHUB_TOKEN": "",
    "FACTORY_TARGET_REPO": os.path.join(FACTORY_ROOT, "workspaces", "target"),
    "FACTORY_GIT_BRANCH": "main",
    "FACTORY_GIT_NAME": "factory-bot",
    "FACTORY_GIT_EMAIL": "factory-bot@users.noreply.github.com",
    "FACTORY_PUSH": "true",
    "FACTORY_FRESH_CLONE_CHECK": "true",
    # Target commands (empty = detect from package.json)
    "FACTORY_CMD_INSTALL": "",
    "FACTORY_CMD_DB_RESET": "",
    "FACTORY_CMD_TYPECHECK": "",
    "FACTORY_CMD_TEST": "",
    "FACTORY_CMD_BUILD": "",
    "FACTORY_CHECK_TIMEOUT_S": "1200",
    # Browser check
    "FACTORY_APP_URL": "",
    "FACTORY_CMD_APP_START": "",
    "FACTORY_BROWSER_PATHS": "/",
    # UI kit private registry (token lives in ~/.npmrc, never here)
    "FACTORY_NPM_SCOPE": "",
    "FACTORY_NPM_REGISTRY": "",
    "FACTORY_CMD_UI_LINT": "",
    # Humans
    "FACTORY_HUMAN_TIMEOUT_S": "120",
    # Issues
    "FACTORY_ISSUE_POLL_S": "60",
    # Model (used by run-factory.ps1 for OpenCode)
    "FACTORY_OPENCODE_MODEL": "",
}

STAGES = ["setup", "discovery", "analysis", "architecture", "planning", "implementation",
          "review", "qa", "validation", "ship", "issues"]


def _read_dotenv(path: str) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        with open(path, encoding="utf-8") as fh:
            for raw in fh:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                val = val.strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":  # noqa: PLR2004
                    val = val[1:-1]
                values[key.strip()] = val
    except OSError:
        pass
    return values


@dataclass
class Config:
    values: dict[str, str] = field(default_factory=dict)

    def get(self, key: str) -> str:
        return self.values.get(key, DEFAULTS.get(key, ""))

    def int(self, key: str) -> int:
        try:
            return int(float(self.get(key)))
        except ValueError:
            return int(float(DEFAULTS.get(key, "0") or 0))

    def float(self, key: str) -> float:
        try:
            return float(self.get(key))
        except ValueError:
            return float(DEFAULTS.get(key, "0") or 0)

    def bool(self, key: str) -> bool:
        return self.get(key).strip().lower() in ("1", "true", "yes", "on")

    @property
    def repo(self) -> str:
        return os.path.abspath(self.get("FACTORY_TARGET_REPO"))


def load(env_file: str | None = None) -> Config:
    """.env values, overridden by real environment variables."""
    values = dict(DEFAULTS)
    values.update(_read_dotenv(env_file or os.path.join(FACTORY_ROOT, ".env")))
    dotenv = _read_dotenv(env_file or os.path.join(FACTORY_ROOT, ".env"))
    for key in DEFAULTS:
        if os.environ.get(key):
            values[key] = os.environ[key]
    # One board config: fall back to the main reporter's FACTORY_FLOOR_* names
    for ours, theirs in (("FACTORY_REPORT_URL", "FACTORY_FLOOR_URL"),
                         ("FACTORY_REPORT_TOKEN", "FACTORY_FLOOR_TOKEN")):
        if not values.get(ours):
            values[ours] = os.environ.get(theirs) or dotenv.get(theirs, "")
    return Config(values)
