"""Regression tests for the factory hardening (run: python -m pytest -q tests)."""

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

from core.state import FactoryState  # noqa: E402
from observability import audit  # noqa: E402
from observability.floor import FloorClient  # noqa: E402
from quality_gates import ui_wiring, test_runner  # noqa: E402
from vcs import naming  # noqa: E402
from vcs.publisher import Publisher  # noqa: E402

FIXTURE_HTML = """<!doctype html><html><body>
<div id="gate"><button id="ack-btn" type="button">I understand and acknowledge</button></div>
<form id="chat-form"><input id="msg"><button type="submit" id="send-btn">Send</button></form>
<script src="app.js"></script></body></html>"""
FIXED_JS = """const ackBtn = document.getElementById('ack-btn');
ackBtn.addEventListener('click', () => { fetch('/api/ack', {method: 'POST'}); });
const form = document.getElementById('chat-form');
form.addEventListener('submit', (e) => { e.preventDefault(); });
"""
BUGGY_JS = """const ackBtn = document.getElementById('ack-btn');
const form = document.getElementById('chat-form');
form.addEventListener('submit', (e) => { e.preventDefault(); });
"""


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class UIWiringTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def _app(self, js):
        _write(os.path.join(self.d, "static", "index.html"), FIXTURE_HTML)
        _write(os.path.join(self.d, "static", "app.js"), js)
        return ui_wiring.check(self.d)

    def test_dead_button_is_caught(self):
        res = self._app(BUGGY_JS)
        self.assertFalse(res["ok"])
        self.assertTrue(any("ackBtn" in e and "ack-btn" in e for e in res["errors"]), res)

    def test_wired_button_passes(self):
        self.assertTrue(self._app(FIXED_JS)["ok"])

    def test_unreferenced_button_and_missing_id(self):
        res = self._app(FIXED_JS + "document.getElementById('nope').hidden = true;\n"
                        .replace("", "") )
        self.assertTrue(any(e.startswith("E3") and "nope" in e for e in res["errors"]))
        _write(os.path.join(self.d, "static", "index.html"),
               FIXTURE_HTML.replace("</body>", '<button id="orphan">x</button></body>'))
        res = ui_wiring.check(self.d)
        self.assertTrue(any(e.startswith("E2") and "orphan" in e for e in res["errors"]))

    def test_real_delivered_app_if_present(self):
        real = os.path.join(ROOT, "workspaces", "proj_79c4fdb7a0")
        if not os.path.isdir(os.path.join(real, "app")):
            self.skipTest("historic project not present")
        self.assertTrue(ui_wiring.check(real)["ok"])


class DeliveryGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.state = FactoryState(os.path.join(self.tmp, "f.db"))
        self.state.create_project("p", "n", "problem", self.tmp)

    def tearDown(self):
        self.state.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_direct_delivered_is_refused(self):
        with self.assertRaises(PermissionError):
            self.state.update_project("p", status="delivered")

    def test_readiness_blocks_simulated_and_untested(self):
        from core.lifecycle import Lifecycle
        # Reproduce the historic false delivery: every phase "completed", one simulated task,
        # placeholder evidence, QA 0/0.
        for ph in ("intake", "discovery", "analysis", "challenge", "architecture", "planning",
                   "implementation", "review", "qa", "security_performance", "validation"):
            self.state.set_phase("p", ph, "completed", evidence="ok")
        self.state.create_task({"task_id": "T1", "project_id": "p", "description": "x",
                                "agent": "backend-engineer", "execution_mode": "simulated"})
        self.state.complete_task("T1", "complete", "implemented per acceptance criteria")
        self.state.record_test_result("r1", "p", None, "unit", 0, 0, "", kind="unit")
        lc = Lifecycle(self.state, {"limits": {}, "git": {"enabled": False}})
        ok, blockers = lc.deliver("p")
        self.assertFalse(ok)
        text = " | ".join(blockers)
        for needle in ("must be REAL", "placeholder evidence", "not accepted by code review",
                       "unit tests: no passing run", "gate analysis no longer passes"):
            self.assertIn(needle, text)
        self.assertNotEqual(self.state.get_project("p")["status"], "delivered")

    def test_zero_tests_collected_is_failure(self):
        res = test_runner.run_suite(self.tmp, "unit")
        self.assertFalse(res["ok"])
        self.assertGreaterEqual(res["failed"], 1)

    def test_runner_counts_real_pytest(self):
        _write(os.path.join(self.tmp, "tests", "test_a.py"),
               "def test_ok():\n    assert 1\n\ndef test_bad():\n    assert 0\n")
        res = test_runner.run_suite(self.tmp, "unit")
        self.assertEqual((res["passed"], res["failed"], res["collected"]), (1, 1, 2))


