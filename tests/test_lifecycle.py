"""End-to-end test of the deterministic state machine (no LLM).

A scripted "agent" plays every specialist role by writing files and calling
the factory's evidence API exactly as a model would. Everything else is real:
gates, pytest runs, a real browser (Playwright e2e + crawler), git commits
pushed to a local bare remote, Factory Floor messages to a mock server, and
the hash-chained audit log.

The scenario deliberately reproduces the bug that escaped the old factory:
the frontend task ships a button that is never wired (and the per-task
reviewer misses it). The factory must catch it in QA, route a fix, verify the
fix, and only then deliver. It also checks that:
  - invalid names, incomplete requirements, reviewer edits, early delivery are refused;
  - a code change after QA sends the project back to QA (regression);
  - Floor gets pipeline first, stage changes, exactly one `done`, nothing after it;
  - commits are incremental (per phase / task / fix) and pushed.
"""

from __future__ import annotations

import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "factory"))

try:
    import playwright  # noqa: F401
    HAVE_PW = True
except ImportError:
    HAVE_PW = False

PROBLEM = "A small web page to add short notes and see the list of notes saved on the server."

APP_PY = r'''
import argparse, json, os
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from notes import make_note

HERE = os.path.dirname(os.path.abspath(__file__))
NOTES = []

class H(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/api/health":
            return self._send(200, {"status": "ok"})
        if self.path == "/api/notes":
            return self._send(200, NOTES)
        if self.path in ("/", "/index.html"):
            return self._send(200, open(os.path.join(HERE, "static", "index.html"), "rb").read(), "text/html")
        if self.path == "/app.js":
            return self._send(200, open(os.path.join(HERE, "static", "app.js"), "rb").read(),
                              "application/javascript")
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/api/notes":
            return self._send(404, {"error": "not found"})
        n = int(self.headers.get("Content-Length", 0))
        try:
            note = make_note(json.loads(self.rfile.read(n) or b"{}").get("text"))
        except ValueError as e:
            return self._send(400, {"error": str(e)})
        NOTES.append(note)
        return self._send(201, note)

    def log_message(self, *a):
        pass

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ThreadingHTTPServer(("127.0.0.1", ap.parse_args().port), H).serve_forever()
'''

NOTES_PY = '''
def make_note(text):
    text = (text or "").strip()
    if not text:
        raise ValueError("text required")
    return {"text": text[:200]}
'''

UNIT_TEST = '''
import pytest
from notes import make_note

def test_make_note_ok():
    assert make_note(" hi ") == {"text": "hi"}

def test_make_note_empty_rejected():
    with pytest.raises(ValueError):
        make_note("  ")

def test_make_note_truncates():
    assert len(make_note("x" * 500)["text"]) == 200
'''

INDEX_HTML = '''<!doctype html><html><head><title>Notes</title></head><body>
<h1>Notes</h1>
<input id="note-input" placeholder="Write a note">
<button id="add-btn" type="button">Add note</button>
<ul id="notes"></ul>
<script src="/app.js"></script></body></html>
'''

BUGGY_JS = '''const input = document.getElementById('note-input');
const addBtn = document.getElementById('add-btn');
const list = document.getElementById('notes');
async function load() {
  const r = await fetch('/api/notes');
  const data = await r.json();
  list.innerHTML = '';
  data.forEach(n => { const li = document.createElement('li'); li.textContent = n.text; list.appendChild(li); });
}
load();
'''

FIXED_JS = BUGGY_JS + '''addBtn.addEventListener('click', async () => {
  const r = await fetch('/api/notes', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                      body: JSON.stringify({text: input.value})});
  if (r.ok) { input.value = ''; load(); }
});
'''

E2E_TEST = '''
def test_add_note_calls_api_and_shows_it(page, base_url):
    page.set_default_timeout(5000)
    page.goto(base_url + "/")
    page.fill("#note-input", "buy milk")
    with page.expect_request(lambda r: r.url.endswith("/api/notes") and r.method == "POST"):
        page.click("#add-btn")
    page.wait_for_selector("li:has-text('buy milk')")
'''

REQUIREMENTS_MD = """# Requirements - Quick notes

**Interface:** web-ui

## Problem Statement (verbatim)
> {problem}

## Requirements

### REQ-001: Add a note
- Classification: CONFIRMED
- Acceptance Criteria:
  - POST /api/notes with text stores the note and returns 201
  - Empty text is rejected with 400

### REQ-002: See the list of notes
- Classification: CONFIRMED
- Acceptance Criteria:
  - The page lists all saved notes
  - Clicking "Add note" sends the note to the server and shows it in the list

{ui}
{trace}
"""

