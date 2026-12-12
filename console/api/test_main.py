"""API tests against a temp copy of the factory DB; builds use a fake launcher."""
import shutil
import sqlite3
import subprocess

import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = tmp_path / "factory.db"
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE projects (project_id TEXT PRIMARY KEY, name TEXT, problem_statement TEXT, status TEXT,
            current_phase TEXT, repo_path TEXT, workspace_path TEXT, created_at TEXT, updated_at TEXT);
        CREATE TABLE phases (project_id TEXT, phase TEXT, status TEXT, started_at TEXT, completed_at TEXT, evidence TEXT);
        CREATE TABLE tasks (task_id TEXT, project_id TEXT, status TEXT);
        CREATE TABLE quality_gate_results (project_id TEXT, gate TEXT, passed INTEGER);
        CREATE TABLE test_results (result_id TEXT, project_id TEXT, task_id TEXT, suite TEXT, passed INTEGER,
            failed INTEGER, output TEXT, ran_at TEXT);
    """)
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "delivery.json").write_text('{"verdict": "PASS"}')
    conn.execute("INSERT INTO projects VALUES ('proj_0123456789','Todo','p','delivered','delivery',NULL,?, '1','1')", (str(ws),))
    conn.execute("INSERT INTO tasks VALUES ('T-1','proj_0123456789','complete')")
    conn.commit()
    conn.close()
    monkeypatch.setattr(main, "DB_PATH", db)
    monkeypatch.setattr(main, "LOG_DIR", tmp_path / "logs")
    main.BUILDS.clear()
    return TestClient(main.app)


@pytest.fixture
def fake_popen(monkeypatch):
    calls = []
    real_popen = subprocess.Popen

    def fake(cmd, env, stdout, **kw):
        calls.append({"cmd": cmd, "env": env})
        stdout.write(b"Project proj_abcdef0123 is READY\n")
        return real_popen(["python", "-c", "pass"])

    monkeypatch.setattr(main.subprocess, "Popen", fake)
    return calls


def test_models(client):
    r = client.get("/api/models")
    assert r.status_code == 200 and r.json()["default"] in r.json()["models"]


def test_list_and_get_project(client):
    rows = client.get("/api/projects").json()
    assert rows[0]["project_id"] == "proj_0123456789" and rows[0]["tasks_done"] == 1
    d = client.get("/api/projects/proj_0123456789").json()
    assert d["delivery"] == {"verdict": "PASS"} and len(d["tasks"]) == 1


def test_unknown_project_404(client):
    assert client.get("/api/projects/proj_nope").status_code == 404


QWEN = "buildathon/qwen3-coder-next"


def test_build_uses_given_key_and_model_without_leaking(client, fake_popen):
    r = client.post("/api/builds", json={"problem": "Build a todo app", "model": QWEN, "api_key": "secret-key"})
    assert r.status_code == 202
    assert "secret-key" not in r.text
    env = fake_popen[0]["env"]
    assert env["BUILDATHON_LLM_API_KEY"] == "secret-key" and env["FACTORY_MODEL"] == QWEN
    assert fake_popen[0]["cmd"][-4:] == ["run", "--model", QWEN, "Build a todo app"]
    log = client.get(f"/api/builds/{r.json()['build_id']}/log").json()
    assert log["project_id"] == "proj_abcdef0123" and "secret-key" not in str(log)


def test_build_rejects_unknown_model(client, fake_popen):
    r = client.post("/api/builds", json={"problem": "Build x app", "model": "evil/model", "api_key": "k"})
    assert r.status_code == 422 and not fake_popen


def test_build_without_any_key(client, fake_popen, monkeypatch):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("BUILDATHON_LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)  # key of the default model
    r = client.post("/api/builds", json={"problem": "Build x app"})
    assert r.status_code == 422 and not fake_popen


def test_change_request(client, fake_popen, monkeypatch):
    recorded = []
    monkeypatch.setattr(main.subprocess, "run", lambda cmd, **kw: recorded.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    r = client.post("/api/projects/proj_0123456789/change", json={"request": "Add due dates", "api_key": "k"})
    assert r.status_code == 202
    assert recorded[0][-4:] == ["change", "--project", "proj_0123456789", "Add due dates"]
    assert "--resume" in fake_popen[0]["cmd"] and "proj_0123456789" in fake_popen[0]["cmd"]
    assert client.post("/api/projects/proj_nope/change", json={"request": "Add due dates", "api_key": "k"}).status_code == 404


def test_default_model_is_the_factory_configured_model():
    import json as _j
    cfg = _j.loads((main.FACTORY_ROOT / "factory" / "config.json").read_text(encoding="utf-8"))
    assert main.MODELS[0] == cfg["model"]


def test_build_without_push_uses_local_only_config(client, fake_popen):
    client.post("/api/builds", json={"problem": "Build a todo app", "api_key": "k"})
    cfg = fake_popen[0]["env"]["FACTORY_CONFIG"]
    assert main.json.loads(open(cfg).read())["git"]["enabled"] is False


def test_build_with_push_uses_real_config(client, fake_popen, monkeypatch):
    monkeypatch.delenv("FACTORY_CONFIG", raising=False)
    client.post("/api/builds", json={"problem": "Build a todo app", "api_key": "k", "push": True})
    assert "FACTORY_CONFIG" not in fake_popen[0]["env"]


def test_app_start_without_factory_json_409(client):
    assert client.post("/api/projects/proj_0123456789/app/start").status_code == 409


def test_app_start_runs_and_stops(client, tmp_path):
    ws = tmp_path / "ws"
    (ws / "factory.json").write_text(main.json.dumps({"app": {
        "start": "{python} -m http.server {port} --bind 127.0.0.1", "health": "/", "url": "/"}}))
    r = client.post("/api/projects/proj_0123456789/app/start")
    try:
        assert r.status_code == 200 and r.json()["running"] and r.json()["url"].startswith("http://127.0.0.1:")
    finally:
        assert client.post("/api/projects/proj_0123456789/app/stop").json() == {"running": False}


def test_project_log_survives_restart(client, fake_popen):
    client.post("/api/builds", json={"problem": "Build a todo app", "api_key": "k"})
    main.BUILDS.clear()  # console restarted
    r = client.get("/api/projects/proj_abcdef0123/log")
    assert r.status_code == 200 and "proj_abcdef0123" in r.json()["text"]