class _MockFloor(http.server.BaseHTTPRequestHandler):
    received = []
    status = 202
    delay = 0.0

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(n)
        time.sleep(self.delay)
        _MockFloor.received.append({"auth": self.headers.get("Authorization"), "path": self.path,
                                    "ua": self.headers.get("User-Agent"),
                                    "ua": self.headers.get("User-Agent"),
                                    "body": json.loads(body), "size": n})
        self.send_response(self.status)
        self.end_headers()
        self.wfile.write(b'{"problems": ["x"]}' if self.status == 400 else b"{}")

    def log_message(self, *a):
        pass


class FloorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockFloor)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/v1/events"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        _MockFloor.received.clear()
        _MockFloor.status = 202
        _MockFloor.delay = 0.0
        self.sd = tempfile.mkdtemp()

    def client(self, **kw):
        return FloorClient(self.url, "ft_secret_token_123", state_dir=self.sd, **kw)

    def test_pipeline_heartbeat_done_contract(self):
        c = self.client()
        r = c.send({"type": "pipeline", "stages": ["intake", "implementation", "delivery"], "stage": "intake"})
        self.assertTrue(r["sent"], r)
        c.send({"type": "heartbeat", "stage": "IMPLEMENTATION", "status": "working", "now": "x" * 500,
                "progress": {"done": 1, "total": 3}, "tests": {"passed": 2, "failed": 0},
                "links": {f"l{i}": f"https://e/{i}" for i in range(8)}})
        c.send({"type": "heartbeat", "stage": "not-a-stage", "status": "weird"})
        c.send({"type": "done", "message": "shipped"})
        bodies = [m["body"] for m in _MockFloor.received]
        self.assertEqual([b["type"] for b in bodies], ["pipeline", "heartbeat", "heartbeat", "done"])
        self.assertEqual(len(bodies[1]["now"]), 200)
        self.assertEqual(len(bodies[1]["links"]), 5)
        self.assertNotIn("stage", bodies[2])
        self.assertNotIn("status", bodies[2])
        self.assertTrue(all(m["auth"] == "Bearer ft_secret_token_123" for m in _MockFloor.received))
        self.assertTrue(all(m["size"] <= 32 * 1024 for m in _MockFloor.received))
        # the board's CDN blocks the default "Python-urllib" agent (HTTP 403 / 1010)
        self.assertTrue(all(not (m["ua"] or "").startswith("Python-urllib") for m in _MockFloor.received))
        # Cloudflare blocks the default "Python-urllib/x.y" agent (403, error 1010)
        self.assertTrue(all((m["ua"] or "").startswith("ai-software-factory/") for m in _MockFloor.received))

    def test_pipeline_resent_when_endpoint_changes(self):
        from core import config as fconfig
        from observability.floor_reporter import FloorReporter
        from observability import heartbeat as hb
        st = FactoryState(os.path.join(self.sd, "f.db"))
        try:
            ws = os.path.join(self.sd, "ws")
            os.makedirs(ws)
            st.create_project("proj_x", "x", "problem", ws)
            cfg = fconfig.load_config()

            def tick(url):
                rep = FloorReporter(st, cfg, self.sd, ROOT, client=FloorClient(url, "tok12345678", state_dir=self.sd))
                hb.tick(st, rep, "proj_x")

            mock_a, real_b = self.url, self.url.replace("/v1/events", "/b/v1/events")
            tick(mock_a)
            tick(mock_a)
            tick(real_b)  # endpoint switched: the new server must receive pipeline before heartbeats
            seen = [(m["path"].startswith("/b/"), m["body"]["type"]) for m in _MockFloor.received
                    if m["auth"] == "Bearer tok12345678"]  # ignore late replies from other tests
            self.assertEqual(seen, [(False, "pipeline"), (False, "heartbeat"), (False, "heartbeat"),
                                    (True, "pipeline"), (True, "heartbeat")])
        finally:
            st.close()

    def test_invalid_stages_rejected_locally(self):
        r = self.client().send({"type": "pipeline", "stages": ["a", "a"]})
        self.assertFalse(r["sent"])
        r = self.client().send({"type": "pipeline", "stages": ["x" * 31]})
        self.assertFalse(r["sent"])
        self.assertEqual(_MockFloor.received, [])

    def test_never_raises_on_server_errors(self):
        for code in (400, 401, 429, 500):
            _MockFloor.status = code
            r = self.client().send({"type": "heartbeat"})
            self.assertFalse(r["sent"])
        down = FloorClient("http://127.0.0.1:1/v1/events", "t0kenvalue", state_dir=self.sd, timeout=1)
        self.assertIn("error", down.send({"type": "heartbeat"}))
        _MockFloor.delay = 2.5
        slow = self.client(timeout=0.5)
        self.assertIn("error", slow.send({"type": "heartbeat"}))

    def test_rate_limit(self):
        c = self.client(max_per_minute=3)
        sent = [c.send({"type": "heartbeat"})["sent"] for _ in range(5)]
        self.assertEqual(sent, [True, True, True, False, False])

    def test_token_never_logged(self):
        self.client().send({"type": "heartbeat", "now": "hi"})
        log = open(os.path.join(self.sd, "floor_outbox.jsonl"), encoding="utf-8").read()
        self.assertNotIn("ft_secret_token_123", log)

    def test_disabled_without_env(self):
        c = FloorClient(None, None, state_dir=self.sd)
        r = c.send({"type": "heartbeat"})
        self.assertIn("skipped", r)


