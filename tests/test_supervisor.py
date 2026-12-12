"""Supervisor behaviour with a fake model runner (no LLM): retries, fallback, stall, budgets."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "factory"))


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = dict(os.environ)
        os.environ.update({"FACTORY_HOME": self.tmp, "FACTORY_DB": os.path.join(self.tmp, "f.db")})
        for k in ("FACTORY_FLOOR_URL", "FACTORY_FLOOR_TOKEN"):
            os.environ.pop(k, None)
        from observability import usage as usage_mod
        self._orig = usage_mod.read_opencode_stats
        usage_mod.read_opencode_stats = lambda *a, **k: None
        from observability import heartbeat
        self._orig_hb = heartbeat.ensure_running
        heartbeat.ensure_running = lambda *a, **k: False
        from core import commands as C
        from core import config as fconfig
        from core.state import FactoryState
        cfg = fconfig.load_config()
        cfg["git"]["enabled"] = False
        cfg["fallback_models"] = ["prov/fallback-model"]
        cfg["supervisor"].update({"provider_retry_attempts": 2, "stall_iterations": 3})
        self.state = FactoryState(fconfig.db_path())
        self.ctx = C.Ctx(self.state, cfg)
        self.pid = C.build(self.ctx, "A tiny notes web page.", None, heartbeat=False)["project_id"]

    def tearDown(self):
        from observability import usage as usage_mod, heartbeat
        usage_mod.read_opencode_stats = self._orig
        heartbeat.ensure_running = self._orig_hb
        self.state.close()
        os.environ.clear()
        os.environ.update(self.env)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _sup(self, runner, **kw):
        from runner.supervisor import Supervisor
        return Supervisor(self.ctx, self.pid, "prov/main-model", runner=runner, sleep=lambda s: None, **kw)

    def test_provider_errors_retry_then_fallback_model(self):
        calls = []

        def runner(agent, model, message, log, title, timeout, cwd):
            calls.append(model)
            if model == "prov/main-model":
                return {"provider_error": True, "errors": ["429 Too Many Requests"], "usage": {}}
            # fallback model "names" the project, which advances intake
            from core import commands as C
            C.name_project(self.ctx, self.pid, "tiny-notes-page", "A tiny page to keep short notes.")
            return {"provider_error": False, "usage": {model: {"input_tokens": 10, "output_tokens": 5,
                                                               "cache_read_tokens": 0, "llm_calls": 1,
                                                               "cost_usd": 0}}}

        res = self._sup(runner, max_iterations=3).run()
        self.assertEqual(calls[:2], ["prov/main-model", "prov/main-model"])
        self.assertIn("prov/fallback-model", calls)
        self.assertEqual(self.state.get_project(self.pid)["slug"], "tiny-notes-page")
        events = [e["type"] for e in self.state.list_events(self.pid, 200)]
        self.assertIn("model_fallback", events)
        self.assertIn("usage_stream", self.state.get_project(self.pid))
        self.assertIn("prov/fallback-model", self.state.get_project(self.pid)["usage_stream"])
        self.assertIn(res["status"], ("BLOCKED",))  # iteration budget hit (analysis never written)

    def test_stall_is_detected_and_blocks(self):
        def lazy_runner(agent, model, message, log, title, timeout, cwd):
            return {"provider_error": False, "usage": {}, "text_tail": "I will do it later."}

        res = self._sup(lazy_runner, max_iterations=20).run()
        self.assertEqual(res["status"], "BLOCKED")
        self.assertIn("no progress", res["summary"])
        p = self.state.get_project(self.pid)
        self.assertEqual(p["run_status"], "blocked")
        self.assertNotEqual(p["status"], "delivered")

    def test_intake_name_fallback_without_model_cooperation(self):
        # The model never names the project: after 3 attempts the factory uses a keyword slug.
        def lazy_runner(agent, model, message, log, title, timeout, cwd):
            return {"provider_error": False, "usage": {}}

        sup = self._sup(lazy_runner, max_iterations=5)
        sup.stall_limit = 10
        sup.run()
        from vcs.naming import validate_name
        slug = self.state.get_project(self.pid)["slug"]
        self.assertTrue(slug)
        self.assertEqual(validate_name(slug), [], slug)

    def test_second_supervisor_is_refused(self):
        from core import config as fconfig
        from observability.floor_reporter import write_lease, clear_lease
        import subprocess, sys as _s
        holder = subprocess.Popen([_s.executable, "-c", "import time; time.sleep(30)"])
        try:
            import json, time as _t
            from observability.floor_reporter import lease_path
            with open(lease_path(fconfig.state_dir(), self.pid), "w") as f:
                json.dump({"pid": holder.pid, "ts": _t.time(), "iterating": True}, f)
            res = self._sup(lambda *a, **k: self.fail("must not run an agent"), max_iterations=3).run()
            self.assertEqual(res["status"], "REFUSED")
        finally:
            holder.kill()
            clear_lease(fconfig.state_dir(), self.pid)

    def test_review_decision_line_is_recorded_only_when_explicit(self):
        import json
        from quality_gates.artifacts import fingerprint
        ws = self.state.get_project(self.pid)["workspace_path"]
        for tid in ("T-a", "T-b"):
            self.state.create_task({"task_id": tid, "project_id": self.pid, "description": "x",
                                    "agent": "backend-engineer", "execution_mode": "REAL"})
            self.state.mark_implemented(tid, json.dumps({"fingerprint": fingerprint(ws), "passed": 3}))
        sup = self._sup(lambda *a, **k: {}, max_iterations=1)
        sup._record_review_from_text("T-a", {"text_full": "Looks good overall.\nDECISION: ACCEPT"})
        self.assertEqual(self.state.get_task("T-a")["status"], "complete")
        sup._record_review_from_text("T-b", {"text_full": "I think this is acceptable."})
        self.assertEqual(self.state.get_task("T-b")["status"], "implemented")  # no explicit line -> nothing
        sup._record_review_from_text("T-b", {"text_full": "DECISION: REJECT - app/main.py:12 missing validation"})
        t = self.state.get_task("T-b")
        self.assertEqual((t["status"], t["review_cycles"]), ("in_progress", 1))

    def test_optional_scope_tasks_are_deferred_not_built_or_escalated(self):
        ws = self.state.get_project(self.pid)["workspace_path"]
        with open(os.path.join(ws, "requirements.md"), "w", encoding="utf-8") as f:
            f.write("# R\n\n**Interface:** api\n\n"
                    "### REQ-001: Core\n- Classification: CONFIRMED\n- Acceptance Criteria:\n  - works\n\n"
                    "### REQ-002: Offline mode\n- Classification: UNKNOWN\n- Acceptance Criteria:\n  - tbd\n\n"
                    "### REQ-003: i18n\n- Classification: PROPOSED\n- Acceptance Criteria:\n  - tbd\n")
        mk = lambda tid, reqs, deps=(): {"task_id": tid, "project_id": self.pid, "description": tid,
                                         "agent": "backend-engineer", "execution_mode": "REAL",
                                         "requirement_id": ",".join(reqs), "dependencies": list(deps)}
        self.state.create_task(mk("A", ["REQ-001", "REQ-002"]))      # mixed -> real work
        self.state.create_task(mk("B", ["REQ-002"]))                  # optional only -> deferred
        self.state.create_task(mk("C", ["REQ-003"]))                  # optional only -> deferred
        self.state.create_task(mk("D", ["REQ-001"], deps=["B"]))      # depends on deferred
        lc = self.ctx.lc
        self.assertEqual(sorted(lc.defer_optional_tasks(self.pid)), ["B", "C"])
        self.assertEqual(self.state.get_task("A")["status"], "pending")
        ready = {t["task_id"] for t in self.state.ready_tasks(self.pid)}
        self.assertEqual(ready, {"A", "D"})  # deferred dependency does not block
        blockers = lc.delivery_blockers(self.pid)
        self.assertFalse(any("task B" in b or "task C" in b for b in blockers), blockers)
        self.assertTrue(any("task A is pending" in b for b in blockers))
        ok, errs = lc.evaluate(self.pid, "implementation")
        self.assertFalse(ok)
        self.assertNotIn("B: deferred", errs)

    def test_killed_heartbeat_is_not_mistaken_for_alive(self):
        import json, subprocess, sys as _s, time as _t
        from observability import heartbeat as hb
        dead = subprocess.Popen([_s.executable, "-c", "pass"]); dead.wait()
        with open(hb._pid_file(self.pid), "w") as f:  # fresh tick, but the process is gone
            json.dump({"pid": dead.pid, "tick": _t.time()}, f)
        self.assertFalse(hb.is_running(self.pid))
        with open(hb._pid_file(self.pid), "w") as f:
            json.dump({"pid": os.getpid(), "tick": _t.time()}, f)
        self.assertTrue(hb.is_running(self.pid))

    def test_session_is_ended_once_the_factory_records_its_job_done(self):
        import sys as _s, time as _t
        from core import config as fconfig
        from runner import supervisor as sv
        cwd = os.path.join(self.tmp, "fakebin")
        os.makedirs(cwd)
        with open(os.path.join(cwd, "run"), "w") as f:  # stands in for `opencode run ...`
            f.write("import json,time,sys\nprint(json.dumps({'type':'text','part':{'text':'working'}}),flush=True)\ntime.sleep(120)\n")
        orig = fconfig.opencode_bin
        fconfig.opencode_bin = lambda: _s.executable
        try:
            t0 = _t.time()
            res = sv.run_opencode("x", "m/m", "msg", os.path.join(self.tmp, "s.jsonl"), "t", 300, cwd,
                                  done_check=lambda: True, done_grace_s=0.5, poll_s=0.2)
            self.assertLess(_t.time() - t0, 30)
            self.assertTrue(res["stopped_when_done"])
            self.assertFalse(res["timed_out"])
            self.assertFalse(res["provider_error"])
            self.assertEqual(res["exit_code"], 0)
        finally:
            fconfig.opencode_bin = orig

    def test_heartbeat_usage_is_per_project_with_one_name_per_model(self):
        import json
        from observability.floor_reporter import compute_usage
        f = lambda i, o, n: {"input_tokens": i, "output_tokens": o, "cache_read_tokens": 0, "llm_calls": n, "cost_usd": 0}
        stream = {"buildathon/qwen3-coder-next": f(1000, 10, 4), "nvidia/nvidia/nemotron-x": f(500, 5, 2)}
        polluted = {"qwen3-coder-next": f(9_000_000, 90, 99)}  # dir-wide stats incl. other projects
        self.state.conn.execute("UPDATE projects SET usage_stream=?, usage_last=?, usage_baseline='{}' WHERE project_id=?",
                                (json.dumps(stream), json.dumps(polluted), self.pid))
        self.state.conn.commit()
        u = compute_usage(self.state, self.pid, self.tmp, live=polluted)
        by = {m["model"]: m for m in u["by_model"]}
        self.assertEqual(set(by), {"qwen3-coder-next", "nvidia/nemotron-x"})
        self.assertEqual(by["qwen3-coder-next"]["input_tokens"], 1000)
        self.assertEqual(u["llm_calls"], 6)
        stream["buildathon/qwen3-coder-next"] = f(1500, 20, 6)  # grows -> grows
        self.state.conn.execute("UPDATE projects SET usage_stream=? WHERE project_id=?", (json.dumps(stream), self.pid))
        self.state.conn.commit()
        u2 = compute_usage(self.state, self.pid, self.tmp, live=polluted)
        self.assertEqual({m["model"]: m["input_tokens"] for m in u2["by_model"]}["qwen3-coder-next"], 1500)
        self.assertEqual(u2["llm_calls"], 8)

    def test_waits_for_an_answer_then_continues_without_restart(self):
        os.environ["FACTORY_HUMAN_TIMEOUT_S"] = "-1"  # waiting switched on for this test
        from core import commands as C
        from runner.supervisor import Supervisor
        C.name_project(self.ctx, self.pid, "tiny-notes-page", "A tiny page to keep short notes.")
        iid = C.escalate(self.ctx, self.pid, "Which payment provider is required?")["intervention_id"]
        seen = []

        def answer_while_waiting(seconds):  # the person answers during the supervisor's wait
            seen.append(seconds)
            C.respond(self.ctx, self.pid, iid, "Stripe")

        def runner(agent, model, message, log, title, timeout, cwd):
            seen.append(agent)
            return {"provider_error": False, "usage": {}}

        sup = Supervisor(self.ctx, self.pid, "prov/main-model", runner=runner, sleep=answer_while_waiting,
                         max_iterations=2)
        sup.stall_limit = 10
        res = sup.run()
        self.assertNotEqual(res.get("status"), "WAITING_HUMAN", res)
        self.assertIn(30.0, seen)                      # it waited (polled) ...
        self.assertTrue(any(isinstance(x, str) for x in seen))  # ... then delegated the next step
        acts = [json.loads(l)["action"] for l in open(os.path.join(
            self.state.get_project(self.pid)["workspace_path"], ".factory", "logs", "audit.jsonl"), encoding="utf-8")]
        self.assertIn("human.answered", acts)

    def test_unanswered_question_ends_the_run_after_the_wait_budget(self):
        os.environ["FACTORY_HUMAN_TIMEOUT_S"] = "-1"  # waiting switched on for this test
        from core import commands as C
        from runner.supervisor import Supervisor
        C.escalate(self.ctx, self.pid, "Need the production database password")
        sup = Supervisor(self.ctx, self.pid, "prov/main-model", runner=lambda *a: self.fail("no agent"),
                         sleep=lambda s: None, max_iterations=3)
        sup.human_wait = 0.05
        res = sup.run()
        self.assertEqual(res["status"], "WAITING_HUMAN")

    def test_review_and_engineer_are_scoped_to_their_task(self):
        import json
        from quality_gates.artifacts import fingerprint
        ws = self.state.get_project(self.pid)["workspace_path"]
        mk = lambda tid, agent, desc: {"task_id": tid, "project_id": self.pid, "description": desc,
                                       "agent": agent, "execution_mode": "REAL", "file_ownership": ["app/x.py"],
                                       "acceptance_criteria": ["works"]}
        self.state.create_task(mk("DB", "backend-engineer", "Database setup"))
        self.state.create_task(mk("UI", "frontend-engineer", "Frontend page with the +1 button wired"))
        self.state.mark_implemented("DB", json.dumps({"fingerprint": fingerprint(ws), "passed": 1}))
        rv = self.ctx.lc._review_action(self.pid, self.state.get_task("DB"))["instruction"]
        self.assertIn("must never be a reason to REJECT", rv)
        self.assertIn("UI (frontend-engineer): Frontend page with the +1 button wired", rv)
        self.assertNotIn("- DB (", rv)
        eng = self.ctx.lc._engineer_action(self.pid, self.state.get_task("DB"))["instruction"]
        self.assertIn("Do not build work planned for these other tasks", eng)

    def test_rejected_api_key_blocks_at_once_with_a_clear_reason(self):
        from core import commands as C
        from runner.supervisor import Supervisor
        C.name_project(self.ctx, self.pid, "tiny-notes-page", "A tiny page to keep short notes.")
        calls = []

        def runner(agent, model, message, log, title, timeout, cwd):
            calls.append(model)
            return {"exit_code": 1, "tool_calls": 0, "usage": {}, "provider_error": True, "auth_error": True,
                    "errors": ['{"type": "provider.auth", "message": "Authorization failed", "status": 403}']}

        cfg = self.ctx.cfg
        cfg["fallback_models"] = []
        sup = Supervisor(self.ctx, self.pid, "nvidia/nvidia/nemotron-x", runner=runner, sleep=lambda s: None,
                         max_iterations=10)
        res = sup.run()
        self.assertEqual(res["status"], "BLOCKED")
        self.assertIn("rejected the API key", res["summary"])
        self.assertIn("NVIDIA_API_KEY", res["summary"])
        self.assertEqual(len(calls), 1)  # no pointless retries on a rejected key

    def test_runner_classifies_auth_errors(self):
        import sys as _s
        from core import config as fconfig
        from runner import supervisor as sv
        cwd = os.path.join(self.tmp, "fakebin2")
        os.makedirs(cwd)
        with open(os.path.join(cwd, "run"), "w") as f:
            f.write('import json,sys\nprint(json.dumps({"type":"error","error":{"type":"provider.auth","message":"Authorization failed","status":403}}))\nsys.exit(1)\n')
        orig = fconfig.opencode_bin
        fconfig.opencode_bin = lambda: _s.executable
        try:
            res = sv.run_opencode("x", "m/m", "msg", os.path.join(self.tmp, "a.jsonl"), "t", 60, cwd)
        finally:
            fconfig.opencode_bin = orig
        self.assertTrue(res["auth_error"] and res["provider_error"], res)

    def test_out_of_credit_falls_back_at_once(self):
        from core import commands as C
        from runner.supervisor import Supervisor
        C.name_project(self.ctx, self.pid, "tiny-notes-page", "A tiny page to keep short notes.")
        calls = []

        def runner(agent, model, message, log, title, timeout, cwd):
            calls.append(model)
            if model == "openrouter/x":
                return {"exit_code": 1, "tool_calls": 0, "usage": {}, "provider_error": True, "quota_error": True,
                        "errors": ['{"type": "provider.quota", "message": "This request requires more credits", "status": 402}']}
            return {"provider_error": False, "usage": {}}

        self.ctx.cfg["fallback_models"] = ["buildathon/y"]
        sup = Supervisor(self.ctx, self.pid, "openrouter/x", runner=runner, sleep=lambda s: None, max_iterations=2)
        sup.stall_limit = 10
        sup.run()
        self.assertEqual(calls[:2], ["openrouter/x", "buildathon/y"])  # no retries on an empty balance

    def test_in_place_mode_builds_inside_an_existing_repo_and_pushes_to_its_origin(self):
        import subprocess as sp
        from core import commands as C
        g = lambda cwd, *a: sp.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=True).stdout
        remote = os.path.join(self.tmp, "fork.git")
        sp.run(["git", "init", "-q", "--bare", "-b", "main", remote], check=True)
        repo = os.path.join(self.tmp, "tankwise")
        os.makedirs(repo)
        g(repo, "init", "-q", "-b", "main")
        g(repo, "config", "user.email", "dev@example.com"); g(repo, "config", "user.name", "dev")
        with open(os.path.join(repo, ".gitignore"), "w") as f:
            f.write("node_modules\n")
        with open(os.path.join(repo, "index.ts"), "w") as f:
            f.write("export const x = 1\n")
        g(repo, "add", "-A"); g(repo, "commit", "-qm", "existing code")
        g(repo, "remote", "add", "origin", remote); g(repo, "push", "-q", "origin", "main")
        self.ctx.cfg["git"]["enabled"] = True
        os.environ["FACTORY_GIT_NAME"] = "factory-bot"
        os.environ["FACTORY_GIT_EMAIL"] = "factory-bot@users.noreply.github.com"
        before = sorted(os.listdir(self.tmp))
        pid = C.build(self.ctx, "Add a fuel log page to the app.", repo, heartbeat=False, in_place=True)["project_id"]
        p = self.state.get_project(pid)
        self.assertEqual(os.path.normcase(p["workspace_path"]), os.path.normcase(repo))  # no copy
        self.assertEqual(sorted(os.listdir(self.tmp)), before)                         # nothing new created
        self.assertEqual(p["slug"], "tankwise")
        self.assertEqual(open(os.path.join(repo, ".gitignore")).read(), "node_modules\n")  # untouched
        self.assertIn(".factory/", open(os.path.join(repo, ".git", "info", "exclude")).read())
        log = g(remote, "log", "--format=%an|%s", "main").splitlines()
        self.assertEqual(log[0], "factory-bot|chore(intake): tankwise - problem statement")  # pushed to origin
        self.assertEqual(log[1], "dev|existing code")
        ok, errs = self.ctx.lc.evaluate(pid, "intake")
        self.assertTrue(ok, errs)  # no AI naming step needed
        self.assertIn("EXISTING CODEBASE", self.ctx.lc._existing_note(pid))
        self.assertEqual(self.ctx.lc._existing_note(self.pid), "")  # normal projects unchanged

    def test_roles_use_their_model_with_fallback_and_explicit_choice_wins(self):
        from runner.supervisor import Supervisor
        cfg = self.ctx.cfg
        cfg["model"] = "fast/coder"
        cfg["fallback_models"] = ["backup/x"]
        cfg["agent_models"] = {"business-analyst": "strong/planner", "code-reviewer": "strong/planner"}
        seen = []

        def runner(agent, model, message, log, title, timeout, cwd):
            seen.append((agent, model))
            if model == "strong/planner" and agent == "code-reviewer":
                return {"exit_code": 1, "provider_error": True, "quota_error": True, "usage": {},
                        "errors": ["provider.quota requires more credits"]}
            return {"provider_error": False, "usage": {}}

        sup = Supervisor(self.ctx, self.pid, "fast/coder", runner=runner, sleep=lambda s: None)
        sup._agent("business-analyst", "m", 1, "spec")
        sup._agent("backend-engineer", "m", 2, "build")
        sup._agent("code-reviewer", "m", 3, "review")        # strong model out of credit -> fallback
        sup._agent("business-analyst", "m", 4, "spec again")  # dead model skipped from now on
        self.assertEqual(seen, [("business-analyst", "strong/planner"), ("backend-engineer", "fast/coder"),
                                ("code-reviewer", "strong/planner"), ("code-reviewer", "fast/coder"),
                                ("business-analyst", "fast/coder")])
        seen.clear()
        picked = Supervisor(self.ctx, self.pid, "user/choice", runner=runner, sleep=lambda s: None)
        picked._agent("business-analyst", "m", 1, "spec")
        self.assertEqual(seen, [("business-analyst", "user/choice")])  # explicit model for every role

    def test_js_rendered_apps_rely_on_browser_e2e_not_static_wiring_or_logged_out_crawl(self):
        ws = self.state.get_project(self.pid)["workspace_path"]
        self.assertEqual(self.ctx.lc.ui_checks(self.pid), ("e2e", "ui_wiring", "ui_crawl"))  # plain HTML
        os.makedirs(os.path.join(ws, "apps", "web", "src"))
        with open(os.path.join(ws, "apps", "web", "src", "Page.tsx"), "w") as f:
            f.write("export const Page = () => <button onClick={go}>Go</button>\n")
        self.assertEqual(self.ctx.lc.ui_checks(self.pid), ("e2e",))
        os.makedirs(os.path.join(ws, "node_modules", "x"))  # dependencies never count
        os.remove(os.path.join(ws, "apps", "web", "src", "Page.tsx"))
        with open(os.path.join(ws, "node_modules", "x", "C.tsx"), "w") as f:
            f.write("x\n")
        self.assertEqual(self.ctx.lc.ui_checks(self.pid), ("e2e", "ui_wiring", "ui_crawl"))

    def test_security_scan_on_existing_repo_flags_only_new_code(self):
        import subprocess as sp
        from core import commands as C
        g = lambda cwd, *a: sp.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=True).stdout
        remote = os.path.join(self.tmp, "r.git"); sp.run(["git", "init", "-q", "--bare", "-b", "main", remote], check=True)
        repo = os.path.join(self.tmp, "app"); os.makedirs(repo)
        g(repo, "init", "-q", "-b", "main"); g(repo, "config", "user.email", "d@e.com"); g(repo, "config", "user.name", "d")
        with open(os.path.join(repo, "Users.tsx"), "w") as f:  # original code: a message, not a secret
            f.write('if (pw.length < 8) errors.password = "At least 8 characters.";\n')
        with open(os.path.join(repo, ".gitignore"), "w") as f:
            f.write(".env\n")
        with open(os.path.join(repo, ".env"), "w") as f:
            f.write("API=http://localhost:4000\n")
        g(repo, "add", "-A"); g(repo, "commit", "-qm", "orig"); g(repo, "remote", "add", "origin", remote); g(repo, "push", "-q", "origin", "main")
        self.ctx.cfg["git"]["enabled"] = True
        pid = C.build(self.ctx, "Add a feature to the app.", repo, heartbeat=False, in_place=True)["project_id"]
        with open(os.path.join(repo, "feature.ts"), "w") as f:  # new code with a real hard-coded key
            f.write('const api_key = "sk_live_abcdef123456";\nconst password = "At least 8 characters.";\n')
        res = self.ctx.lc.run_security_scan(pid)
        hits = {(x["file"].replace("\\", "/"), x["line"]) for x in res["findings"]}
        self.assertIn(("feature.ts", 1), hits)            # real secret in new code: flagged
        self.assertNotIn(("feature.ts", 2), hits)         # a sentence is not a credential
        self.assertFalse(any(f.startswith(("Users.tsx", ".env")) for f, _ in hits), hits)  # original + ignored


if __name__ == "__main__":
    unittest.main()