UI_SECTION = "## UI Workflows\n1. WF-1: type a note -> click 'Add note' -> POST /api/notes -> note appears\n"
TRACE_SECTION = "## Traceability\n| REQ | clause |\n|---|---|\n| REQ-001 | add short notes |\n| REQ-002 | see the list |\n"

SCENARIOS = """# Scenarios
## REQ-001
- Positive: add "hi"
- Negative: empty text -> 400
- Boundary: 500 chars truncated to 200
- Failure: server down -> error shown
## REQ-002
- Positive: list shows notes
- Negative: none saved -> empty list
- Boundary: many notes
- Failure: list request fails
"""

ARCH = """# Architecture
## Overview
stdlib http.server + vanilla JS.
## Components
app.py, notes.py, static/.
## Interfaces
GET/POST /api/notes, GET /api/health. Frontend uses relative URLs.
## Data
In-memory list.
## Error Handling
400 on empty text.
## Security
textContent only (no innerHTML with user data).
## Testing Strategy
pytest unit tests; Playwright e2e; factory UI checks.
## Run Instructions
python app.py --port 8000
"""

TASKS = {"tasks": [
    {"id": "T1", "description": "Backend: notes model and HTTP API", "agent": "backend-engineer",
     "requirements": ["REQ-001"], "depends_on": [], "files": ["app.py", "notes.py", "tests/test_notes.py"],
     "acceptance_criteria": ["POST /api/notes returns 201", "empty text -> 400"]},
    {"id": "T2", "description": "Frontend: notes page wired to the API", "agent": "frontend-engineer",
     "requirements": ["REQ-002"], "depends_on": ["T1"], "files": ["static/index.html", "static/app.js"],
     "acceptance_criteria": ["Add note button posts to /api/notes and shows the note"]},
]}

SECURITY = "# Security Review\n## Findings\n| # | Severity | Finding |\n|---|---|---|\n| 1 | low | in-memory only |\n\nVerdict: PASS\n"
VALIDATION = """# Validation Report
## Problem statement
"add short notes and see the list" -> MET.
| REQ-001 | MET | tests/test_notes.py |
| REQ-002 | MET | e2e/test_notes_e2e.py (real browser e2e) |
Verdict: PASS
"""


class _Floor(http.server.BaseHTTPRequestHandler):
    received = []

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        _Floor.received.append(body)
        self.send_response(202)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