class AuditChainTests(unittest.TestCase):
    def test_chain_detects_tamper_and_redacts(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "a.jsonl")
        for i in range(4):
            audit.append(p, "cli", f"act{i}", args={"token": "abc", "k": "nvapi-ABCDEFGHIJKL123"})
        ok, n, _ = audit.verify(p)
        self.assertTrue(ok)
        self.assertEqual(n, 4)
        text = open(p, encoding="utf-8").read()
        self.assertNotIn("nvapi-ABCDEFGHIJKL123", text)
        lines = text.splitlines()
        lines[1] = lines[1].replace("act1", "actX")
        open(p, "w", encoding="utf-8").write("\n".join(lines) + "\n")
        self.assertFalse(audit.verify(p)[0])
        del lines[1]
        open(p, "w", encoding="utf-8").write("\n".join(lines) + "\n")
        self.assertFalse(audit.verify(p)[0])


class NamingTests(unittest.TestCase):
    def test_names(self):
        self.assertEqual(naming.validate_name("mindful-support-assistant"), [])
        self.assertTrue(naming.validate_name("app"))
        self.assertTrue(naming.validate_name("Create-an-AI-based-system-that-can-under"))
        self.assertTrue(naming.validate_name("proj-8564ec9592"))
        slug = naming.fallback_slug("Create an AI-based system that can understand user input, "
                                    "detect signs of stress or emotional distress")
        self.assertEqual(naming.validate_name(slug), [], slug)
        self.assertEqual(naming.with_suffix("task-board", 2), "task-board-v2")


@unittest.skipUnless(shutil.which("git"), "git not installed")
class PublisherTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.remote = os.path.join(self.d, "remote.git")
        subprocess.run(["git", "init", "-q", "--bare", self.remote], check=True)
        self.ws = os.path.join(self.d, "ws")
        os.makedirs(self.ws)
        cfg = {"enabled": True, "auto_commit": True, "auto_push": True, "author_name": "t",
               "author_email": "t@example.com", "default_branch": "main", "owner": "x"}
        self.pub = Publisher(self.ws, cfg, remote_url=self.remote, sleep=lambda s: None)
        self.pub.init_local()
        self.pub.create_remote("name", "desc")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_phase_commit_never_sweeps_in_unreviewed_code(self):
        # Found live: a change reopened analysis while task T1 awaited review, and
        # 'chore(analysis)' committed T1's code, leaving nothing for feat(T1).
        from core.lifecycle import Lifecycle

        class _L:  # only what _phase_paths needs
            def ws(_, pid):
                return self.ws
        _write(os.path.join(self.ws, "requirements.md"), "# R\n")
        _write(os.path.join(self.ws, "factory.json"), "{}\n")
        _write(os.path.join(self.ws, "app", "main.py"), "x = 1\n")        # T1 code, not reviewed
        _write(os.path.join(self.ws, "tests", "test_main.py"), "def test_x(): pass\n")
        _write(os.path.join(self.ws, "requirements.txt"), "fastapi\n")    # dependency = code
        paths = Lifecycle._phase_paths(_L(), "p", "analysis")
        r = self.pub.commit("chore(analysis): analysis complete", paths)
        self.assertEqual(sorted(r["files"]), [".gitignore", "factory.json", "requirements.md"], r)
        t1 = self.pub.commit("feat(T1): skeleton")  # accepted task takes the rest
        self.assertEqual(sorted(t1["files"]), ["app/main.py", "requirements.txt", "tests/test_main.py"])
        qa = Lifecycle._phase_paths(_L(), "p", "qa")
        self.assertIn("tests", qa)

    def test_incremental_commits_are_pushed(self):
        _write(os.path.join(self.ws, "a.py"), "a = 1\n")
        r1 = self.pub.commit("feat(T1): a")
        _write(os.path.join(self.ws, "b.py"), "b = 2\n")
        r2 = self.pub.commit("feat(T2): b")
        self.assertTrue(r1["committed"] and r1["pushed"] and r2["pushed"], (r1, r2))
        log = subprocess.run(["git", "--git-dir", self.remote, "log", "--oneline", "main"],
                             capture_output=True, text=True).stdout
        self.assertIn("feat(T1)", log)
        self.assertIn("feat(T2)", log)
        self.assertFalse(self.pub.commit("nothing")["committed"])

    def test_secret_blocks_commit(self):
        _write(os.path.join(self.ws, "cfg.py"), "KEY = 'nvapi-AAAAAAAAAAAAAAAAAAAAAAAA'\n")
        r = self.pub.commit("feat: leak")
        self.assertFalse(r["committed"])
        self.assertTrue(r.get("blocked"))

    def test_jwt_blocks_commit_and_is_redacted(self):
        jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyMTIzIn0.c2lnbmF0dXJlLXZhbHVlLXg"  # fake
        self.assertTrue(audit.contains_secret(f"//registry/:_authToken={jwt}"))
        self.assertNotIn(jwt, audit.redact(f"token {jwt} here"))
        self.assertFalse(audit.contains_secret("eyJ just text, not a token"))
        _write(os.path.join(self.ws, "npmrc.txt"), f"//registry/:_authToken={jwt}\n")
        r = self.pub.commit("feat: leak jwt")
        self.assertFalse(r["committed"])
        self.assertTrue(r.get("blocked"))

    def test_env_file_never_committed(self):
        _write(os.path.join(self.ws, ".env"), "X=1\n")
        _write(os.path.join(self.ws, "ok.py"), "x = 1\n")
        r = self.pub.commit("feat: ok")
        self.assertTrue(r["committed"])
        self.assertNotIn(".env", r["files"])


