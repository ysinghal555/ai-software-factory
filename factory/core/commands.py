"""Evidence API behind the CLI. Every engineering fact is produced or verified here.

Agents never report numbers or verdicts directly; they call these commands,
which run tests, inspect files, record reviews, commit, and gate delivery.
"""

from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from core import config as fconfig
from core.lifecycle import CLI, Lifecycle, PHASES
from core.state import FactoryState
from observability.audit import AuditLog
from observability.floor_reporter import FloorReporter
from quality_gates import artifacts, test_runner, ui_wiring


# ======================================================================= context

class Ctx:
    """Wires state, config, audit, Floor reporting, git and the lifecycle."""

    def __init__(self, state: FactoryState, cfg: Optional[Dict[str, Any]] = None):
        self.state = state
        self.cfg = cfg or fconfig.load_config()
        self.audit = AuditLog(os.path.join(fconfig.state_dir(), "audit.jsonl"), self._ws_for)
        self.reporter = FloorReporter(state, self.cfg, fconfig.state_dir(), fconfig.factory_root())
        self.lc = Lifecycle(state, self.cfg, self.audit, self.reporter, self.publisher)

    def _ws_for(self, pid: str) -> Optional[str]:
        p = self.state.get_project(pid)
        return p.get("workspace_path") if p else None

    def publisher(self, project: Dict[str, Any]):
        git = self.cfg.get("git") or {}
        if not git.get("enabled"):
            return None
        from vcs.publisher import Publisher
        return Publisher(project["workspace_path"], git,
                         remote_url=os.environ.get("FACTORY_GIT_REMOTE_OVERRIDE"))


# ======================================================================= project setup

def build(ctx: Ctx, problem: str, repo: Optional[str], heartbeat: bool = True,
          model: Optional[str] = None, in_place: bool = False) -> Dict[str, Any]:
    from vcs.naming import fallback_slug
    st = ctx.state
    pid = f"proj_{uuid.uuid4().hex[:10]}"
    if in_place:
        # Existing-repo mode: the feature is built INSIDE this repository (e.g. the team's fork
        # the organisers review) and pushed to its own `origin`; nothing is copied or created.
        if not repo or not os.path.isdir(os.path.join(os.path.abspath(repo), ".git")):
            raise FileNotFoundError(f"--in-place needs an existing git repository: {repo}")
        ws = repo = os.path.abspath(repo)
    else:
        ws = os.path.join(fconfig.workspaces_dir(), pid)
        os.makedirs(ws, exist_ok=True)
    if repo and not in_place:
        repo = os.path.abspath(repo)
        if not os.path.isdir(repo):
            raise FileNotFoundError(f"repository path not found: {repo}")
        # Work on a copy: the original repository is never modified.
        shutil.copytree(repo, ws, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("node_modules", ".venv", "venv", "__pycache__"))
    with open(os.path.join(ws, "PROBLEM_STATEMENT.txt"), "w", encoding="utf-8") as f:
        f.write(problem)
    st.create_project(pid, fallback_slug(problem), problem, ws, repo)
    st.update_project(pid, model=model or ctx.cfg["model"], in_place=1 if in_place else 0)
    if in_place:
        _adopt_existing_repo(ctx, pid, ws)
    st.set_phase(pid, "intake", "in_progress")
    st.record_event(pid, "project_started", {"workspace": ws, "repo_path": repo})
    st.set_activity(pid, "Intake: project created, problem statement preserved", "working")
    capture_usage_baseline(ctx, pid)
    ctx.audit.log("cli", "project.build", pid, args={"problem": problem[:500], "repo": repo})
    pipeline = ctx.reporter.pipeline(pid)
    hb = None
    # FACTORY_HEARTBEAT=0 turns the heartbeat off on a local machine; on by default
    if heartbeat and os.environ.get("FACTORY_HEARTBEAT", "1") != "0":
        from observability import heartbeat as hbmod
        hb = hbmod.ensure_running(pid)
    return {"project_id": pid, "workspace": ws, "pipeline": pipeline, "heartbeat": hb}


