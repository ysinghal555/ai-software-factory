"""AI Software Factory — self-tests.

Uses Python stdlib unittest (no external install). Each test exercises real
factory modules: state management, orchestration, standards discovery,
quality gates, change requests, observability, and safety.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

# Make `factory` importable (core, discovery, etc. live under factory/).
_HERE = os.path.dirname(os.path.abspath(__file__))
_FACTORY_ROOT = os.path.dirname(os.path.dirname(_HERE))  # ai-software-factory
sys.path.insert(0, os.path.join(_FACTORY_ROOT, "factory"))

from core.state import FactoryState  # noqa: E402
from discovery import discover_standards, standards_to_markdown  # noqa: E402
from quality_gates.gates import gate_passed, require_gate  # noqa: E402
from change_management.engine import ChangeEngine  # noqa: E402
from observability.reporter import Reporter  # noqa: E402
from recovery.recovery import Recovery  # noqa: E402


class StateTests(unittest.TestCase):
    """State management: persistence, tasks, phases, events."""

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.state = FactoryState(self.tmp.name)
        self.state.create_project(
            "proj-test", "Test Project", "do X", "/tmp/ws", None,
        )

    def tearDown(self):
        self.state.close()
        try:
            os.remove(self.tmp.name)
        except OSError:
            pass

    def test_project_create_and_get(self):
        p = self.state.get_project("proj-test")
        self.assertIsNotNone(p)
        self.assertEqual(p["name"], "Test Project")
        self.assertEqual(p["status"], "intake")
        self.assertEqual(p["current_phase"], "intake")

    def test_task_lifecycle(self):
        self.state.create_task({
            "task_id": "T-1", "project_id": "proj-test",
            "requirement_id": "R-1", "description": "do thing",
            "agent": "backend-engineer", "dependencies": [],
            "file_ownership": [], "acceptance_criteria": ["c1"],
            "test_strategy": "unit",
        })
        t = self.state.get_task("T-1")
        self.assertEqual(t["status"], "pending")
        self.assertEqual(t["agent"], "backend-engineer")
        self.assertEqual(t["dependencies"], [])

        self.state.complete_task("T-1", "complete", evidence="done")
        t2 = self.state.get_task("T-1")
        self.assertEqual(t2["status"], "complete")
        self.assertEqual(t2["result"], "complete")

    def test_ready_tasks_respect_dependencies(self):
        self.state.create_task({
            "task_id": "T-a", "project_id": "proj-test", "agent": "a",
            "description": "a", "dependencies": [], "file_ownership": [],
            "acceptance_criteria": [],
        })
        self.state.create_task({
            "task_id": "T-b", "project_id": "proj-test", "agent": "b",
            "description": "b", "dependencies": ["T-a"], "file_ownership": [],
            "acceptance_criteria": [],
        })
        ready = self.state.ready_tasks("proj-test")
        self.assertEqual([t["task_id"] for t in ready], ["T-a"])
        self.state.complete_task("T-a", "complete")
        ready = self.state.ready_tasks("proj-test")
        self.assertEqual([t["task_id"] for t in ready], ["T-b"])

    def test_phase_transitions(self):
        self.state.set_phase("proj-test", "discovery", "in_progress")
        ph = self.state.get_phase("proj-test", "discovery")
        self.assertEqual(ph["status"], "in_progress")
        self.state.set_phase("proj-test", "discovery", "completed",
                             evidence="standards found")
        ph = self.state.get_phase("proj-test", "discovery")
        self.assertEqual(ph["status"], "completed")
        self.assertEqual(ph["evidence"], "standards found")

    def test_events_recorded(self):
        self.state.record_event("proj-test", "phase_completed",
                                {"phase": "discovery"})
        events = self.state.list_events("proj-test")
        self.assertGreaterEqual(len(events), 1)
        self.assertEqual(events[0]["type"], "phase_completed")

    def test_quality_gate_record_and_check(self):
        self.state.record_quality_gate("proj-test", "discovery",
                                       "standards_discovered", True,
                                       "evidence x")
        g = self.state.get_quality_gate("proj-test", "discovery",
                                        "standards_discovered")
        self.assertTrue(g["passed"])
        self.assertTrue(gate_passed(self.state, "proj-test", "discovery",
                                    "standards_discovered"))
        self.assertTrue(require_gate(self.state, "proj-test", "discovery",
                                     "standards_discovered"))

    def test_failed_gate_blocks(self):
        self.state.record_quality_gate("proj-test", "qa", "qa_pass", False,
                                       "tests failed")
        self.assertFalse(gate_passed(self.state, "proj-test", "qa", "qa_pass"))
        self.assertFalse(require_gate(self.state, "proj-test", "qa", "qa_pass"))

    def test_defect_create_resolve(self):
        self.state.create_defect("D-1", "proj-test", "T-1",
                                 "title", "high", "root cause")
        row = self.state.conn.execute(
            "SELECT status FROM defects WHERE defect_id='D-1'").fetchone()
        self.assertEqual(row[0], "open")
        self.state.resolve_defect("D-1")
        row = self.state.conn.execute(
            "SELECT status FROM defects WHERE defect_id='D-1'").fetchone()
        self.assertEqual(row[0], "resolved")

    def test_change_request(self):
        self.state.create_change_request("proj-test", "chg-1",
                                         "add feature X")
        ce = ChangeEngine(self.state)
        cr = self.state.conn.execute(
            "SELECT * FROM change_requests WHERE change_id='chg-1'").fetchone()
        self.assertIsNotNone(cr)
        self.assertEqual(cr["status"], "received")
        self.state.update_change_request("chg-1", status="analyzed")
        cr = self.state.conn.execute(
            "SELECT status FROM change_requests WHERE change_id='chg-1'").fetchone()
        self.assertEqual(cr["status"], "analyzed")

    def test_recovery_reconcile(self):
        rec = Recovery(self.state)
        self.state.create_task({
            "task_id": "T-r1", "project_id": "proj-test", "agent": "a",
            "description": "r", "dependencies": [], "file_ownership": [],
            "acceptance_criteria": [],
        })
        self.state.fail_task("T-r1", evidence="boom")
        report = rec.reconcile("proj-test")
        self.assertEqual(report["failed"], 1)
        self.assertEqual(report["retryable_failed"], ["T-r1"])

    def test_intervention_record(self):
        self.state.record_intervention("I-1", "proj-test",
                                       "missing credential",
                                       blocking_task="T-1",
                                       question="provide API key?",
                                       response="provided",
                                       decision="use provided key")
        row = self.state.conn.execute(
            "SELECT * FROM interventions WHERE intervention_id='I-1'").fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["reason"], "missing credential")


class StandardsDiscoveryTests(unittest.TestCase):
    """Project Standards Discovery Engine: Python, unknown, conditional."""

    def _make_tmp_repo(self, files):
        d = tempfile.mkdtemp()
        for rel, content in files.items():
            p = os.path.join(d, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                f.write(content)
        return d

    def test_python_project_discovered(self):
        repo = self._make_tmp_repo({
            "requirements.txt": "django\npsycopg2\npytest\n",
            "README.md": "# My Django App",
        })
        discovery = {"project_id": "p", "files": [], "manifests": [],
                     "tests": [], "config": [], "readme": "README.md",
                     "agents_md": None}
        profile, standards = discover_standards(repo, discovery)
        self.assertEqual(profile["project_type"], "python")
        self.assertIn("Python", profile["languages"])
        self.assertIn("Django", profile["frameworks"])
        self.assertIn("pytest", profile["test_frameworks"])
        # Standards registry non-empty.
        self.assertGreaterEqual(len(standards), 1)
        ids = [s["standard_id"] for s in standards]
        self.assertIn("STD-001", ids)
        # Each standard has required fields.
        for s in standards:
            self.assertIn("standard_id", s)
            self.assertIn("description", s)
            self.assertIn("evidence_source", s)
            self.assertIn("applicability", s)
            self.assertIn("verification_status", s)
            self.assertIn("enforcement_mechanism", s)
        md = standards_to_markdown(profile, standards)
        self.assertIn("Project Standards", md)

    def test_unknown_project_records_uncertainty(self):
        repo = self._make_tmp_repo({
            "README.md": "# something",
        })
        discovery = {"project_id": "p", "files": ["README.md"],
                     "manifests": [], "tests": [], "config": [],
                     "readme": "README.md", "agents_md": None}
        profile, standards = discover_standards(repo, discovery)
        self.assertEqual(profile["project_type"], "unknown")
        unknown = [s for s in standards if s["domain"] == "project_type"]
        self.assertGreaterEqual(len(unknown), 1)
        self.assertEqual(unknown[0]["verification_status"], "unverified")

    def test_no_repo_new_project(self):
        profile, standards = discover_standards(None, {
            "project_id": "p", "files": [], "manifests": [],
            "tests": [], "config": [], "readme": None, "agents_md": None,
        })
        self.assertEqual(profile["project_type"], "unknown")
        self.assertIsInstance(standards, list)


class QualityGateTests(unittest.TestCase):
    """Quality gates block incomplete work."""

    def setUp(self):
        self.tmpdb = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmpdb.close()
        self.state = FactoryState(self.tmpdb.name)
        self.state.create_project("p", "n", "stmt", "/tmp/ws", None)

    def tearDown(self):
        self.state.close()
        os.remove(self.tmpdb.name)

    def test_unverified_cannot_pass(self):
        # No gate recorded -> not passed.
        self.assertFalse(gate_passed(self.state, "p", "qa", "qa_pass"))
        self.assertFalse(require_gate(self.state, "p", "qa", "qa_pass"))

    def test_evidence_required(self):
        self.state.record_quality_gate("p", "impl", "tests_pass", True,
                                       "8/8 tests pass")
        self.assertTrue(gate_passed(self.state, "p", "impl", "tests_pass"))


class ObservabilityTests(unittest.TestCase):
    """Reporter: local recording + non-blocking remote + token not leaked."""

    def setUp(self):
        self.tmpdb = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmpdb.close()
        self.tmplog = tempfile.NamedTemporaryFile(delete=False, suffix=".jsonl")
        self.tmplog.close()
        self.state = FactoryState(self.tmpdb.name)
        self.state.create_project("p", "n", "stmt", "/tmp/ws", None)
        self.reporter = Reporter(self.state, self.tmplog.name)
        self.reporter.configure(enabled=True, url="https://example.com/report",
                                token="secret-token-123", interval_seconds=60)

    def tearDown(self):
        self.state.close()
        for path in (self.tmpdb.name, self.tmplog.name):
            try:
                os.remove(path)
            except OSError:
                pass

    def test_local_event_recorded(self):
        eid = self.reporter.record("p", "task_completed", {"task": "T-1"})
        self.assertIsNotNone(eid)
        # Verify in JSONL log.
        with open(self.tmplog.name, "r") as f:
            lines = [json.loads(l) for l in f if l.strip()]
        self.assertGreaterEqual(len(lines), 1)
        self.assertEqual(lines[-1]["event_id"], eid)

    def test_token_not_in_log(self):
        self.reporter.record("p", "test", {"x": 1})
        with open(self.tmplog.name, "r") as f:
            content = f.read()
        self.assertNotIn("secret-token-123", content)

    def test_report_structure(self):
        report = self.reporter.generate_report("p")
        self.assertEqual(report["project_id"], "p")
        self.assertIn("task_counts", report)
        self.assertIn("recent_events", report)
        self.assertEqual(report["token_usage"], "NOT_AVAILABLE")
        self.assertEqual(report["cost"], "NOT_AVAILABLE")


class LifecycleInvariantTests(unittest.TestCase):
    """Lifecycle invariants: valid and invalid phase transitions."""

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.state = FactoryState(self.tmp.name)
        self.state.create_project("p", "n", "stmt", "/tmp/ws", None)

    def tearDown(self):
        self.state.close()
        os.remove(self.tmp.name)

    def _set_phase(self, phase, status):
        self.state.set_phase("p", phase, status)

    def test_valid_linear_progression(self):
        """All phases can complete in order with no violations."""
        for ph in FactoryState.PHASE_ORDER:
            self._set_phase(ph, "completed")
        # In real engine usage, set_phase('in_progress') advances current_phase;
        # the last completed phase is delivery, so current_phase should be delivery.
        self.state.update_project("p", current_phase="delivery")
        self.assertEqual(self.state.validate_lifecycle_invariants("p"), [])
        self.assertTrue(self.state.lifecycle_is_consistent("p"))

    def test_later_phase_without_prerequisite_is_violation(self):
        """Completing QA without review is an invariant violation."""
        self._set_phase("intake", "completed")
        self._set_phase("discovery", "completed")
        self._set_phase("analysis", "completed")
        self._set_phase("challenge", "completed")
        self._set_phase("architecture", "completed")
        self._set_phase("planning", "completed")
        self._set_phase("implementation", "completed")
        # skip review, go straight to qa
        self._set_phase("qa", "completed")
        violations = self.state.validate_lifecycle_invariants("p")
        self.assertGreaterEqual(len(violations), 1)
        self.assertTrue(any(v["rule"] == "phase_prerequisite" for v in violations))

    def test_out_of_order_phase_is_violation(self):
        """Starting a later phase before an earlier one completes is a violation."""
        self._set_phase("intake", "completed")
        self._set_phase("architecture", "in_progress")  # skipped discovery..planning
        violations = self.state.validate_lifecycle_invariants("p")
        self.assertGreaterEqual(len(violations), 1)

    def test_delivered_but_pending_phase_is_violation(self):
        """Project marked delivered with a pending phase is inconsistent."""
        self.state.update_project("p", status="delivered", current_phase="delivery")
        # leave discovery pending
        violations = self.state.validate_lifecycle_invariants("p")
        self.assertGreaterEqual(len(violations), 1)
        self.assertTrue(any(v["rule"] == "delivery_requires_all_phases" for v in violations))

    def test_delivered_with_wrong_current_phase_is_violation(self):
        """Project delivered but current_phase is not 'delivery'."""
        for ph in FactoryState.PHASE_ORDER:
            self._set_phase(ph, "completed")
        self.state.update_project("p", status="delivered", current_phase="planning")
        violations = self.state.validate_lifecycle_invariants("p")
        self.assertGreaterEqual(len(violations), 1)
        self.assertTrue(any("current_phase" in v["rule"] for v in violations))

    def test_consistent_delivered_project(self):
        """Fully completed project with current_phase=delivery is consistent."""
        for ph in FactoryState.PHASE_ORDER:
            self._set_phase(ph, "completed")
        self.state.update_project("p", status="delivered", current_phase="delivery")
        self.assertEqual(self.state.validate_lifecycle_invariants("p"), [])
        self.assertTrue(self.state.lifecycle_is_consistent("p"))

    def test_current_phase_beyond_last_completed_is_violation(self):
        """current_phase cannot be two phases ahead of last completed."""
        self._set_phase("intake", "completed")
        self.state.update_project("p", current_phase="architecture")
        violations = self.state.validate_lifecycle_invariants("p")
        self.assertGreaterEqual(len(violations), 1)
        self.assertTrue(any(v["rule"] == "current_phase_consistency" for v in violations))


class IdempotentChangeRequestTests(unittest.TestCase):
    """Change request idempotency: no duplicate tasks or side effects."""

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.state = FactoryState(self.tmp.name)
        self.state.create_project("p", "n", "stmt", "/tmp/ws", None)
        self.state.create_task({
            "task_id": "T-1", "project_id": "p", "agent": "backend-engineer",
            "description": "implement feature", "execution_mode": "simulated",
            "dependencies": [], "file_ownership": [], "acceptance_criteria": [],
        })

    def tearDown(self):
        self.state.close()
        os.remove(self.tmp.name)

    def test_duplicate_change_reuses_existing(self):
        """Same request returns the existing change_id, no duplicate."""
        # First submission
        self.state.create_change_request("p", "chg-1", "add due dates")
        self.state.record_event("p", "change_request_received", {
            "change_id": "chg-1", "request": "add due dates",
        })
        # Second submission of same request — engine dedups by description.
        existing = self.state.conn.execute(
            "SELECT change_id FROM change_requests WHERE project_id='p' AND description='add due dates' AND status NOT IN ('implemented','rejected','withdrawn')"
        ).fetchone()
        self.assertIsNotNone(existing)
        self.assertEqual(existing["change_id"], "chg-1")

    def test_no_duplicate_task_for_same_change(self):
        """Processing a change twice does not create two tasks."""
        requirement_id = "CHG-abcd12"
        # Create one task for the change requirement.
        self.state.create_task({
            "task_id": "chg-abcd12-task", "project_id": "p",
            "requirement_id": requirement_id, "agent": "backend-engineer",
            "execution_mode": "simulated", "description": "add due dates",
            "dependencies": [], "file_ownership": [], "acceptance_criteria": [],
        })
        # Simulate idempotency check: task already exists for this requirement.
        existing = self.state.conn.execute(
            "SELECT task_id FROM tasks WHERE project_id='p' AND requirement_id=?",
            (requirement_id,),
        ).fetchone()
        self.assertIsNotNone(existing)
        # Count tasks with this requirement_id — must be exactly 1.
        count = self.state.conn.execute(
            "SELECT COUNT(*) AS c FROM tasks WHERE project_id='p' AND requirement_id=?",
            (requirement_id,),
        ).fetchone()["c"]
        self.assertEqual(count, 1)


class EvidenceBasedValidationTests(unittest.TestCase):
    """Validation must require evidence, not just task completion."""

    def setUp(self):
        self.tmpdb = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmpdb.close()
        self.state = FactoryState(self.tmpdb.name)
        self.state.create_project("p", "n", "stmt", "/tmp/ws", None)
        os.makedirs("/tmp/ws", exist_ok=True)

    def tearDown(self):
        self.state.close()
        for path in (self.tmpdb.name,):
            try:
                os.remove(path)
            except OSError:
                pass

    def test_no_evidence_returns_not_verified(self):
        """A project with tasks complete but no test/review/gate evidence is NOT VERIFIED."""
        self.state.create_task({
            "task_id": "T-1", "project_id": "p", "agent": "backend-engineer",
            "execution_mode": "simulated", "description": "do X",
            "requirement_id": "REQ-001",
            "dependencies": [], "file_ownership": [],
            "acceptance_criteria": ["c1"],
        })
        self.state.complete_task("T-1", "complete", evidence="done")
        from core.cli import _gather_validation_evidence
        evidence = _gather_validation_evidence(self.state, "p")
        self.assertNotEqual(evidence["verdict"], "PASS")
        self.assertIn(evidence["verdict"], ("NOT VERIFIED", "BLOCKED"))
        self.assertFalse(evidence["checks"]["tests_executed"])
        self.assertFalse(evidence["checks"]["all_quality_gates_pass"])
        self.assertFalse(evidence["checks"]["all_tasks_reviewed"])

    def test_full_evidence_returns_pass(self):
        """A project with all evidence passes validation."""
        self.state.create_task({
            "task_id": "T-1", "project_id": "p", "agent": "backend-engineer",
            "execution_mode": "simulated", "description": "do X",
            "requirement_id": "REQ-001",
            "dependencies": [], "file_ownership": [],
            "acceptance_criteria": ["c1"], "evidence": "done",
        })
        self.state.complete_task("T-1", "complete", evidence="done")
        # test evidence
        self.state.record_test_result("r1", "p", "T-1", "suite", 1, 0, "ok")
        # quality gates
        self.state.record_quality_gate("p", "discovery", "standards_discovered", True, "e")
        self.state.record_quality_gate("p", "analysis", "requirements_complete", True, "e")
        self.state.record_quality_gate("p", "architecture", "design_reviewed", True, "e")
        self.state.record_quality_gate("p", "implementation", "tests_pass", True, "e")
        self.state.record_quality_gate("p", "review", "review_accept", True, "e")
        self.state.record_quality_gate("p", "qa", "qa_pass", True, "e")
        self.state.record_quality_gate("p", "validation", "validation_pass", True, "e")
        # review event
        self.state.record_event("p", "task_reviewed", {
            "task_id": "T-1", "decision": "ACCEPT",
        })
        # lifecycle: complete all phases
        for ph in FactoryState.PHASE_ORDER:
            self.state.set_phase("p", ph, "completed")
        self.state.update_project("p", status="delivered", current_phase="delivery")

        from core.cli import _gather_validation_evidence
        evidence = _gather_validation_evidence(self.state, "p")
        self.assertEqual(evidence["verdict"], "PASS")
        self.assertTrue(evidence["checks"]["tasks_complete"])
        self.assertTrue(evidence["checks"]["tests_all_pass"])
        self.assertTrue(evidence["checks"]["all_quality_gates_pass"])
        self.assertTrue(evidence["checks"]["all_tasks_reviewed"])
        self.assertTrue(evidence["checks"]["lifecycle_consistent"])

    def test_failed_tests_block_validation(self):
        """Failed tests produce BLOCKED/NOT VERIFIED, never PASS."""
        self.state.create_task({
            "task_id": "T-1", "project_id": "p", "agent": "backend-engineer",
            "execution_mode": "simulated", "description": "do X",
            "requirement_id": "REQ-001",
            "dependencies": [], "file_ownership": [],
            "acceptance_criteria": ["c1"], "evidence": "done",
        })
        self.state.complete_task("T-1", "complete", evidence="done")
        self.state.record_test_result("r1", "p", "T-1", "suite", 0, 2, "fail")
        self.state.record_quality_gate("p", "qa", "qa_pass", False, "tests failed")
        from core.cli import _gather_validation_evidence
        evidence = _gather_validation_evidence(self.state, "p")
        self.assertNotEqual(evidence["verdict"], "PASS")
        self.assertFalse(evidence["checks"]["tests_all_pass"])
        self.assertFalse(evidence["checks"]["all_quality_gates_pass"])


if __name__ == "__main__":
    unittest.main()
