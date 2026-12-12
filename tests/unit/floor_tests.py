"""Event-day integration tests: board reporting (real HTTP server), git, checks, UI kit, trail."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

_HERE = os.path.dirname(os.path.abspath(__file__))
_FACTORY_ROOT = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, os.path.join(_FACTORY_ROOT, "factory"))

from floor import board, checks, config, gitops, sunset, trail  # noqa: E402


class Board(BaseHTTPRequestHandler):
    received: list[dict] = []
    auth: list[str] = []

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Board.received.append(body)
        Board.auth.append(self.headers.get("Authorization", ""))
        self.send_response(202)
        self.end_headers()
        self.wfile.write(b'{"ok":true}')

    def log_message(self, *a: object) -> None:
        pass


class FloorBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self._old_state = config.STATE_DIR
        config.STATE_DIR = os.path.join(self.tmp, "state")
        Board.received, Board.auth = [], []
        self.server = HTTPServer(("127.0.0.1", 0), Board)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        with open(os.path.join(self.repo, "README.md"), "w") as fh:
            fh.write("# demo\n")
        for args in (["init", "-q", "-b", "main"], ["add", "-A"],
                     ["-c", "user.name=t", "-c", "user.email=t@x", "commit", "-qm", "init"]):
            subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True)
        self.cfg = config.Config({
            **config.DEFAULTS,
            "FACTORY_REPORT_URL": f"http://127.0.0.1:{self.server.server_port}/v1/events",
            "FACTORY_REPORT_TOKEN": "tok",
            "FACTORY_TARGET_REPO": self.repo,
            "FACTORY_PUSH": "false",
            "FACTORY_FRESH_CLONE_CHECK": "false",
            "FACTORY_HUMAN_TIMEOUT_S": "0",
            "FACTORY_CMD_TEST": f'"{sys.executable}" -c "print(\'Tests  4 passed\')"',
        })
        self._stats = board.opencode_tokens
        board.opencode_tokens = lambda: {"input": 1000, "output": 100, "cache_read": 0}

    def tearDown(self) -> None:
        board.opencode_tokens = self._stats
        config.STATE_DIR = self._old_state
        self.server.shutdown()


class SingleBoardConfigTests(unittest.TestCase):
    def test_floor_names_fill_report_settings(self) -> None:
        d = tempfile.mkdtemp()
        env = os.path.join(d, ".env")
        with open(env, "w") as fh:
            fh.write("FACTORY_FLOOR_URL=https://board.example/v1/events\nFACTORY_FLOOR_TOKEN=ft_x\n")
        old = {k: os.environ.pop(k, None) for k in
               ("FACTORY_REPORT_URL", "FACTORY_REPORT_TOKEN", "FACTORY_FLOOR_URL", "FACTORY_FLOOR_TOKEN")}
        try:
            cfg = config.load(env)
            self.assertEqual(cfg.get("FACTORY_REPORT_URL"), "https://board.example/v1/events")
            self.assertEqual(cfg.get("FACTORY_REPORT_TOKEN"), "ft_x")
        finally:
            for k, v in old.items():
                if v is not None:
                    os.environ[k] = v

    def test_skips_when_build_reporter_live(self) -> None:
        import time
        from floor import monitor
        d = tempfile.mkdtemp()
        saved = config.STATE_DIR
        config.STATE_DIR = d
        try:
            path = os.path.join(d, "heartbeat-proj_1.json")
            def write(sent, age):
                with open(path, "w") as fh:
                    json.dump({"tick": time.time() - age, "last": {"heartbeat": {"sent": sent}}}, fh)
            write(True, 5)
            self.assertTrue(monitor.main_reporter_active())
            write(False, 5)
            self.assertFalse(monitor.main_reporter_active())
            write(True, 600)
            self.assertFalse(monitor.main_reporter_active())
        finally:
            config.STATE_DIR = saved


class BoardTests(FloorBase):
    def test_pipeline_heartbeat_done_follow_guide(self) -> None:
        board.pipeline(self.cfg)
        board.stage(self.cfg, "implementation", "x" * 500)
        board.heartbeat(self.cfg)
        ok, _ = board.done(self.cfg, "shipped")
        self.assertTrue(ok)
        types = [e["type"] for e in Board.received]
        self.assertEqual(types, ["pipeline", "stage_change", "heartbeat", "done"])
        self.assertEqual(Board.received[0]["stages"], config.STAGES)
        self.assertEqual(len(Board.received[1]["now"]), board.NOW_MAX)
        self.assertEqual(Board.received[-1]["status"], "done")
        self.assertTrue(all(a == "Bearer tok" for a in Board.auth))

    def test_unknown_stage_rejected_locally(self) -> None:
        ok, msg = board.stage(self.cfg, "nonsense", None)
        self.assertFalse(ok)
        self.assertEqual(Board.received, [])

    def test_board_down_never_raises(self) -> None:
        cfg = config.Config({**self.cfg.values, "FACTORY_REPORT_URL": "http://127.0.0.1:9/x",
                             "FACTORY_REPORT_DONE_RETRIES": "1"})
        ok, _ = board.heartbeat(cfg)
        self.assertFalse(ok)

    def test_rate_limit(self) -> None:
        cfg = config.Config({**self.cfg.values, "FACTORY_REPORT_RATE_PER_MIN": "3"})
        for _ in range(6):
            board.heartbeat(cfg)
        self.assertEqual(len(Board.received), 3)

    def test_running_totals_survive_restart(self) -> None:
        board.pipeline(self.cfg)  # baseline 1000/100
        board.opencode_tokens = lambda: {"input": 1500, "output": 160, "cache_read": 0}
        board.human(self.cfg, "answered")
        board.pipeline(self.cfg)  # restart: counted, baseline kept
        board.heartbeat(self.cfg)
        hb = Board.received[-1]
        self.assertEqual(hb["human_interventions"], 2)
        self.assertEqual(hb["usage"]["by_model"][0]["input_tokens"], 500)

    def test_parse_opencode_stats(self) -> None:
        out = "COST & TOKENS\n  input   736.9k\n  output  59.9k\n  cache read  4.2m\n"
        self.assertEqual(board.parse_opencode_stats(out),
                         {"input": 736900, "output": 59900, "cache_read": 4200000})


class RepoTests(FloorBase):
    def test_checks_baseline_and_commit_identity(self) -> None:
        rep = checks.run_gates(self.repo, self.cfg)
        checks.save_baseline(rep.failed())
        self.assertEqual(checks.new_failures(rep), [])
        self.assertEqual(checks.count_tests(rep.results["test"].output), (4, 0))
        with open(os.path.join(self.repo, "a.txt"), "w") as fh:
            fh.write("x")
        ok, _ = gitops.commit_all(self.cfg, "feat: a")
        self.assertTrue(ok)
        log = subprocess.run(["git", "log", "-1", "--format=%an|%s"], cwd=self.repo,
                             capture_output=True, text=True).stdout.strip()
        self.assertEqual(log, "factory-bot|feat: a")

    def test_new_failure_detected(self) -> None:
        checks.save_baseline([])
        cfg = config.Config({**self.cfg.values,
                             "FACTORY_CMD_TEST": f'"{sys.executable}" -c "raise SystemExit(1)"'})
        self.assertEqual(checks.new_failures(checks.run_gates(self.repo, cfg)), ["test"])

    def test_revert_drops_failed_task(self) -> None:
        with open(os.path.join(self.repo, "bad.txt"), "w") as fh:
            fh.write("x")
        gitops.revert_uncommitted(self.cfg)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "bad.txt")))

    def test_ask_without_answer_records_decision(self) -> None:
        ans, by_human = trail.ask(self.cfg, "Which colour?", "blue", "simplest")
        self.assertEqual((ans, by_human), ("blue", False))
        with open(os.path.join(trail.trail_dir(), "decisions.md")) as fh:
            self.assertIn("Which colour?", fh.read())

    def test_trail_and_factory_doc(self) -> None:
        trail.decide("Topic", "Do X", "Because")
        trail.factory_doc(self.cfg, "Build X", "## test: PASS", "pass")
        dest = trail.sync(self.cfg)
        self.assertTrue(os.path.exists(os.path.join(self.repo, "FACTORY.md")))
        self.assertTrue(os.path.exists(os.path.join(dest, "trail", "decisions.md")))
        self.assertTrue(os.path.isdir(os.path.join(dest, "prompts", "agents")))


class UiKitTests(FloorBase):
    def _kit(self) -> None:
        pkg = os.path.join(self.repo, "apps", "web", "node_modules", "@acme", "sunset-ui")
        os.makedirs(os.path.join(pkg, "agents", "components"))
        with open(os.path.join(pkg, "llms.txt"), "w") as fh:
            fh.write("Sunset components cannot be restyled.")
        with open(os.path.join(pkg, "agents", "rules.md"), "w") as fh:
            fh.write("rules")
        for comp in ("button", "card", "alert-dialog", "hover-card-trigger"):
            with open(os.path.join(pkg, "agents", "components", f"{comp}.md"), "w") as fh:
                fh.write(comp)
        with open(os.path.join(self.repo, "apps", "web", "package.json"), "w") as fh:
            fh.write('{"dependencies": {"@acme/sunset-ui": "1.0.0"}}')

    def test_rules_found_and_guard(self) -> None:
        self._kit()
        rules = sunset.find_rules(self.repo)
        self.assertTrue(rules.found)
        self.assertTrue(any(f.endswith("llms.txt") for f in rules.files))
        self.assertIn("AlertDialog", rules.components)
        self.assertTrue(rules.component_doc("AlertDialog").endswith("alert-dialog.md"))
        self.assertTrue(sunset.used_in_repo(self.repo))
        diff = ("+++ b/src/P.tsx\n+import { Box } from '@mui/material'\n"
                '+<Button className="x">Go</Button>\n+<Button variant="primary">Go</Button>\n')
        self.assertEqual(len(sunset.guard_diff(diff, rules)), 2)

    def test_guard_follows_real_styling_policy(self) -> None:
        self._kit()
        rules = sunset.find_rules(self.repo)
        bad = ("+++ b/src/P.tsx\n+<Card asChild><a/></Card>\n+<AlertDialog render={x} />\n"
               "+import x from '@org/sunset-ui/themes/dark.css'\n"
               "+import { House } from 'lucide-react'\n"
               "+++ b/src/app.css\n+:root { --sunset-primary: red; }\n"
               "+[data-slot=button] { color: red }\n")
        self.assertEqual(len(sunset.guard_diff(bad, rules)), 6)
        ok = ("+++ b/src/P.tsx\n+<HoverCardTrigger asChild><a/></HoverCardTrigger>\n"
              '+<div className="mt-4"><Button>Save</Button></div>\n'
              "+.dot { background: var(--sunset-status-success); }\n")
        self.assertEqual(sunset.guard_diff(ok, rules), [])

    def test_guard_blocks_unscoped_public_package(self) -> None:
        diff = '+++ b/apps/web/package.json\n+    "sunset-ui": "^0.5.20",\n'
        self.assertEqual(len(sunset.guard_diff(diff, sunset.Rules())), 1)
        ok = '+++ b/apps/web/package.json\n+    "@acme/sunset-ui": "1.2.0",\n'
        self.assertEqual(sunset.guard_diff(ok, sunset.Rules()), [])

    def test_standards_make_kit_mandatory_when_used(self) -> None:
        self._kit()
        from discovery import discover_standards  # noqa: PLC0415

        _profile, standards = discover_standards(self.repo, {"readme": "README.md"})
        cats = [s.get("domain") for s in standards]
        self.assertIn("ui_kit", cats)


if __name__ == "__main__":
    unittest.main()
