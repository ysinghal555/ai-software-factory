"""AI Software Factory CLI - the deterministic control plane.

Every command is audit-logged (hash chain) and every engineering fact is
produced by the factory itself (tests, UI checks, reviews, commits, delivery).

Main entry points:
  python factory/core/cli.py init                          readiness checks (real)
  python factory/core/cli.py run "<problem>" [repo] [--model M]   fully autonomous run
  python factory/core/cli.py run --resume --project P      resume an interrupted run
  python factory/core/cli.py next --project P              the single next action
Run `python factory/core/cli.py -h` for every subcommand.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import config as fconfig  # noqa: E402
from core import commands as C  # noqa: E402
from core.lifecycle import PHASES  # noqa: E402
from core.state import FactoryState  # noqa: E402

EXIT_OK, EXIT_FAIL = 0, 1


def _out(obj: Any) -> None:
    print(json.dumps(obj, indent=2, default=str))


def _pid(args, state: FactoryState) -> str:
    pid = getattr(args, "project", None)
    if pid:
        if not state.get_project(pid):
            raise SystemExit(f"unknown project {pid}")
        return pid
    projects = state.list_projects()
    if not projects:
        raise SystemExit("no projects; run `build` or `run` first")
    return projects[0]["project_id"]


# ======================================================================= readiness

def _run(cmd: List[str], timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                          encoding="utf-8", errors="replace", cwd=fconfig.factory_root())


def cmd_init(args, ctx: C.Ctx) -> int:
    checks = []
    root = fconfig.factory_root()

    def add(name, ok, detail=""):
        checks.append((name, bool(ok), detail))

    oc = fconfig.opencode_bin()
    add("OpenCode CLI found", shutil.which(oc) or os.path.isfile(oc), oc)
    try:
        r = _run([oc, "debug", "agents"], 120)
        text = r.stdout
        try:
            agents = {a.get("name"): a for a in json.loads(text)} if text.strip().startswith("[") else {}
        except json.JSONDecodeError:
            agents = {}
        want_sub = ["business-analyst", "solution-architect", "backend-engineer", "frontend-engineer",
                    "code-reviewer", "qa-engineer", "independent-validator"]
        if agents:
            add("factory-orchestrator resolves as primary",
                agents.get("factory-orchestrator", {}).get("mode") == "primary")
            bad = [a for a in want_sub if agents.get(a, {}).get("mode") != "subagent"]
            add("specialists resolve as subagents", not bad, f"wrong: {bad}" if bad else "7/7")
        else:
            missing = [a for a in ["factory-orchestrator"] + want_sub if f'"{a}"' not in text and a not in text]
            add("all 8 agents resolve (opencode debug agents)", r.returncode == 0 and not missing,
                f"missing: {missing}" if missing else "8/8")
    except Exception as e:  # noqa: BLE001
        add("opencode debug agents", False, str(e)[:200])
    try:
        r = _run([oc, "debug", "config"], 120)
        add("opencode config valid", r.returncode == 0, (r.stderr or "")[-200:])
    except Exception as e:  # noqa: BLE001
        add("opencode config valid", False, str(e)[:200])
    model = fconfig.resolve_model(getattr(args, "model", None), ctx.cfg)
    try:
        r = _run([oc, "models"], 180)
        add(f"model registered: {model}", model in r.stdout, "" if model in r.stdout else "not in `opencode models`")
    except Exception as e:  # noqa: BLE001
        add(f"model registered: {model}", False, str(e)[:200])
    cmds = [f"factory-{c}.md" for c in ("init", "build", "status", "validate", "report", "resume",
                                         "change", "audit")]
    have = os.listdir(os.path.join(root, ".opencode", "commands"))
    add("8 slash commands present", all(c in have for c in cmds))
    for t in ("requirements.md", "scenarios.md", "architecture.md", "tasks.json", "factory.json",
              "SECURITY_REVIEW.md", "VALIDATION_REPORT.md", "e2e_conftest.py"):
        if not os.path.isfile(os.path.join(root, "templates", t)):
            add(f"template {t}", False, "missing")
    add("templates present", all(os.path.isfile(os.path.join(root, "templates", t))
                                 for t in ("requirements.md", "architecture.md", "tasks.json")))
    try:
        ctx.state.list_projects()
        add("state DB accessible", True, fconfig.db_path())
    except Exception as e:  # noqa: BLE001
        add("state DB accessible", False, str(e))
    add("NVIDIA_API_KEY set (needed for nvidia/* models)",
        bool(os.environ.get("NVIDIA_API_KEY")) or not model.startswith("nvidia/"),
        "set" if os.environ.get("NVIDIA_API_KEY") else "NOT SET")
    try:
        import playwright  # noqa: F401
        add("Python Playwright installed (browser e2e)", True)
    except ImportError:
        add("Python Playwright installed (browser e2e)", False, "pip install playwright && playwright install chromium")
    if (ctx.cfg.get("git") or {}).get("enabled"):
        gh = shutil.which("gh")
        ok = False
        if gh:
            r = subprocess.run([gh, "auth", "status"], capture_output=True, text=True)
            ok = r.returncode == 0
        add("GitHub CLI authenticated (private repo per project)", ok, "gh auth login" if not ok else "")
    rep = ctx.cfg["reporting"]
    floor = bool(os.environ.get(rep["url_env"]) and os.environ.get(rep["token_env"]))
    add(f"Factory Floor reporting configured ({rep['url_env']}/{rep['token_env']})", True,
        "configured" if floor else "not set - events are kept in the local outbox only")
    print("== Factory Init - Readiness ==")
    for name, ok, detail in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" - {detail}" if detail else ""))
    ready = all(ok for _, ok, _ in checks)
    print("RESULT: Factory is READY." if ready else "RESULT: Factory is NOT READY - fix FAIL items.")
    return EXIT_OK if ready else EXIT_FAIL


def cmd_models(args, ctx: C.Ctx) -> int:
    """Prove the model can drive the factory: registered + makes a real tool call."""
    from runner import supervisor
    model = fconfig.resolve_model(args.model, ctx.cfg)
    res = supervisor.model_check(model)
    _out(res)
    return EXIT_OK if res["ok"] else EXIT_FAIL


def cmd_ping(args, ctx: C.Ctx) -> int:
    marker = os.path.join(fconfig.state_dir(), "ping.json")
    with open(marker, "w", encoding="utf-8") as f:
        json.dump({"ts": time.time(), "token": args.token}, f)
    print(f"PONG {args.token}")
    return EXIT_OK


# ======================================================================= project lifecycle

def cmd_build(args, ctx: C.Ctx) -> int:
    res = C.build(ctx, args.problem, args.repo, heartbeat=not args.no_heartbeat, model=args.model)
    _out(res)
    print(f"PROJECT_ID={res['project_id']}")
    print(f"NEXT: python factory/core/cli.py next --project {res['project_id']}")
    return EXIT_OK


def cmd_run(args, ctx: C.Ctx) -> int:
    from runner import supervisor
    if args.resume:
        pid = _pid(args, ctx.state)
    else:
        if not args.problem:
            raise SystemExit("run needs a problem statement (or --resume --project P)")
        repo = args.in_place or args.repo
        pid = C.build(ctx, args.problem, repo, heartbeat=True, model=args.model,
                      in_place=bool(args.in_place))["project_id"]
        print(f"PROJECT_ID={pid}", flush=True)
    model = fconfig.resolve_model(args.model or (ctx.state.get_project(pid) or {}).get("model"), ctx.cfg)
    res = supervisor.Supervisor(ctx, pid, model, max_iterations=args.max_iterations).run()
    _out(res)
    return EXIT_OK if res.get("status") == "DONE" else EXIT_FAIL


def cmd_next(args, ctx: C.Ctx) -> int:
    pid = _pid(args, ctx.state)
    res = ctx.lc.next(pid)
    if args.json:
        _out(res)
    else:
        a = res["action"]
        print(f"STATUS: {res['status']}  PHASE: {res['phase']} ({res['phase_index']}/{res['phases_total']})")
        print(f"ACTION: {a.get('type')} - {a.get('summary')}")
        if a.get("agent"):
            print(f"DELEGATE TO: {a['agent']}")
        if a.get("instruction"):
            print("INSTRUCTION:\n" + a["instruction"])
        for c in a.get("commands") or []:
            print(f"RUN: {c}")
        for c in a.get("then") or []:
            print(f"THEN RUN: {c}")
        if res["gate_problems"]:
            print("GATE PROBLEMS:\n- " + "\n- ".join(res["gate_problems"]))
    return EXIT_OK


def cmd_project(args, ctx: C.Ctx) -> int:
    pid = _pid(args, ctx.state)
    res = C.name_project(ctx, pid, args.name, args.description)
    _out(res)
    return EXIT_OK if res.get("ok") else EXIT_FAIL


def cmd_check(args, ctx: C.Ctx) -> int:
    pid = _pid(args, ctx.state)
    phase = args.phase or ctx.lc.current_phase(pid)
    ok, errs = ctx.lc.evaluate(pid, phase)
    _out({"phase": phase, "passed": ok, "problems": errs})
    if ok:
        ctx.lc.next(pid, auto_run=True)  # advance immediately
    return EXIT_OK if ok else EXIT_FAIL


def cmd_task(args, ctx: C.Ctx) -> int:
    pid = _pid(args, ctx.state)
    if args.action == "import":
        ok, errs = ctx.lc.import_tasks(pid)
        _out({"ok": ok, "errors": errs, "tasks": len(ctx.state.list_tasks(pid))})
        if ok:
            ctx.lc.next(pid)
        return EXIT_OK if ok else EXIT_FAIL
    if args.action == "submit":
        if not args.task:
            raise SystemExit("--task required")
        res = C.task_submit(ctx, pid, args.task)
        _out(res)
        return EXIT_OK if res.get("ok") else EXIT_FAIL
    _out([{k: t[k] for k in ("task_id", "status", "agent", "requirement_id", "attempts", "review_cycles",
                             "commit_sha", "description")} for t in ctx.state.list_tasks(pid)])
    return EXIT_OK


def cmd_test(args, ctx: C.Ctx) -> int:
    pid = _pid(args, ctx.state)
    res = C.run_tests(ctx, pid, args.suite, args.task)
    _out({k: v for k, v in res.items() if k != "tail"})
    if not res["ok"]:
        print(res["tail"][-3000:])
    return EXIT_OK if res["ok"] else EXIT_FAIL


def cmd_qa(args, ctx: C.Ctx) -> int:
    pid = _pid(args, ctx.state)
    res = C.qa_run(ctx, pid)
    _out(res)
    ctx.lc.next(pid)
    return EXIT_OK if res["ok"] else EXIT_FAIL


def cmd_ui_check(args, ctx: C.Ctx) -> int:
    res = C.ui_check(ctx, _pid(args, ctx.state))
    _out(res)
    return EXIT_OK if res["ok"] else EXIT_FAIL


def cmd_crawl(args, ctx: C.Ctx) -> int:
    res = C.ui_crawl(ctx, _pid(args, ctx.state))
    _out(res)
    return EXIT_OK if res["ok"] else EXIT_FAIL


def cmd_review(args, ctx: C.Ctx) -> int:
    pid = _pid(args, ctx.state)
    res = C.review_record(ctx, pid, args.task, args.decision, args.notes or "", args.reviewer)
    _out(res)
    if res.get("ok"):
        ctx.lc.next(pid)
    return EXIT_OK if res.get("ok") else EXIT_FAIL


def cmd_defect(args, ctx: C.Ctx) -> int:
    pid = _pid(args, ctx.state)
    if args.action == "add":
        if not args.title:
            raise SystemExit("--title required")
        res = C.defect_add(ctx, pid, args.title, args.severity, args.task, args.details)
    elif args.action == "submit":
        if not args.defect:
            raise SystemExit("--defect required")
        res = C.defect_submit(ctx, pid, args.defect)
        if res.get("ok"):
            ctx.lc.next(pid)
    else:
        rows = ctx.state.conn.execute(
            "SELECT defect_id, severity, status, fix_attempts, source, title FROM defects WHERE project_id = ?"
            " ORDER BY created_at", (pid,)).fetchall()
        res = [dict(r) for r in rows]
        _out(res)
        return EXIT_OK
    _out(res)
    return EXIT_OK if res.get("ok") else EXIT_FAIL


def cmd_security(args, ctx: C.Ctx) -> int:
    res = ctx.lc.run_security_scan(_pid(args, ctx.state))
    _out(res["summary"])
    return EXIT_OK


def cmd_activity(args, ctx: C.Ctx) -> int:
    ctx.state.set_activity(_pid(args, ctx.state), args.text)
    return EXIT_OK


def cmd_escalate(args, ctx: C.Ctx) -> int:
    _out(C.escalate(ctx, _pid(args, ctx.state), args.reason))
    return EXIT_OK


def cmd_respond(args, ctx: C.Ctx) -> int:
    _out(C.respond(ctx, _pid(args, ctx.state), args.intervention, args.answer))
    return EXIT_OK


def cmd_change(args, ctx: C.Ctx) -> int:
    pid = _pid(args, ctx.state)
    if args.from_issues:
        res = C.changes_from_issues(ctx, pid)
        _out({"project_id": pid, "changes": res})
        return EXIT_OK
    if not args.request:
        print("give the change text, or --from-issues")
        return EXIT_FAIL
    res = C.change_request(ctx, pid, args.request)
    _out(res)
    return EXIT_OK if res.get("ok") else EXIT_FAIL


def cmd_readiness(args, ctx: C.Ctx) -> int:
    pid = _pid(args, ctx.state)
    b = ctx.lc.delivery_blockers(pid)
    _out({"project_id": pid, "ready": not b, "blockers": b})
    return EXIT_OK if not b else EXIT_FAIL


def cmd_deliver(args, ctx: C.Ctx) -> int:
    pid = _pid(args, ctx.state)
    if (ctx.state.get_project(pid) or {}).get("status") == "delivered":
        print("RESULT: ALREADY DELIVERED")
        return EXIT_OK
    ok, blockers = ctx.lc.deliver(pid)
    _out({"project_id": pid, "delivered": ok, "blockers": blockers})
    print("RESULT: DELIVERED" if ok else "RESULT: DELIVERY REFUSED")
    return EXIT_OK if ok else EXIT_FAIL


def _status_obj(ctx: C.Ctx, pid: str) -> Dict[str, Any]:
    st = ctx.state
    p = st.get_project(pid)
    tasks = st.list_tasks(pid)
    tests = {k: st.latest_test_result(pid, k) for k in ("unit", "e2e", "ui_wiring", "ui_crawl")}
    defects = [dict(r) for r in st.conn.execute(
        "SELECT defect_id, severity, status, title FROM defects WHERE project_id=?", (pid,))]
    commits = st.list_commits(pid)
    return {
        "project_id": pid, "name": p.get("slug") or p["name"], "status": p["status"],
        "run_status": p.get("run_status"), "phase": ctx.lc.current_phase(pid),
        "phases": ctx.lc.phase_status(pid), "now": p.get("current_activity"),
        "repo": p.get("repo_url"), "model": p.get("model"),
        "tasks": {s: sum(1 for t in tasks if t["status"] == s)
                  for s in ("pending", "in_progress", "implemented", "complete", "failed")},
        "tests": {k: ({"passed": v["passed"], "failed": v["failed"], "ran_at": v["ran_at"]} if v else None)
                  for k, v in tests.items()},
        "defects_open": [d for d in defects if d["status"] == "open"],
        "defects_total": len(defects),
        "commits": {"total": len(commits), "pushed": sum(1 for c in commits if c["pushed"])},
        "human_interventions": st.count_interventions(pid),
        "changes": ctx.lc.changes(pid),
        "created_at": p["created_at"], "updated_at": p["updated_at"],
    }


def cmd_status(args, ctx: C.Ctx) -> int:
    if getattr(args, "project", None):
        _out(_status_obj(ctx, args.project))
        return EXIT_OK
    rows = ctx.state.list_projects()
    if not rows:
        print("No projects tracked.")
    for p in rows[: args.limit]:
        print(f"{p['project_id']}  {p['status']:<12} {p['current_phase']:<22} "
              f"{(p.get('slug') or p['name'])[:40]:<40} {p.get('current_activity') or ''}"[:200])
    return EXIT_OK


def cmd_report(args, ctx: C.Ctx) -> int:
    pid = _pid(args, ctx.state)
    s = _status_obj(ctx, pid)
    s["delivery_blockers"] = ctx.lc.delivery_blockers(pid)
    s["heartbeat_preview"] = __import__("observability.floor_reporter", fromlist=["x"]).build_heartbeat(
        ctx.state, pid, ctx.cfg, state_dir=fconfig.state_dir(), factory_root=fconfig.factory_root(),
        include_usage=False)
    ws = ctx.state.get_project(pid)["workspace_path"]
    path = os.path.join(ws, "PROGRESS_REPORT.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=2, default=str)
    _out(s)
    print(f"written: {path}")
    return EXIT_OK


def cmd_validate(args, ctx: C.Ctx) -> int:
    pid = _pid(args, ctx.state)
    ok, errs = ctx.lc.evaluate(pid, "validation")
    _out({"validation_gate_passed": ok, "problems": errs,
          "delivery_blockers": ctx.lc.delivery_blockers(pid)})
    return EXIT_OK if ok else EXIT_FAIL


def cmd_audit(args, ctx: C.Ctx) -> int:
    """Independent audit: audit-chain integrity + lifecycle invariants + delivery claims."""
    from observability import audit
    pid = _pid(args, ctx.state)
    p = ctx.state.get_project(pid)
    findings = []
    path = os.path.join(p["workspace_path"], ".factory", "logs", "audit.jsonl")
    ok, n, problem = audit.verify(path) if os.path.isfile(path) else (False, 0, "no project audit log")
    if not ok:
        findings.append(f"audit chain: {problem}")
    gok, gn, gproblem = audit.verify(os.path.join(fconfig.state_dir(), "audit.jsonl"))
    if not gok:
        findings.append(f"global audit chain: {gproblem}")
    blockers = ctx.lc.delivery_blockers(pid)
    if p["status"] == "delivered" and blockers:
        findings.append("project is marked delivered but delivery gates fail: " + "; ".join(blockers[:8]))
    for v in ctx.state.validate_lifecycle_invariants(pid):
        findings.append(f"invariant: {v}")
    secret_hits = []
    from observability.audit import contains_secret
    from quality_gates.artifacts import source_files
    for rel in source_files(p["workspace_path"], include_tests=True):
        try:
            if contains_secret(open(os.path.join(p["workspace_path"], rel), encoding="utf-8",
                                    errors="replace").read()):
                secret_hits.append(rel)
        except OSError:
            pass
    if secret_hits:
        findings.append(f"secrets in source: {secret_hits}")
    _out({"project_id": pid, "status": p["status"], "audit_entries": n, "audit_chain_ok": ok,
          "global_entries": gn, "global_chain_ok": gok, "delivery_blockers": blockers,
          "findings": findings})
    print("RESULT: AUDIT PASSED" if not findings else "RESULT: AUDIT FINDINGS")
    return EXIT_OK if not findings else EXIT_FAIL


def cmd_audit_log(args, ctx: C.Ctx) -> int:
    from observability import audit
    if args.project or (args.verify and ctx.state.list_projects() and not args.global_log):
        pid = _pid(args, ctx.state)
        path = os.path.join(ctx.state.get_project(pid)["workspace_path"], ".factory", "logs", "audit.jsonl")
    else:
        path = os.path.join(fconfig.state_dir(), "audit.jsonl")
    ok, n, problem = audit.verify(path)
    if not args.verify:
        for e in audit.read(path)[-args.tail:]:
            print(json.dumps({k: e.get(k) for k in ("ts", "actor", "action", "project_id", "result")},
                             default=str)[:400])
    _out({"path": path, "entries": n, "chain_ok": ok, "problem": problem})
    return EXIT_OK if ok else EXIT_FAIL


def cmd_heartbeat(args, ctx: C.Ctx) -> int:
    from observability import heartbeat as hb
    from observability.floor_reporter import build_heartbeat
    pid = _pid(args, ctx.state)
    if args.action == "start":
        _out({"started": hb.ensure_running(pid)})
    elif args.action == "stop":
        hb.stop(pid)
        _out({"stopped": True})
    elif args.action == "once":
        _out(hb.tick(ctx.state, ctx.reporter, pid))
    else:
        _out(build_heartbeat(ctx.state, pid, ctx.cfg, state_dir=fconfig.state_dir(),
                             factory_root=fconfig.factory_root(), include_usage=not args.no_usage))
    return EXIT_OK


# ======================================================================= parser

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="factory", description="AI Software Factory control plane")
    sub = ap.add_subparsers(dest="command", required=True)

    def P(name, fn, help_):
        p = sub.add_parser(name, help=help_)
        p.set_defaults(fn=fn)
        return p

    def proj(p):
        p.add_argument("--project", help="project id (default: most recent)")
        return p

    p = P("init", cmd_init, "readiness checks (real: agents, config, model, tools)")
    p.add_argument("--model")
    p = P("models", cmd_models, "models check: prove a model can drive the factory (tool call)")
    p.add_argument("action", choices=["check"])
    p.add_argument("--model")
    p = P("ping", cmd_ping, "used by `models check` to prove tool calling")
    p.add_argument("token")
    p = P("build", cmd_build, "create a project (no autonomous run)")
    p.add_argument("problem")
    p.add_argument("repo", nargs="?")
    p.add_argument("--no-heartbeat", action="store_true")
    p.add_argument("--model")
    p = P("run", cmd_run, "fully autonomous run (supervisor) until DONE/BLOCKED/WAITING_HUMAN")
    p.add_argument("problem", nargs="?")
    p.add_argument("repo", nargs="?")
    p.add_argument("--model")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--in-place", metavar="REPO",
                   help="build the feature inside this existing git repo and push to its origin")
    p.add_argument("--max-iterations", type=int)
    proj(p)
    p = proj(P("next", cmd_next, "advance gates and print the single next action"))
    p.add_argument("--json", action="store_true")
    p = proj(P("project", cmd_project, "project name: validate name, create private repo, first commit"))
    p.add_argument("action", choices=["name"])
    p.add_argument("--name", required=True)
    p.add_argument("--description", required=True)
    p = proj(P("check", cmd_check, "evaluate a phase gate now"))
    p.add_argument("--phase", choices=PHASES)
    p = proj(P("task", cmd_task, "task import|submit|list"))
    p.add_argument("action", choices=["import", "submit", "list"])
    p.add_argument("--task")
    p = proj(P("test", cmd_test, "test run: the factory runs a suite and records real counts"))
    p.add_argument("action", choices=["run"])
    p.add_argument("--suite", choices=["unit", "e2e"], default="unit")
    p.add_argument("--task")
    p = proj(P("qa", cmd_qa, "qa run: unit + e2e + UI wiring + browser crawl; failures become defects"))
    p.add_argument("action", choices=["run"])
    proj(P("ui-check", cmd_ui_check, "static UI wiring check (dead buttons, missing ids)"))
    proj(P("crawl", cmd_crawl, "browser crawl: click every visible control"))
    p = proj(P("review", cmd_review, "review record: record a code review decision"))
    p.add_argument("action", choices=["record"])
    p.add_argument("--task")
    p.add_argument("--decision", required=True)
    p.add_argument("--notes", default="")
    p.add_argument("--reviewer", default="code-reviewer")
    p = proj(P("defect", cmd_defect, "defect add|submit|list"))
    p.add_argument("action", choices=["add", "submit", "list"])
    p.add_argument("--title")
    p.add_argument("--severity", default="high")
    p.add_argument("--task")
    p.add_argument("--details")
    p.add_argument("--defect")
    p = proj(P("security", cmd_security, "security scan (deterministic)"))
    p.add_argument("action", choices=["scan"])
    p = proj(P("activity", cmd_activity, "set the live 'now' line"))
    p.add_argument("--text", required=True)
    p = proj(P("escalate", cmd_escalate, "ask a human (only when truly necessary)"))
    p.add_argument("--reason", required=True)
    p = proj(P("respond", cmd_respond, "record a human answer to an escalation"))
    p.add_argument("--intervention", required=True)
    p.add_argument("--answer", required=True)
    p = proj(P("change", cmd_change, "introduce a change request"))
    p.add_argument("request", nargs="?", default="")
    p.add_argument("--from-issues", action="store_true",
                   help="turn new GitHub issues into change requests")
    proj(P("readiness", cmd_readiness, "list delivery blockers"))
    proj(P("deliver", cmd_deliver, "hard delivery gate: the only path to delivered"))
    p = P("status", cmd_status, "project status")
    proj(p)
    p.add_argument("--limit", type=int, default=20)
    proj(P("report", cmd_report, "structured progress report"))
    proj(P("validate", cmd_validate, "evaluate the validation gate"))
    proj(P("audit", cmd_audit, "independent audit (chain, invariants, delivery claims, secrets)"))
    p = proj(P("audit-log", cmd_audit_log, "show / verify the tamper-evident audit log"))
    p.add_argument("--verify", action="store_true")
    p.add_argument("--global-log", action="store_true")
    p.add_argument("--tail", type=int, default=30)
    p = proj(P("heartbeat", cmd_heartbeat, "heartbeat show|once|start|stop"))
    p.add_argument("action", choices=["show", "once", "start", "stop"], nargs="?", default="show")
    p.add_argument("--no-usage", action="store_true")
    # Event-day commands: board reporting, git, checks, issues, UI kit, trail
    from floor import commands as floor_commands
    floor_commands.register(sub)
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    from floor import commands as floor_commands
    if args.command in floor_commands.COMMANDS:
        return floor_commands.dispatch(args)
    state = FactoryState(fconfig.db_path())
    ctx = C.Ctx(state)
    t0 = time.time()
    rc = EXIT_FAIL
    err = None
    try:
        rc = args.fn(args, ctx)
        return rc
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else EXIT_FAIL
        if not isinstance(e.code, int) and e.code:
            print(f"ERROR: {e.code}", file=sys.stderr)
        return rc
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {e}"
        print(f"ERROR: {err}", file=sys.stderr)
        return EXIT_FAIL
    finally:
        try:
            if args.command not in ("ping",):
                ctx.audit.log("cli", args.command, getattr(args, "project", None),
                              args={k: v for k, v in vars(args).items() if k not in ("command", "fn")},
                              result={"exit_code": rc, "error": err},
                              duration_ms=int((time.time() - t0) * 1000))
        finally:
            state.close()


if __name__ == "__main__":
    raise SystemExit(main())