def _adopt_existing_repo(ctx: Ctx, pid: str, ws: str) -> None:
    """Intake for an existing repo, deterministic: keep its name and `origin`, commit as the
    factory's own git identity (repo-local config only), keep factory logs out of git via
    .git/info/exclude (the repo's own .gitignore is not touched), never create a new repo."""
    import subprocess as sp
    g = lambda *a: sp.run(["git", *a], cwd=ws, capture_output=True, text=True, encoding="utf-8",
                          errors="replace")
    name = os.path.basename(ws.rstrip("\\/")).lower()
    url = g("remote", "get-url", "origin").stdout.strip()
    branch = g("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    ident_name = os.environ.get("FACTORY_GIT_NAME") or _dotenv("FACTORY_GIT_NAME") or "factory-bot"
    ident_mail = (os.environ.get("FACTORY_GIT_EMAIL") or _dotenv("FACTORY_GIT_EMAIL")
                  or "factory-bot@users.noreply.github.com")
    g("config", "user.name", ident_name)
    g("config", "user.email", ident_mail)
    excl = os.path.join(ws, ".git", "info", "exclude")
    os.makedirs(os.path.dirname(excl), exist_ok=True)
    have = open(excl, encoding="utf-8").read() if os.path.isfile(excl) else ""
    with open(excl, "a", encoding="utf-8") as f:
        for line in (".factory/", ".venv/", "__pycache__/"):
            if line not in have:
                f.write(("\n" if have and not have.endswith("\n") else "") + line + "\n")
                have += line + "\n"
    repo_url = url[:-4] if url.endswith(".git") else url
    ctx.state.update_project(pid, slug=name, name=name, repo_url=repo_url or None,
                             description=f"Feature built on the existing {name} repository")
    ctx.state.set_activity(pid, f"Existing repo '{name}' on branch {branch}; pushes go to its origin")
    ctx.audit.log("factory", "repo.adopt", pid, result={"repo": ws, "origin": repo_url, "branch": branch,
                                                         "identity": ident_name})
    ctx.lc.commit(pid, f"chore(intake): {name} - problem statement", paths=["PROBLEM_STATEMENT.txt"])


def _dotenv(key: str) -> Optional[str]:
    try:
        for line in open(os.path.join(fconfig.factory_root(), ".env"), encoding="utf-8"):
            k, _, v = line.strip().partition("=")
            if k.strip() == key and v.strip():
                return v.strip().strip('"').strip("'")
    except OSError:
        pass
    return None


def capture_usage_baseline(ctx: Ctx, pid: str) -> None:
    from observability.usage import read_opencode_stats
    base = read_opencode_stats(fconfig.factory_root()) or {}
    ctx.state.conn.execute("UPDATE projects SET usage_baseline = ? WHERE project_id = ?",
                           (json.dumps(base), pid))
    ctx.state.conn.commit()


def name_project(ctx: Ctx, pid: str, name: str, description: str) -> Dict[str, Any]:
    from vcs.naming import fallback_slug, validate_name, with_suffix
    st = ctx.state
    p = ctx.lc.project(pid)
    if p.get("slug") and (p.get("repo_url") or not (ctx.cfg.get("git") or {}).get("enabled")):
        return {"ok": True, "name": p["slug"], "repo_url": p.get("repo_url"), "note": "already named"}
    attempts = (p.get("name_attempts") or 0) + 1
    st.conn.execute("UPDATE projects SET name_attempts = ? WHERE project_id = ?", (attempts, pid))
    st.conn.commit()
    name = (name or "").strip().lower()
    errs = validate_name(name)
    if not description or len(description.strip()) < 15:
        errs.append("description must be one meaningful sentence (15-300 chars)")
    if errs and attempts >= 3:
        name = fallback_slug(p["problem_statement"])
        description = description or p["problem_statement"][:280]
        errs = []
    if errs:
        return {"ok": False, "errors": errs, "attempts": attempts}
    git = ctx.cfg.get("git") or {}
    pub = ctx.publisher(p)
    result: Dict[str, Any] = {"ok": True, "name": name}
    if pub:
        try:
            if not pub.remote_url and git.get("owner"):
                n = 2
                base = name
                while pub.remote_exists(git["owner"], name) and n < 20:
                    name = with_suffix(base, n)
                    n += 1
            result["name"] = name
            pub.init_local()
            try:
                url = pub.create_remote(name, description.strip()[:300])
                result["repo_url"] = url
                st.update_project(pid, repo_url=url)
            except Exception as e:  # noqa: BLE001  - remote is optional; local commits continue
                result["remote_error"] = str(e)[:300]
                ctx.lc.add_defect(pid, f"GitHub repo creation failed: {str(e)[:150]}", "low",
                                  source="git-remote")
        except Exception as e:  # noqa: BLE001
            result["git_error"] = str(e)[:300]
    st.update_project(pid, slug=name, name=name, description=description.strip()[:300])
    st.set_activity(pid, f"Project named '{name}'" + (" - private repo created" if result.get("repo_url") else ""))
    if pub and pub.is_repo():
        c = ctx.lc.commit(pid, f"chore(intake): {name} - problem statement")
        result["commit"] = {k: c.get(k) for k in ("committed", "sha", "pushed", "push_error")}
    return result


# ======================================================================= tests and checks

def _record_suite(ctx: Ctx, pid: str, kind: str, res: Dict[str, Any], task_id: Optional[str]) -> str:
    rid = f"res-{uuid.uuid4().hex[:8]}"
    out = res.get("tail") or ""
    if res.get("note"):
        out = f"[factory] {res['note']}\n{out}"
    ctx.state.record_test_result(rid, pid, task_id, kind, int(res.get("passed", 0)), int(res.get("failed", 0)),
                                 out[-8000:], kind=kind, command=res.get("command"),
                                 exit_code=res.get("exit_code"), log_path=res.get("log_path"))
    ctx.audit.log("factory", f"test.{kind}", pid,
                  args={"task": task_id, "command": res.get("command")},
                  result={k: res.get(k) for k in ("passed", "failed", "collected", "exit_code", "note",
                                                  "log_path")})
    return rid


def run_tests(ctx: Ctx, pid: str, suite: str, task_id: Optional[str] = None) -> Dict[str, Any]:
    ws = ctx.lc.ws(pid)
    ctx.lc.activity(pid, f"Running {suite} tests" + (f" for {task_id}" if task_id else ""))
    res = test_runner.run_suite(ws, suite)
    res["result_id"] = _record_suite(ctx, pid, suite, res, task_id)
    ctx.lc.activity(pid, f"{suite} tests: {res['passed']} passed, {res['failed']} failed")
    return res


def ui_check(ctx: Ctx, pid: str) -> Dict[str, Any]:
    ws = ctx.lc.ws(pid)
    res = ui_wiring.check(ws)
    errors = res["errors"]
    ok = res["ok"] and res["checked"]["html_files"] > 0
    if res["checked"]["html_files"] == 0:
        errors = ["no HTML files found"]
    summary = {"passed": res["checked"]["interactive_elements"] if ok else 0, "failed": len(errors),
               "tail": "\n".join(errors + ["warnings:"] + res["warnings"]),
               "command": "ui_wiring.check", "exit_code": 0 if ok else 1}
    _record_suite(ctx, pid, "ui_wiring", summary, None)
    return {"ok": ok, **res, "errors": errors}


def ui_crawl(ctx: Ctx, pid: str) -> Dict[str, Any]:
    from tools import e2e_harness
    ws = ctx.lc.ws(pid)
    ctx.lc.activity(pid, "Browser crawl: clicking every visible control")
    test_runner.ensure_env(ws)
    res = e2e_harness.run(ws)
    summary = {"passed": res.get("controls_clicked", 0) if res["ok"] else 0,
               "failed": len(res.get("failures", [])),
               "tail": "\n".join(res.get("failures", [])) or f"{res.get('controls_clicked')} controls OK",
               "command": "e2e_harness.crawl", "exit_code": 0 if res["ok"] else 1}
    _record_suite(ctx, pid, "ui_crawl", summary, None)
    return {k: v for k, v in res.items() if k != "results"}


def qa_run(ctx: Ctx, pid: str) -> Dict[str, Any]:
    """Full QA: unit (+ e2e, UI wiring, browser crawl for UI projects). Failures become defects."""
    lc = ctx.lc
    out: Dict[str, Any] = {}
    unit = run_tests(ctx, pid, "unit")
    out["unit"] = {k: unit[k] for k in ("passed", "failed", "collected", "note", "log_path")}
    if not unit["ok"]:
        lc.add_defect(pid, f"Unit tests failing: {unit['failed']} failed of {unit['collected']}",
                      "high", root_cause=unit["tail"][-4000:], source="qa-unit")
    if lc.is_ui(pid):
        e2e = run_tests(ctx, pid, "e2e")
        out["e2e"] = {k: e2e[k] for k in ("passed", "failed", "collected", "note", "log_path")}
        if not e2e["ok"]:
            lc.add_defect(pid, f"Browser e2e tests failing: {e2e['failed']} failed of {e2e['collected']}",
                          "high", root_cause=e2e["tail"][-4000:], source="qa-e2e")
        required = lc.ui_checks(pid)
        w = ui_check(ctx, pid)
        out["ui_wiring"] = {"ok": w["ok"], "errors": w["errors"],
                            "required": "ui_wiring" in required}
        if not w["ok"] and "ui_wiring" in required:
            lc.add_defect(pid, "UI wiring: dead/unwired controls: " + "; ".join(w["errors"])[:200],
                          "high", root_cause="\n".join(w["errors"]), source="qa-ui-wiring")
        c = ui_crawl(ctx, pid)
        out["ui_crawl"] = {"ok": c["ok"], "controls_clicked": c.get("controls_clicked"),
                           "failures": c.get("failures"), "required": "ui_crawl" in required}
        if not c["ok"] and "ui_crawl" in required:
            lc.add_defect(pid, "Browser crawl: controls with no effect / console errors: "
                          + "; ".join(c.get("failures", []))[:200], "high",
                          root_cause="\n".join(c.get("failures", [])), source="qa-ui-crawl")
    out["ok"] = not lc._qa_problems(pid)
    return out


# ======================================================================= tasks

def task_submit(ctx: Ctx, pid: str, task_id: str) -> Dict[str, Any]:
    st, lc = ctx.state, ctx.lc
    t = st.get_task(task_id)
    if not t or t["project_id"] != pid:
        return {"ok": False, "error": f"unknown task {task_id}"}
    if t["status"] not in ("in_progress", "pending"):
        return {"ok": False, "error": f"task is {t['status']}; only in-progress tasks can be submitted"}
    ws = lc.ws(pid)
    missing = [f for f in t["file_ownership"] if not os.path.exists(os.path.join(ws, f))]
    res = run_tests(ctx, pid, "unit", task_id)
    attempts = (t.get("attempts") or 0) + 1
    st.set_task_field(task_id, attempts=attempts)
    max_submits = 3 * lc._limit("max_task_attempts", 3)
    problems = []
    if missing:
        problems.append(f"files listed for this task do not exist: {missing}")
    if not res["ok"]:
        problems.append(f"unit tests: passed={res['passed']} failed={res['failed']} ({res.get('note') or ''})")
    if problems:
        if attempts >= max_submits:
            st.fail_task(task_id, evidence="; ".join(problems))
            lc.log(pid, "task.failed", args={"task": task_id, "attempts": attempts})
        return {"ok": False, "problems": problems, "attempts": attempts, "max_attempts": max_submits,
                "test_output_tail": res["tail"][-3000:]}
    evidence = json.dumps({"files": t["file_ownership"], "unit_result": res["result_id"],
                           "passed": res["passed"], "fingerprint": artifacts.fingerprint(ws)})
    st.mark_implemented(task_id, evidence)
    st.set_task_field(task_id, execution_mode="REAL")
    st.record_event(pid, "task_implemented", {"task_id": task_id, "passed": res["passed"]})
    lc.activity(pid, f"{task_id} implemented ({res['passed']} tests passing) - awaiting code review")
    return {"ok": True, "status": "implemented", "passed": res["passed"],
            "next": ("DONE - your task is submitted and the factory verified the tests. STOP NOW and "
                     "end your reply. Do not run any more commands: an independent code reviewer "
                     "(a different agent) reviews it next.")}


def review_record(ctx: Ctx, pid: str, task_id: Optional[str], decision: str, notes: str,
                  reviewer: str = "code-reviewer") -> Dict[str, Any]:
    st, lc = ctx.state, ctx.lc
    decision = decision.upper().strip()
    if decision not in ("ACCEPT", "REJECT", "REWORK"):
        return {"ok": False, "error": "decision must be ACCEPT, REJECT or REWORK"}
    if decision != "ACCEPT" and len((notes or "").strip()) < 10:
        return {"ok": False, "error": "REJECT/REWORK needs specific notes (file:line, what to fix)"}
    ws = lc.ws(pid)
    rid = f"rev-{uuid.uuid4().hex[:8]}"
    if task_id:
        t = st.get_task(task_id)
        if not t or t["project_id"] != pid:
            return {"ok": False, "error": f"unknown task {task_id}"}
        if t["status"] != "implemented":
            return {"ok": False, "error": f"task is {t['status']}; it must be submitted (tests green) first"}
        try:
            fp_submit = json.loads(t.get("evidence") or "{}").get("fingerprint")
        except json.JSONDecodeError:
            fp_submit = None
        if fp_submit and fp_submit != artifacts.fingerprint(ws):
            st.start_task(task_id)
            st.conn.execute("UPDATE tasks SET status='in_progress' WHERE task_id=?", (task_id,))
            st.conn.commit()
            lc.log(pid, "review.invalidated", args={"task": task_id})
            return {"ok": False, "error": "source changed after the task was submitted (reviewers must not "
                                          "edit code). The task goes back to the engineer to resubmit."}
        st.record_review(rid, pid, task_id, decision, notes, reviewer)
        if decision == "ACCEPT":
            ev = json.loads(t["evidence"])
            ev["review"] = rid
            st.complete_task(task_id, "complete", evidence=json.dumps(ev))
            st.set_task_field(task_id, execution_mode="REAL")
            st.record_event(pid, "task_reviewed", {"task_id": task_id, "decision": "ACCEPT"})
            c = lc.commit(pid, f"feat({task_id}): {t['description'][:60]}\n\nRefs: {t['requirement_id']}\n"
                               f"Tests: {ev.get('passed')} passed\nReviewed-by: {reviewer}", task_id)
            if c.get("sha"):
                st.set_task_field(task_id, commit_sha=c["sha"])
            lc.activity(pid, f"{task_id} accepted and committed" + (" + pushed" if c.get("pushed") else ""))
            return {"ok": True, "decision": "ACCEPT", "commit": {k: c.get(k) for k in
                                                                  ("committed", "sha", "pushed", "push_error",
                                                                   "reason", "error", "blocked", "problems")
                                                                  if k in c}}
        cycles = (t.get("review_cycles") or 0) + 1
        st.set_task_field(task_id, review_cycles=cycles, status="in_progress")
        st.record_event(pid, "task_reviewed", {"task_id": task_id, "decision": decision})
        if cycles > lc._limit("max_review_cycles", 3):
            st.fail_task(task_id, evidence=f"rejected {cycles} times: {notes[:200]}")
        lc.activity(pid, f"{task_id} {decision} by code review (cycle {cycles}) - back to engineer")
        return {"ok": True, "decision": decision, "review_cycles": cycles}
    # Whole-project review.
    st.record_review(rid, pid, None, decision, notes, reviewer)
    st.record_event(pid, "project_reviewed", {"decision": decision})
    if decision != "ACCEPT":
        lc.add_defect(pid, f"Project code review {decision}: {notes[:200]}", "high", root_cause=notes,
                      source=f"project-review-{rid}")
    lc.activity(pid, f"Project review: {decision}")
    return {"ok": True, "decision": decision}


# ======================================================================= defects

def defect_add(ctx: Ctx, pid: str, title: str, severity: str, task_id: Optional[str],
               details: Optional[str]) -> Dict[str, Any]:
    severity = severity.lower()
    if severity not in ("critical", "high", "medium", "low"):
        return {"ok": False, "error": "severity must be critical|high|medium|low"}
    did = ctx.lc.add_defect(pid, title, severity, task_id=task_id, root_cause=details)
    return {"ok": True, "defect_id": did}


def defect_submit(ctx: Ctx, pid: str, defect_id: str) -> Dict[str, Any]:
    """Engineer claims a fix: the factory re-runs the relevant checks; resolved only if green."""
    st, lc = ctx.state, ctx.lc
    row = st.conn.execute("SELECT * FROM defects WHERE defect_id = ? AND project_id = ?",
                          (defect_id, pid)).fetchone()
    if not row:
        return {"ok": False, "error": f"unknown defect {defect_id}"}
    d = dict(row)
    if d["status"] != "open":
        return {"ok": True, "status": d["status"]}
    src = d.get("source") or ""
    results: Dict[str, Any] = {}
    unit = run_tests(ctx, pid, "unit")
    results["unit"] = unit["ok"]
    ok = unit["ok"]
    if lc.is_ui(pid) and (src.startswith("qa-") or "ui" in src or lc.phase_status(pid).get("qa") == "completed"
                          or lc.current_phase(pid) in ("qa", "security_performance", "validation")):
        if lc._qa_tests_exist(pid):
            e2e = run_tests(ctx, pid, "e2e")
            results["e2e"] = e2e["ok"]
            ok = ok and e2e["ok"]
        w = ui_check(ctx, pid)
        results["ui_wiring"] = w["ok"]
        ok = ok and w["ok"]
        if src == "qa-ui-crawl":
            c = ui_crawl(ctx, pid)
            results["ui_crawl"] = c["ok"]
            ok = ok and c["ok"]
    if src.startswith("security-scan"):
        scan = lc.run_security_scan(pid)
        still = st.conn.execute("SELECT status FROM defects WHERE defect_id=?", (defect_id,)).fetchone()
        results["security_scan"] = scan["summary"]
        # run_security_scan re-opens/updates the same-source defect if findings remain
        serious = scan["summary"]["critical"] + scan["summary"]["high"]
        if src == "security-scan" and serious:
            ok = False
        if src == "security-scan-localhost" and any("localhost" in f["rule"] for f in scan["findings"]):
            ok = False
        _ = still
    attempts = (d.get("fix_attempts") or 0) + 1
    st.conn.execute("UPDATE defects SET fix_attempts = ? WHERE defect_id = ?", (attempts, defect_id))
    st.conn.commit()
    if ok:
        st.resolve_defect(defect_id)
        st.record_event(pid, "defect_resolved", {"defect_id": defect_id, "checks": results})
        c = lc.commit(pid, f"fix({defect_id}): {d['title'][:60]}")
        lc.activity(pid, f"{defect_id} fixed and verified")
        return {"ok": True, "resolved": defect_id, "checks": results,
                "commit": {k: c.get(k) for k in ("committed", "sha", "pushed")}}
    return {"ok": False, "defect_id": defect_id, "checks": results, "fix_attempts": attempts,
            "test_output_tail": unit["tail"][-2500:] if not unit["ok"] else ""}


# ======================================================================= humans

def escalate(ctx: Ctx, pid: str, reason: str) -> Dict[str, Any]:
    iid = f"int-{uuid.uuid4().hex[:8]}"
    ctx.state.record_intervention(iid, pid, reason, question=reason)
    ctx.state.set_activity(pid, "Waiting on human: " + reason, "waiting_on_human")
    ctx.audit.log("cli", "escalate", pid, args={"reason": reason})
    res = ctx.reporter.intervention(pid, reason)
    return {"intervention_id": iid, "floor": res}


def respond(ctx: Ctx, pid: str, intervention_id: str, answer: str) -> Dict[str, Any]:
    ctx.state.conn.execute("UPDATE interventions SET response = ?, decision = ? WHERE intervention_id = ?",
                           (answer, answer, intervention_id))
    ctx.state.conn.commit()
    ctx.state.set_activity(pid, f"Human answered {intervention_id}; resuming", "working")
    ctx.audit.log("human", "respond", pid, args={"intervention": intervention_id, "answer": answer})
    ctx.reporter.status_event(pid)
    return {"ok": True}


# ======================================================================= change requests

def change_request(ctx: Ctx, pid: str, text: str, source: str = "human") -> Dict[str, Any]:
    st, lc = ctx.state, ctx.lc
    text = (text or "").strip()
    if len(text) < 5:
        return {"ok": False, "error": "change request is empty or too short"}
    for c in lc.open_changes(pid):  # same instruction twice -> one change
        if " ".join(c["description"].split()).lower() == " ".join(text.split()).lower():
            return {"ok": True, "change_id": c["change_id"], "duplicate": True}
    cid = f"CHG-{uuid.uuid4().hex[:6]}"
    st.create_change_request(pid, cid, text)
    st.record_event(pid, "change_request_received", {"change_id": cid, "request": text, "source": source})
    # Already answered (the instruction is the answer), so the run never waits on it
    st.record_intervention(f"INT-{cid}", pid, f"change request ({source})", question=text,
                           response=text, decision="worked into the run")
    lc.write_changes_md(pid)
    if lc.reporter and hasattr(lc.reporter, "intervention"):
        try:
            lc.reporter.intervention(pid, f"Change request {cid}: {text[:150]}")
        except Exception:  # reporting must never block the change
            pass
    was_delivered = lc.project(pid).get("status") == "delivered"
    if was_delivered:
        # A delivered project re-enters the pipeline for the change.
        st.conn.execute("UPDATE projects SET status='in_progress', floor_done_sent=0 WHERE project_id=?", (pid,))
        st.conn.commit()
    lc.reopen(pid, "analysis", f"change request {cid}")
    lc.activity(pid, f"Change request {cid} received - updating requirements", "working")
    ctx.audit.log("cli", "change.received", pid, args={"change_id": cid, "text": text})
    return {"ok": True, "change_id": cid, "reopened": "analysis", "was_delivered": was_delivered}


def changes_from_issues(ctx: Ctx, pid: str) -> List[Dict[str, Any]]:
    """Turn new GitHub issues (judges' new stories) into change requests."""
    from floor import config as fconf, issues as fissues
    out = []
    for issue in fissues.new_issues(fconf.load()):
        text = f"GitHub issue #{issue['number']}: {issue.get('title', '')}\n\n{issue.get('body') or ''}"
        res = change_request(ctx, pid, text, source=f"issue #{issue['number']}")
        if res.get("ok"):
            fissues.mark_handled(int(issue["number"]))
        out.append(res)
    return out