def _w(ws, rel, text):
    p = os.path.join(ws, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


SPEC_MD = """# SPEC
## Understanding
Notes board.
## Stories
- AC1: Given no notes When I add one Then it is listed
## API contract
POST /api/notes 201, 400
## Edge cases
Empty text.
## Assumptions
None.
## Out of scope
Auth.
"""


@unittest.skipUnless(HAVE_PW and shutil.which("git"), "needs playwright + git")
class LifecycleEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="factory-e2e-")
        cls.remote = os.path.join(cls.tmp, "remote.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", cls.remote], check=True)
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Floor)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.env_backup = dict(os.environ)
        os.environ.update({
            "FACTORY_HOME": cls.tmp, "FACTORY_DB": os.path.join(cls.tmp, "f.db"),
            "FACTORY_GIT_REMOTE_OVERRIDE": cls.remote,
            "FACTORY_FLOOR_URL": f"http://127.0.0.1:{cls.srv.server_address[1]}/v1/events",
            "FACTORY_FLOOR_TOKEN": "ft_test_token_value_1",
        })
        from observability import usage as usage_mod
        cls._orig_stats = usage_mod.read_opencode_stats
        usage_mod.read_opencode_stats = lambda *a, **k: None

    @classmethod
    def tearDownClass(cls):
        from observability import usage as usage_mod
        usage_mod.read_opencode_stats = cls._orig_stats
        os.environ.clear()
        os.environ.update(cls.env_backup)
        cls.srv.shutdown()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_full_run_catches_unwired_button_and_delivers(self):
        from core import commands as C
        from core import config as fconfig
        from core.state import FactoryState
        from observability import audit

        cfg = fconfig.load_config()
        cfg["reporting"]["max_messages_per_minute"] = 1000
        cfg["git"].update({"enabled": True, "auto_commit": True, "auto_push": True, "owner": "tester",
                           "author_name": "tester", "author_email": "t@example.com", "default_branch": "main"})
        state = FactoryState(fconfig.db_path())
        ctx = C.Ctx(state, cfg)
        lc = ctx.lc
        pid = C.build(ctx, PROBLEM, None, heartbeat=False)["project_id"]
        ws = state.get_project(pid)["workspace_path"]

        seen = {"bad_name": False, "bad_reqs": False, "reviewer_edit": False, "task_reject": False,
                "regression": False, "early_deliver": False, "fix_actions": 0}
        phases_seen = []
        for _ in range(80):
            nx = lc.next(pid)
            ph, a = nx["phase"], nx["action"]
            phases_seen.append(ph)
            if nx["status"] == "DONE":
                break
            self.assertEqual(nx["status"], "CONTINUE", nx)
            typ, agent = a.get("type"), a.get("agent")

            if ph == "intake":
                if not seen["bad_name"]:
                    r = C.name_project(ctx, pid, "app", "x")
                    self.assertFalse(r["ok"])
                    seen["bad_name"] = True
                r = C.name_project(ctx, pid, "quick-notes-board", "Add short notes and see them listed.")
                self.assertTrue(r["ok"], r)
            elif ph == "analysis":
                if not seen["bad_reqs"]:
                    _w(ws, "requirements.md", REQUIREMENTS_MD.format(problem=PROBLEM, ui=UI_SECTION, trace=""))
                    ok, errs = lc.evaluate(pid, "analysis")
                    self.assertFalse(ok)
                    self.assertIn("missing '## Traceability' section", errs)
                    seen["bad_reqs"] = True
                    continue  # next() must hand the problems back to the analyst
                self.assertIn("Traceability", a["instruction"])  # gate problems are fed back
                _w(ws, "requirements.md", REQUIREMENTS_MD.format(problem=PROBLEM, ui=UI_SECTION, trace=TRACE_SECTION))
                self.assertIn("SPEC.md", a["instruction"])
                _w(ws, "SPEC.md", SPEC_MD)
            elif ph == "challenge":
                _w(ws, "scenarios.md", SCENARIOS)
            elif ph == "architecture":
                _w(ws, "architecture.md", ARCH)
                _w(ws, "factory.json", json.dumps({"app": {"start": "{python} app.py --port {port}",
                                                           "health": "/api/health", "url": "/"}}))
                _w(ws, "tasks.json", json.dumps(TASKS))
            elif ph == "implementation" and agent in ("backend-engineer", "frontend-engineer"):
                tid = a["task_id"]
                if tid.endswith("T1"):
                    _w(ws, "app.py", APP_PY)
                    _w(ws, "notes.py", NOTES_PY)
                    _w(ws, "tests/test_notes.py", UNIT_TEST)
                else:
                    _w(ws, "static/index.html", INDEX_HTML)
                    _w(ws, "static/app.js", BUGGY_JS)  # the escaped bug: button never wired
                r = C.task_submit(ctx, pid, tid)
                self.assertTrue(r["ok"], r)
                if not seen["early_deliver"]:
                    ok, blockers = lc.deliver(pid)
                    self.assertFalse(ok)
                    self.assertTrue(blockers)
                    seen["early_deliver"] = True
            elif ph == "implementation" and agent == "code-reviewer":
                tid = a["task_id"]
                if not seen["reviewer_edit"]:
                    # A reviewer that edits code invalidates its own review.
                    with open(os.path.join(ws, "notes.py"), "a", encoding="utf-8") as f:
                        f.write("\n# reviewer tweak\n")
                    r = C.review_record(ctx, pid, tid, "ACCEPT", "lgtm")
                    self.assertFalse(r["ok"])
                    self.assertIn("source changed", r["error"])
                    self.assertEqual(state.get_task(tid)["status"], "in_progress")
                    seen["reviewer_edit"] = True
                    continue
                if not seen["task_reject"]:
                    r = C.review_record(ctx, pid, tid, "REJECT", "notes.py:3 add a docstring explaining limits")
                    self.assertTrue(r["ok"])
                    seen["task_reject"] = True
                    continue
                r = C.review_record(ctx, pid, tid, "ACCEPT", "meets criteria")  # misses the unwired button
                self.assertTrue(r["ok"], r)
                self.assertTrue(r["commit"]["committed"] and r["commit"]["pushed"], r)
            elif ph == "review" and a.get("defect_id") is None:
                r = C.review_record(ctx, pid, None, "ACCEPT", "integration ok")
                self.assertTrue(r["ok"])
            elif a.get("defect_id"):
                seen["fix_actions"] += 1
                self.assertEqual(agent, "frontend-engineer", a)  # routed to the right specialist
                _w(ws, "static/app.js", FIXED_JS)
                r = C.defect_submit(ctx, pid, a["defect_id"])
                self.assertTrue(r["ok"], r)
            elif ph == "qa" and agent == "qa-engineer":
                shutil.copy(os.path.join(ROOT, "templates", "e2e_conftest.py"), os.path.join(ws, "e2e", "conftest.py")) \
                    if os.path.isdir(os.path.join(ws, "e2e")) else None
                os.makedirs(os.path.join(ws, "e2e"), exist_ok=True)
                shutil.copy(os.path.join(ROOT, "templates", "e2e_conftest.py"), os.path.join(ws, "e2e", "conftest.py"))
                _w(ws, "e2e/test_notes_e2e.py", E2E_TEST)
                res = C.qa_run(ctx, pid)
                self.assertFalse(res["ok"], res)  # the unwired button must be caught
                self.assertFalse(res["ui_wiring"]["ok"])
                self.assertTrue(any("addBtn" in e for e in res["ui_wiring"]["errors"]), res)
                self.assertFalse(res["ui_crawl"]["ok"])
                self.assertEqual(res["e2e"]["failed"], 1)
            elif typ == "run":
                for c in a["commands"]:
                    if " qa run" in c:
                        C.qa_run(ctx, pid)
                    elif " task import" in c:
                        lc.import_tasks(pid)
                    elif " deliver" in c:
                        ok, blockers = lc.deliver(pid)
                        self.assertTrue(ok, blockers)
                    else:
                        self.fail(f"unexpected run command {c}")
            elif ph == "security_performance":
                if not seen["regression"]:
                    time.sleep(1.2)
                    with open(os.path.join(ws, "notes.py"), "a", encoding="utf-8") as f:
                        f.write("\n# late change\n")
                    nx2 = lc.next(pid)
                    self.assertEqual(nx2["phase"], "qa", nx2)  # tests are stale -> back to QA
                    seen["regression"] = True
                    continue
                self.assertEqual(agent, "code-reviewer")
                _w(ws, "SECURITY_REVIEW.md", SECURITY)
            elif ph == "validation":
                self.assertEqual(agent, "independent-validator")
                _w(ws, "VALIDATION_REPORT.md", VALIDATION)
            else:
                self.fail(f"unhandled action in {ph}: {a}")
        else:
            self.fail(f"did not finish; phases: {phases_seen[-10:]}")

        p = state.get_project(pid)
        self.assertEqual(p["status"], "delivered")
        self.assertTrue(all(seen.values()), seen)
        self.assertEqual(state.count_interventions(pid), 0)
        self.assertTrue(os.path.isfile(os.path.join(ws, "delivery.json")))

        # Defects: found by QA, resolved only after verification.
        defects = [dict(r) for r in state.conn.execute("SELECT * FROM defects WHERE project_id=?", (pid,))]
        self.assertTrue(any(d["source"] == "qa-ui-wiring" for d in defects), defects)
        self.assertTrue(all(d["status"] == "resolved" for d in defects), defects)

        # Incremental, pushed commits on the remote.
        log = subprocess.run(["git", "--git-dir", self.remote, "log", "--format=%s", "main"],
                             capture_output=True, text=True).stdout.splitlines()
        self.assertGreaterEqual(len(log), 10, log)
        for needle in ("chore(intake)", "chore(analysis)", "chore(architecture)", "feat(", "fix(DEF-",
                       "chore(delivery)"):
            self.assertTrue(any(needle in m for m in log), (needle, log))
        self.assertTrue(all(c["pushed"] for c in state.list_commits(pid)))

        # Factory Floor contract.
        msgs = _Floor.received
        self.assertEqual(msgs[0]["type"], "pipeline")
        self.assertEqual(len(msgs[0]["stages"]), 12)
        self.assertGreaterEqual(sum(1 for m in msgs if m["type"] == "stage_change"), 11)
        self.assertEqual(sum(1 for m in msgs if m["type"] == "done"), 1)
        self.assertEqual(msgs[-1]["type"], "done")
        for m in msgs:
            if "stage" in m:
                self.assertIn(m["stage"], msgs[0]["stages"])
            self.assertLessEqual(len(json.dumps(m)), 32 * 1024)

        # Audit trail: complete and untampered; no secrets.
        ok, n, problem = audit.verify(os.path.join(ws, ".factory", "logs", "audit.jsonl"))
        self.assertTrue(ok, problem)
        self.assertGreater(n, 30)
        outbox = open(os.path.join(fconfig.state_dir(), "floor_outbox.jsonl"), encoding="utf-8").read()
        self.assertNotIn("ft_test_token_value_1", outbox)

        # Delivered is final for this run: another `done` is not sent.
        before = len(_Floor.received)
        ctx.reporter.heartbeat(pid)
        ctx.reporter.done(pid, "again")
        self.assertEqual(len(_Floor.received), before)
        state.close()


if __name__ == "__main__":
    unittest.main()