class AgentConfigTests(unittest.TestCase):
    AGENTS = os.path.join(ROOT, ".opencode", "agents")

    def _front(self, name):
        text = open(os.path.join(self.AGENTS, name), encoding="utf-8").read()
        self.assertTrue(text.startswith("---\n"), f"{name} has no YAML frontmatter")
        return text.split("---", 2)[1]

    def test_specialists_are_subagents(self):
        for f in os.listdir(self.AGENTS):
            fm = self._front(f)
            self.assertIn("description:", fm, f)
            mode = "primary" if f == "factory-orchestrator.md" else "subagent"
            self.assertIn(f"mode: {mode}", fm, f)
            self.assertIn('"git push*": deny', fm, f)

    def test_reviewers_cannot_edit(self):
        for f in ("code-reviewer.md", "independent-validator.md"):
            self.assertRegex(self._front(f), r"edit:\s*\n\s+\"\*\": deny|edit: deny")


class TestCountParsing(unittest.TestCase):
    def test_pnpm_workspace_vitest_counts_are_summed_and_test_files_ignored(self):
        out = ("apps/api test:  Test Files  5 passed (5)\napps/api test:       Tests  37 passed (37)\n"
               "apps/web test:  Test Files  1 failed | 3 passed (4)\n"
               "apps/web test:       Tests  2 failed | 7 passed (9)\n")
        self.assertEqual(test_runner.parse_text_counts(out),
                         {"collected": 46, "passed": 44, "failed": 2, "skipped": 0})


class PrepareEnvTests(unittest.TestCase):
    def test_env_file_and_db_up_are_prepared(self):
        from floor import checks, config as fcfg
        d = tempfile.mkdtemp()
        try:
            _write(os.path.join(d, ".env.example"), "DATABASE_URL=postgres://x\n")
            _write(os.path.join(d, "package.json"), json.dumps({"scripts": {
                "db:up": "node -e \"require('fs').writeFileSync('db-up-ran','1')\""}}))
            notes = checks.prepare_env(d, fcfg.load())
            self.assertTrue(os.path.isfile(os.path.join(d, ".env")), notes)
            self.assertTrue(os.path.isfile(os.path.join(d, "db-up-ran")), notes)
            self.assertEqual(checks.prepare_env(d, fcfg.load())[-1][:8], "db:up: o")  # idempotent, .env kept
        finally:
            shutil.rmtree(d, ignore_errors=True)


class AppRunnerTests(unittest.TestCase):
    def test_app_bound_to_localhost_ipv6_only_is_detected(self):
        from tools import app_runner
        d = tempfile.mkdtemp()
        try:
            srv = ("import http.server,socket,sys\n"
                   "class S(http.server.HTTPServer): address_family=socket.AF_INET6\n"
                   "S(('::1', int(sys.argv[1])), http.server.SimpleHTTPRequestHandler).serve_forever()\n")
            _write(os.path.join(d, "srv.py"), srv)
            res = app_runner.start(d, {"start": f'"{sys.executable}" srv.py {{port}}', "health": "/"}, timeout=30)
            try:
                self.assertTrue(res["ok"], res)
                self.assertIn("localhost", res["base_url"])
            finally:
                app_runner.stop(d)
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
