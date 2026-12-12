"""Mid-run instructions (change requests): recorded, shown to agents, gated, closed on delivery."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "factory"))


class ChangeRequestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = dict(os.environ)
        os.environ.update({"FACTORY_HOME": self.tmp, "FACTORY_DB": os.path.join(self.tmp, "f.db")})
        for k in ("FACTORY_FLOOR_URL", "FACTORY_FLOOR_TOKEN"):
            os.environ.pop(k, None)
        from observability import heartbeat
        self._orig_hb = heartbeat.ensure_running
        heartbeat.ensure_running = lambda *a, **k: False
        from core import commands as C
        from core import config as fconfig
        from core.state import FactoryState
        cfg = fconfig.load_config()
        cfg["git"]["enabled"] = False
        self.C = C
        self.state = FactoryState(fconfig.db_path())
        self.ctx = C.Ctx(self.state, cfg)
        self.pid = C.build(self.ctx, "A tiny notes web page.", None, heartbeat=False)["project_id"]
        self.ws = self.ctx.lc.ws(self.pid)

    def tearDown(self):
        from observability import heartbeat
        heartbeat.ensure_running = self._orig_hb
        self.state.close()
        os.environ.clear()
        os.environ.update(self.env)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, name, text):
        with open(os.path.join(self.ws, name), "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_change_is_recorded_logged_and_reopens_analysis(self):
        res = self.C.change_request(self.ctx, self.pid, "Add a dark mode toggle in the header")
        self.assertTrue(res["ok"])
        cid = res["change_id"]
        self.assertEqual(self.ctx.lc.phase_status(self.pid)["analysis"], "in_progress")
        with open(os.path.join(self.ws, "CHANGES.md"), encoding="utf-8") as fh:
            self.assertIn("dark mode", fh.read())
        self.assertEqual(self.state.count_interventions(self.pid), 1)
        self.assertNotEqual(self.ctx.lc.next(self.pid, auto_run=False)["status"], "WAITING_HUMAN")
        note = self.ctx.lc._changes_note(self.pid, "x")
        self.assertIn(cid, note)
        self.assertIn("CHANGES.md", note)

    def test_change_request_never_waits_on_a_human(self):
        # Found live: a mid-run change was recorded as an intervention without a response and
        # next() returned WAITING_HUMAN, stopping an autonomous run.
        self.C.change_request(self.ctx, self.pid, "Add a daily goal shown next to the count")
        nx = self.ctx.lc.next(self.pid)
        self.assertNotEqual(nx["status"], "WAITING_HUMAN", nx)
        self.assertEqual(self.state.count_interventions(self.pid), 1)  # still honestly counted
        # a real escalation waits only when waiting is switched on (negative timeout)
        os.environ["FACTORY_HUMAN_TIMEOUT_S"] = "-1"
        self.C.escalate(self.ctx, self.pid, "Which payment provider must be used?")
        self.assertEqual(self.ctx.lc.next(self.pid)["status"], "WAITING_HUMAN")

    def test_empty_and_duplicate_changes(self):
        self.assertFalse(self.C.change_request(self.ctx, self.pid, "  ")["ok"])
        a = self.C.change_request(self.ctx, self.pid, "Add export to CSV")
        b = self.C.change_request(self.ctx, self.pid, "add  export to csv")
        self.assertEqual(a["change_id"], b["change_id"])
        self.assertTrue(b["duplicate"])
        self.assertEqual(len(self.ctx.lc.changes(self.pid)), 1)

    def test_gates_need_change_in_requirements_and_tasks(self):
        cid = self.C.change_request(self.ctx, self.pid, "Add export to CSV")["change_id"]
        self.assertEqual(self.ctx.lc.change_gaps(self.pid, "requirements.md"), [cid])
        self._write("requirements.md", f"REQ-9 Export notes as CSV ({cid})")
        self.assertEqual(self.ctx.lc.change_gaps(self.pid, "requirements.md"), [])
        self.assertIn(f"change {cid} not covered in tasks.json", self.ctx.lc.delivery_blockers(self.pid))
        self._write("tasks.json", json.dumps([{"id": "T9", "description": f"CSV export ({cid})"}]))
        self.assertFalse([b for b in self.ctx.lc.delivery_blockers(self.pid) if cid in b])

    def test_two_changes_then_close_on_delivery(self):
        a = self.C.change_request(self.ctx, self.pid, "Add export to CSV")["change_id"]
        b = self.C.change_request(self.ctx, self.pid, "Add a search box")["change_id"]
        self.assertEqual({c["change_id"] for c in self.ctx.lc.open_changes(self.pid)}, {a, b})
        self.ctx.lc.close_changes(self.pid)
        self.assertEqual(self.ctx.lc.open_changes(self.pid), [])
        with open(os.path.join(self.ws, "CHANGES.md"), encoding="utf-8") as fh:
            self.assertIn("(done,", fh.read())

    def test_change_after_delivery_reopens_project(self):
        self.state.conn.execute("UPDATE projects SET status='delivered' WHERE project_id=?", (self.pid,))
        self.state.conn.commit()
        res = self.C.change_request(self.ctx, self.pid, "Add a search box")
        self.assertTrue(res["was_delivered"])
        self.assertEqual(self.state.get_project(self.pid)["status"], "in_progress")

    def test_finished_tasks_stay_finished_when_plan_grows(self):
        self.state.create_task({"task_id": self.ctx.lc._tid(self.pid, "T1"), "project_id": self.pid,
                                "requirement_id": "REQ-1", "description": "notes", "agent": "backend-engineer",
                                "execution_mode": "REAL", "dependencies": [], "file_ownership": [],
                                "acceptance_criteria": ["a"], "test_strategy": "unit"})
        tid = self.ctx.lc._tid(self.pid, "T1")
        self.state.conn.execute("UPDATE tasks SET status='complete' WHERE task_id=?", (tid,))
        self.state.conn.commit()
        self.C.change_request(self.ctx, self.pid, "Add a search box")
        self.assertEqual({t["task_id"]: t["status"] for t in self.state.list_tasks(self.pid)}[tid], "complete")


    def test_phase_over_budget_and_spec_gate(self):
        from quality_gates import artifacts as A
        self.assertEqual(self.ctx.lc.over_budget(self.pid, "analysis"), 0)
        self.state.conn.execute("UPDATE phases SET started_at='2020-01-01T00:00:00+00:00' "
                                "WHERE project_id=? AND phase='analysis'", (self.pid,))
        self.state.conn.commit()
        self.assertGreater(self.ctx.lc.over_budget(self.pid, "analysis"), 15)
        self.assertEqual(A.check_spec(self.ws), ["SPEC.md missing (write it from templates/SPEC.md)"])
        self._write("SPEC.md", "## Understanding\n## Stories\nAC1: Given a When b Then c\n"
                    "## API contract\n## Edge cases\n## Assumptions\n## Out of scope\n")
        self.assertEqual(A.check_spec(self.ws), [])


    def test_unanswered_question_gets_safe_default(self):
        self.C.escalate(self.ctx, self.pid, "Which currency?")
        os.environ["FACTORY_HUMAN_TIMEOUT_S"] = "-1"
        self.assertEqual(self.ctx.lc.next(self.pid, auto_run=False)["status"], "WAITING_HUMAN")
        os.environ.pop("FACTORY_HUMAN_TIMEOUT_S")  # default: decide at once
        self.assertNotEqual(self.ctx.lc.next(self.pid, auto_run=False)["status"], "WAITING_HUMAN")
        row = self.state.conn.execute("SELECT decision FROM interventions").fetchone()
        self.assertEqual(row[0], "auto-default")


if __name__ == "__main__":
    unittest.main()
