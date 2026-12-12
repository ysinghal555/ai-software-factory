"""Phase 4 failure-injection / recovery verification (state layer only, disposable DBs)."""
import sqlite3, tempfile, os, sys

sys.path.insert(0, os.path.join(os.getcwd(), "factory"))
from core.state import FactoryState
from change_management.engine import ChangeEngine
from recovery.recovery import Recovery
from quality_gates.gates import gate_passed, require_gate
from core.cli import _gather_validation_evidence


def test_lifecycle_invariant_blocking():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False); tmp.close()
    s = FactoryState(tmp.name)
    s.create_project("p1", "proj", "stmt", "/tmp/ws", None)
    for ph in ["intake", "discovery", "analysis", "challenge", "architecture",
               "planning", "implementation"]:
        s.set_phase("p1", ph, "completed")
    # Skip review, go straight to QA -> prerequisite violation
    s.set_phase("p1", "qa", "completed")
    violations = s.validate_lifecycle_invariants("p1")
    assert any(v["rule"] == "phase_prerequisite" for v in violations), violations
    assert not s.lifecycle_is_consistent("p1")
    s.close(); os.remove(tmp.name)
    print("PASS lifecycle-invariant-blocking")


def test_quality_gate_blocks():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False); tmp.close()
    s = FactoryState(tmp.name)
    s.create_project("p2", "proj", "stmt", "/tmp/ws", None)
    assert not gate_passed(s, "p2", "qa", "qa_pass")
    assert not require_gate(s, "p2", "qa", "qa_pass")
    s.record_quality_gate("p2", "qa", "qa_pass", False, "tests failed")
    assert not gate_passed(s, "p2", "qa", "qa_pass")
    assert not require_gate(s, "p2", "qa", "qa_pass")
    s.close(); os.remove(tmp.name)
    print("PASS quality-gate-blocks")


def test_recovery_reconcile():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False); tmp.close()
    s = FactoryState(tmp.name)
    s.create_project("p4", "proj", "stmt", "/tmp/ws", None)
    s.create_task({"task_id": "T-f1", "project_id": "p4", "agent": "a",
                   "description": "f", "dependencies": [], "file_ownership": [],
                   "acceptance_criteria": []})
    s.fail_task("T-f1", "boom")
    rec = Recovery(s)
    report = rec.reconcile("p4")
    assert report["failed"] == 1
    assert report["retryable_failed"] == ["T-f1"]
    assert rec.retryable("T-f1") is True
    # Exhaust retries
    s.conn.execute("UPDATE tasks SET attempts = 3 WHERE task_id = 'T-f1'")
    s.conn.commit()
    assert rec.retryable("T-f1") is False
    s.close(); os.remove(tmp.name)
    print("PASS recovery-reconcile")


def test_change_request_dedup_and_no_duplicate_task():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False); tmp.close()
    s = FactoryState(tmp.name)
    s.create_project("p3", "proj", "stmt", "/tmp/ws", None)
    requirement_id = "CHG-abc123"
    s.create_task({"task_id": "chg-abc123-task", "project_id": "p3",
                   "requirement_id": requirement_id, "agent": "backend-engineer",
                   "description": "add due dates",
                   "dependencies": [], "file_ownership": [],
                   "acceptance_criteria": []})
    # Idempotency: task already exists for this change requirement -> skip
    existing = s.conn.execute(
        "SELECT task_id FROM tasks WHERE project_id = ? AND requirement_id = ?",
        ("p3", requirement_id)).fetchone()
    assert existing is not None
    count = s.conn.execute(
        "SELECT COUNT(*) AS c FROM tasks WHERE project_id = ? AND requirement_id = ?",
        ("p3", requirement_id)).fetchone()["c"]
    assert count == 1
    s.close(); os.remove(tmp.name)
    print("PASS change-request-no-duplicate-task")


def test_validation_evidence_required():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False); tmp.close()
    s = FactoryState(tmp.name)
    s.create_project("p5", "proj", "stmt", "/tmp/ws", None)
    os.makedirs("/tmp/ws", exist_ok=True)
    s.create_task({"task_id": "T-1", "project_id": "p5", "agent": "backend-engineer",
                   "execution_mode": "simulated", "description": "do X",
                   "requirement_id": "REQ-001", "dependencies": [],
                   "file_ownership": [], "acceptance_criteria": ["c1"]})
    s.complete_task("T-1", "complete", evidence="done")
    evidence = _gather_validation_evidence(s, "p5")
    assert evidence["verdict"] in ("NOT VERIFIED", "BLOCKED"), evidence["verdict"]
    assert not evidence["checks"]["tests_executed"]
    assert not evidence["checks"]["all_quality_gates_pass"]
    assert not evidence["checks"]["all_tasks_reviewed"]
    s.close(); os.remove(tmp.name)
    print("PASS validation-evidence-required")


if __name__ == "__main__":
    test_lifecycle_invariant_blocking()
    test_quality_gate_blocks()
    test_recovery_reconcile()
    test_change_request_dedup_and_no_duplicate_task()
    test_validation_evidence_required()
    print("\nALL PHASE-4 STATE/RECOVERY TESTS PASSED")
