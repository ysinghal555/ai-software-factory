"""Factory configuration and filesystem layout.

Single source for paths and non-secret settings. Paths are resolved from the
factory's own location (not the current working directory), so every command
behaves the same no matter where it is launched from.

Environment overrides:
  FACTORY_HOME    - factory root (tests use a temp dir)
  FACTORY_DB      - state DB path
  FACTORY_CONFIG  - alternate config.json
  FACTORY_MODEL   - model for this run (provider/model, any OpenCode provider)
"""

from __future__ import annotations

import copy
import json
import os
from typing import Any, Dict, Optional

_CORE_DIR = os.path.dirname(os.path.abspath(__file__))
_PACKAGE_DIR = os.path.dirname(_CORE_DIR)          # .../factory
_DEFAULT_ROOT = os.path.dirname(_PACKAGE_DIR)       # .../ai-software-factory

DEFAULTS: Dict[str, Any] = {
    "model": "openrouter/deepseek/deepseek-v4.1-flash",
    "fallback_models": ["openrouter/z-ai/glm-5.3-flash", "nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b",
                        "nvidia/mistralai/mistral-large-4-1t-a52b", "nvidia/minimaxai/minimax-m3.1-flash",
                        "buildathon/qwen3-coder-next"],
    "supervisor": {
        "max_iterations": 120,
        "max_wall_clock_minutes": 300,
        "iteration_timeout_minutes": 45,
        "stall_iterations": 4,
        "provider_retry_attempts": 4,
        "provider_retry_base_seconds": 15,
        "human_wait_minutes": 120,
    },
    "limits": {
        "max_task_attempts": 3,
        "max_review_cycles": 3,
        "max_defect_fix_attempts": 3,
        "max_validation_attempts": 3,
    },
    "reporting": {
        "enabled": True,
        "url_env": "FACTORY_FLOOR_URL",
        "token_env": "FACTORY_FLOOR_TOKEN",
        "interval_seconds": 60,
        "timeout_seconds": 5,
        "max_messages_per_minute": 25,
        "inactivity_blocked_minutes": 20,
    },
    "links": {"repo": None, "deploy": None},
    "git": {
        "enabled": False,
        "owner": None,
        "private": True,
        "auto_commit": True,
        "auto_push": True,
        "author_name": "ai-software-factory",
        "author_email": "factory@localhost",
        "default_branch": "main",
    },
}


def factory_root() -> str:
    return os.environ.get("FACTORY_HOME") or _DEFAULT_ROOT


def package_dir() -> str:
    return _PACKAGE_DIR


def state_dir() -> str:
    d = os.path.join(factory_root(), "factory", "state")
    os.makedirs(d, exist_ok=True)
    return d


def db_path() -> str:
    return os.environ.get("FACTORY_DB") or os.path.join(state_dir(), "factory.db")


def workspaces_dir() -> str:
    return os.path.join(factory_root(), "workspaces")


def cli_path() -> str:
    return os.path.join(_CORE_DIR, "cli.py")


def _deep_merge(base: Dict[str, Any], over: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if k.startswith("_"):
            continue
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path: Optional[str] = None) -> Dict[str, Any]:
    path = path or os.environ.get("FACTORY_CONFIG") or os.path.join(
        factory_root(), "factory", "config.json")
    data: Dict[str, Any] = {}
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    cfg = _deep_merge(DEFAULTS, data)
    if os.environ.get("FACTORY_MODEL"):
        cfg["model"] = os.environ["FACTORY_MODEL"]
    return cfg


def resolve_model(cli_model: Optional[str] = None, cfg: Optional[Dict[str, Any]] = None) -> str:
    """--model flag > FACTORY_MODEL env > config.json."""
    if cli_model:
        return cli_model
    cfg = cfg or load_config()
    return cfg["model"]


def opencode_bin() -> str:
    """Absolute path of the opencode executable.

    On Windows the npm launcher is a .cmd shim; passing long multi-line prompts
    through cmd.exe corrupts quotes, %, &, | and newlines. The shim's target
    (a native opencode.exe) is resolved and used directly instead.
    """
    import re
    import shutil
    env = os.environ.get("OPENCODE_BIN")
    if env:
        return env
    found = shutil.which("opencode") or "opencode"
    if found.lower().endswith(".cmd") and os.path.isfile(found):
        try:
            text = open(found, encoding="utf-8", errors="replace").read()
            m = re.search(r'"%dp0%\\?([^"]+\.exe)"', text)
            if m:
                exe = os.path.normpath(os.path.join(os.path.dirname(found), m.group(1).lstrip("\\")))
                if os.path.isfile(exe):
                    return exe
        except OSError:
            pass
    return found


def opencode_cmd() -> str:
    """Resolved path of the opencode CLI (handles the npm .cmd shim on Windows)."""
    import shutil
    return shutil.which("opencode") or "opencode"
