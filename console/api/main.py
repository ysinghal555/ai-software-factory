"""Factory console API: start builds, list projects, stream logs. No auth (local use)."""
import json
import os
import re
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

FACTORY_ROOT = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.environ.get("FACTORY_DB", FACTORY_ROOT / "factory" / "state" / "factory.db"))
LOG_DIR = FACTORY_ROOT / "console" / "logs"
WEB_DIST = FACTORY_ROOT / "console" / "web" / "dist"
CLI = FACTORY_ROOT / "factory" / "core" / "cli.py"
# OpenCode provider/model ids (see opencode.jsonc) and the env var each provider reads its key from
MODELS = [
    "nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b",
    "buildathon/qwen3-coder-next",
    "nvidia/nvidia/nemotron-3.5-lightning-30b-a3b",
    "nvidia/nvidia/nemotron-3-ultra-550b-a55b",
    "nvidia/z-ai/glm-5.3-flash",
]
KEY_ENV = {"nvidia": "NVIDIA_API_KEY", "buildathon": "BUILDATHON_LLM_API_KEY"}
PROJECT_ID_RE = re.compile(r"proj_[0-9a-f]{10}")

# build_id -> {"proc", "log", "kind", "project_id"}; in memory only, never holds the key
BUILDS: dict[str, dict] = {}

app = FastAPI(title="Factory Console API")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class BuildIn(BaseModel):
    problem: str = Field(min_length=5, max_length=20000)
    model: str = MODELS[0]
    api_key: str | None = None


class ChangeIn(BaseModel):
    request: str = Field(min_length=5, max_length=20000)
    model: str = MODELS[0]
    api_key: str | None = None


def _db() -> sqlite3.Connection:
    if not DB_PATH.exists():
        raise HTTPException(503, "Factory state DB not found; run cli.py init first")
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _rows(conn, sql, *args) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, args)]


def _key_env(model: str) -> str:
    return KEY_ENV.get(model.split("/", 1)[0], "NVIDIA_API_KEY")


def _launch(args: list[str], model: str, api_key: str | None, kind: str, project_id: str | None = None) -> dict:
    """Run `cli.py <args>` in the background with model and key set for the child only."""
    if model not in MODELS:
        raise HTTPException(422, f"Unknown model; choose one of {MODELS}")
    key_env = _key_env(model)
    key = api_key or os.environ.get(key_env)
    if not key:
        raise HTTPException(422, f"No API key given and {key_env} is not set on the server")
    env = dict(os.environ, FACTORY_MODEL=model, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    env[key_env] = key
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    build_id = uuid.uuid4().hex[:12]
    log_path = LOG_DIR / f"{build_id}.log"
    cmd = [sys.executable, str(CLI), *args]
    with open(log_path, "wb") as log:
        proc = subprocess.Popen(cmd, cwd=FACTORY_ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    BUILDS[build_id] = {"proc": proc, "log": log_path, "kind": kind, "project_id": project_id, "model": model}
    return {"build_id": build_id, "kind": kind, "model": model, "project_id": project_id}


def _build_info(build_id: str, b: dict) -> dict:
    if not b["project_id"] and b["log"].exists():
        m = PROJECT_ID_RE.search(b["log"].read_text(errors="replace"))
        if m:
            b["project_id"] = m.group(0)
    code = b["proc"].poll()
    return {"build_id": build_id, "kind": b["kind"], "model": b["model"], "project_id": b["project_id"],
            "running": code is None, "exit_code": code}


@app.get("/api/models")
def models():
    keys = {m: bool(os.environ.get(_key_env(m))) for m in MODELS}
    return {"models": MODELS, "default": MODELS[0], "server_key_set": keys}


@app.post("/api/builds", status_code=202)
def start_build(body: BuildIn):
    return _launch(["run", "--model", body.model, body.problem.strip()], body.model, body.api_key, "build")


@app.get("/api/builds")
def list_builds():
    return [_build_info(i, b) for i, b in reversed(BUILDS.items())]


@app.get("/api/builds/{build_id}/log")
def build_log(build_id: str, offset: int = 0):
    b = BUILDS.get(build_id)
    if not b:
        raise HTTPException(404, "Unknown build")
    return {**_build_info(build_id, b), **_read_log(b["log"], offset)}


def _read_log(path: Path, offset: int) -> dict:
    if not path.exists():
        return {"text": "", "offset": 0}
    data = path.read_bytes()
    return {"text": data[offset:].decode("utf-8", errors="replace"), "offset": len(data)}


@app.get("/api/projects")
def list_projects():
    with _db() as conn:
        return _rows(conn, """
            SELECT p.project_id, p.name, p.status, p.current_phase, p.updated_at,
                   (SELECT COUNT(*) FROM tasks t WHERE t.project_id = p.project_id) AS tasks_total,
                   (SELECT COUNT(*) FROM tasks t WHERE t.project_id = p.project_id AND t.status = 'complete') AS tasks_done
            FROM projects p ORDER BY p.created_at DESC""")


@app.get("/api/projects/{project_id}")
def get_project(project_id: str):
    with _db() as conn:
        rows = _rows(conn, "SELECT * FROM projects WHERE project_id = ?", project_id)
        if not rows:
            raise HTTPException(404, "Unknown project")
        project = rows[0]
        detail = {
            "project": project,
            "phases": _rows(conn, "SELECT phase, status, started_at, completed_at FROM phases WHERE project_id = ?", project_id),
            "tasks": _rows(conn, "SELECT * FROM tasks WHERE project_id = ?", project_id),
            "quality_gates": _rows(conn, "SELECT * FROM quality_gate_results WHERE project_id = ?", project_id),
            "tests": _rows(conn, "SELECT result_id, task_id, suite, passed, failed, ran_at FROM test_results WHERE project_id = ?", project_id),
        }
    delivery = Path(project["workspace_path"] or "") / "delivery.json"
    detail["delivery"] = json.loads(delivery.read_text()) if delivery.is_file() else None
    return detail


@app.get("/api/projects/{project_id}/log")
def project_log(project_id: str, offset: int = 0):
    """Log of the newest console build tied to this project."""
    for build_id, b in reversed(BUILDS.items()):
        if _build_info(build_id, b)["project_id"] == project_id:
            return {**_build_info(build_id, b), **_read_log(b["log"], offset)}
    raise HTTPException(404, "No console build log for this project")


@app.post("/api/projects/{project_id}/change", status_code=202)
def change(project_id: str, body: ChangeIn):
    get_project(project_id)  # 404 if unknown
    # Record the change, then resume the run so the factory works it in
    args = ["change", "--project", project_id, body.request.strip()]
    rec = subprocess.run([sys.executable, str(CLI), *args], cwd=FACTORY_ROOT, capture_output=True, text=True)
    if rec.returncode != 0:
        raise HTTPException(500, f"Change not recorded: {(rec.stderr or rec.stdout)[-500:]}")
    return _launch(["run", "--resume", "--project", project_id, "--model", body.model],
                   body.model, body.api_key, "change", project_id)


# Built UI served from the same port when present
if WEB_DIST.is_dir():
    app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 8765)
