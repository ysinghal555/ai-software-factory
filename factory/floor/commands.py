"""Event-day CLI commands (plugged into factory/core/cli.py). The orchestrator agent calls these.

  board pipeline|heartbeat|ping|reset|start|stop
  board stage <stage> [--now TEXT]       board status <working|blocked|waiting_on_human> [--now]
  board human <msg>   board artifact <msg>   board done <msg>
  board progress 3/7   board agents 2
  setup                     clone, identity, install, DB reset, baseline checks, UI kit rules
  checks [--task ID]        type check + tests + build vs baseline (exit 1 on new failures)
  ui-rules                  print UI kit rule files to read before any screen
  ui-guard                  check the uncommitted diff for UI kit restyling (exit 1 on problems)
  browser [--paths /,/x]    screenshot pages with Playwright into the trail
  ask <q> --default D --why W      answer <id> <text>      questions
  decide <topic> <decision> --why W        stuck <note>
  commit <message>          commit with the factory identity (after review ACCEPT)
  revert                    drop uncommitted edits of a failed task
  issues [--mark N]         list new GitHub issues / mark one handled
  ship <message>            final checks, fresh clone, FACTORY.md, factory-logs, commit, push
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import datetime

from floor import board, checks, config, gitops, issues, monitor, sunset, trail

COMMANDS = ("board", "setup", "checks", "ui-rules", "ui-guard", "browser", "ask", "answer",
            "questions", "decide", "stuck", "commit", "revert", "issues", "ship")


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    p = sub.add_parser("board", help="Progress board: pipeline/heartbeat/stage/status/done ...")
    p.add_argument("action", choices=["pipeline", "heartbeat", "stage", "status", "human",
                                      "artifact", "done", "ping", "reset", "start", "stop",
                                      "progress", "agents"])
    p.add_argument("value", nargs="?", default="")
    p.add_argument("--now", default=None)
    sub.add_parser("setup", help="Clone/identity/install/DB reset/baseline")
    p = sub.add_parser("checks", help="Type check, tests, build vs baseline")
    p.add_argument("--task", default=None)
    sub.add_parser("ui-rules", help="UI kit rule files")
    sub.add_parser("ui-guard", help="UI kit restyle guard on uncommitted diff")
    p = sub.add_parser("browser", help="Playwright screenshots of the app")
    p.add_argument("--paths", default=None)
    p = sub.add_parser("ask", help="Ask the human (waits FACTORY_HUMAN_TIMEOUT_S)")
    p.add_argument("question")
    p.add_argument("--default", required=True)
    p.add_argument("--why", default="")
    p = sub.add_parser("answer", help="Answer a factory question")
    p.add_argument("qid")
    p.add_argument("text")
    sub.add_parser("questions", help="List unanswered questions")
    p = sub.add_parser("decide", help="Record a decision made on purpose")
    p.add_argument("topic")
    p.add_argument("decision")
    p.add_argument("--why", required=True)
    p = sub.add_parser("stuck", help="Record where the factory got stuck")
    p.add_argument("note")
    p = sub.add_parser("commit", help="Commit with the factory identity")
    p.add_argument("message")
    sub.add_parser("revert", help="Drop uncommitted edits")
    p = sub.add_parser("issues", help="New GitHub issues")
    p.add_argument("--mark", type=int, default=None)
    p = sub.add_parser("ship", help="Final checks, FACTORY.md, trail, commit, push")
    p.add_argument("message")


def _print(ok: bool, text: str) -> int:
    print(("OK " if ok else "FAIL ") + text)
    return 0 if ok else 1


def _board(args: argparse.Namespace, cfg: config.Config) -> int:
    a = args.action
    if a == "start":
        if monitor.is_running():
            return _print(True, "heartbeat already running")
        log = os.path.join(config.STATE_DIR, "logs")
        os.makedirs(log, exist_ok=True)
        out = open(os.path.join(log, "heartbeat.log"), "a", encoding="utf-8")  # noqa: SIM115
        flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0  # detached, new group
        subprocess.Popen([sys.executable, os.path.abspath(monitor.__file__)], stdout=out,
                         stderr=out, cwd=config.FACTORY_ROOT, creationflags=flags,
                         start_new_session=os.name != "nt")
        return _print(True, "heartbeat started")
    if a == "stop":
        with open(monitor.stop_path(), "w", encoding="utf-8") as fh:
            fh.write("stop")
        return _print(True, "heartbeat stopping")
    if a == "reset":
        board.reset()
        return _print(True, "board status and running totals cleared")
    if a == "ping":
        ok1, ans1 = board.post(cfg, {"type": "pipeline", "stages": config.STAGES,
                                     "stage": config.STAGES[0]})
        ok2, ans2 = board.post(cfg, {"type": "heartbeat", "stage": config.STAGES[0],
                                     "status": "working", "now": "Factory connectivity check"})
        print(f"pipeline: {ans1}\nheartbeat: {ans2}")
        return 0 if ok1 and ok2 else 1
    if a == "progress":  # value "3/7"
        done_s, _, total_s = args.value.partition("/")
        board.update(progress={"done": int(done_s or 0), "total": int(total_s or 0)})
        return _print(True, f"progress {args.value}")
    if a == "agents":
        board.update(agents_active=int(args.value or 0))
        return _print(True, f"agents_active {args.value}")
    actions = {
        "pipeline": lambda: board.pipeline(cfg),
        "heartbeat": lambda: board.heartbeat(cfg),
        "stage": lambda: board.stage(cfg, args.value, args.now),
        "status": lambda: board.set_status(cfg, args.value, args.now),
        "human": lambda: board.human(cfg, args.value),
        "artifact": lambda: board.artifact(cfg, args.value),
        "done": lambda: board.done(cfg, args.value or "Finished"),
    }
    ok, answer = actions[a]()
    return _print(ok, answer)


def _setup(cfg: config.Config) -> int:
    board.stage(cfg, "setup", "Cloning the repo and installing")
    ok, out = gitops.clone(cfg)
    print(out[-800:])
    if not ok:
        board.set_status(cfg, "blocked", "Clone failed: check FACTORY_REPO_URL / token")
        return 1
    gitops.set_identity(cfg)
    _registry_check(cfg)
    for note in checks.prepare_env(cfg.repo, cfg):
        print(f"prepare: {note}")
    cmds = checks.commands(cfg.repo, cfg)
    print(f"Commands: {cmds}")
    for name in ("install", "db_reset"):
        if cmds[name]:
            board.update(now=f"Running {name}: {cmds[name]}")
            r = checks.run(cmds[name], cfg.repo, cfg.int("FACTORY_CHECK_TIMEOUT_S"))
            print(f"{name}: {'PASS' if r.ok else 'FAIL'}\n{r.output[-1500:]}")
            if name == "install" and not r.ok:
                board.set_status(cfg, "blocked", "Install failed (private registry token in ~/.npmrc?)")
    board.update(now="Baseline: type check, tests, build before any change")
    rep = checks.run_gates(cfg.repo, cfg)
    checks.save_baseline(rep.failed())
    if "test" in rep.results:
        p, f = checks.count_tests(rep.results["test"].output)
        board.update(tests={"passed": p, "failed": f})
    if rep.failed():
        trail.decide("Baseline checks already failing", f"Treat {rep.failed()} as pre-existing",
                     "They failed before the factory changed anything")
    rules = sunset.find_rules(cfg.repo)
    if sunset.used_in_repo(cfg.repo) and not rules.found:
        trail.decide("UI kit rules not found", "Continue; restyle guard stays on",
                     "App depends on sunset-ui but agents/llms.txt was not found after install")
    print(f"Baseline failing: {rep.failed() or 'none'}")
    print("UI kit rules: " + (", ".join(rules.files) or "not found"))
    board.set_status(cfg, "working", "Setup done")
    return 0


def _checks(args: argparse.Namespace, cfg: config.Config) -> int:
    board.update(now=f"Running type check, tests, build{' for ' + args.task if args.task else ''}")
    rep = checks.run_gates(cfg.repo, cfg)
    bad = checks.new_failures(rep)
    if "test" in rep.results:
        p, f = checks.count_tests(rep.results["test"].output)
        board.update(tests={"passed": p, "failed": f})
    print(rep.markdown())
    name = f"checks_{args.task}" if args.task else f"checks_{datetime.now():%H%M%S}"
    with open(os.path.join(trail.trail_dir(), f"{name}.md"), "w", encoding="utf-8") as fh:
        fh.write(rep.markdown())
    print(f"\nNEW FAILURES: {bad or 'none'}")
    return 1 if bad else 0


def _ui_lint_cmd(cfg: config.Config) -> str:
    """FACTORY_CMD_UI_LINT, else eslint when the repo's config uses the kit's lint rules."""
    if cfg.get("FACTORY_CMD_UI_LINT"):
        return cfg.get("FACTORY_CMD_UI_LINT")
    for root, dirs, files in os.walk(cfg.repo):
        dirs[:] = [d for d in dirs if d not in ("node_modules", ".git", "dist", "build")]
        for f in files:
            if f.startswith("eslint.config."):
                try:
                    with open(os.path.join(root, f), encoding="utf-8") as fh:
                        if "sunset-ui/eslint" in fh.read():
                            return "pnpm exec eslint"
                except OSError:
                    continue
    return ""


def _ui_guard(cfg: config.Config) -> int:
    """Kit styling policy on the uncommitted diff + the kit's own ESLint rules if set up."""
    problems = sunset.guard_diff(gitops.diff(cfg), sunset.find_rules(cfg.repo))
    lint = _ui_lint_cmd(cfg)
    changed = [ln[3:].strip() for ln in gitops.git(cfg, ["status", "--porcelain"], cfg.repo)[1]
               .splitlines() if ln[3:].strip().endswith((".tsx", ".jsx"))]
    if lint and changed:
        r = checks.run(f"{lint} " + " ".join(f'"{f}"' for f in changed), cfg.repo, 600)
        if not r.ok:
            problems.append("Kit lint rules failed:\n" + r.output[-3000:])
    print("\n".join(problems) or "UI kit guard: clean")
    return 1 if problems else 0


def _registry_check(cfg: config.Config) -> None:
    """Kit comes from a private registry: scope line in the repo, token in ~/.npmrc."""
    scope, registry = cfg.get("FACTORY_NPM_SCOPE"), cfg.get("FACTORY_NPM_REGISTRY")
    if not scope or not registry:
        return
    host = registry.split("://", 1)[-1].rstrip("/")
    user_npmrc = os.path.join(os.path.expanduser("~"), ".npmrc")
    try:
        with open(user_npmrc, encoding="utf-8") as fh:
            has_token = f"//{host}/:_authToken=" in fh.read()
    except OSError:
        has_token = False
    if not has_token:
        print(f"WARNING: no token for {host} in ~/.npmrc; installing {scope} packages will fail")
        board.set_status(cfg, "blocked", "UI kit registry token missing in ~/.npmrc")
    repo_npmrc = os.path.join(cfg.repo, ".npmrc")
    line = f"{scope}:registry={registry}"
    current = ""
    if os.path.exists(repo_npmrc):
        with open(repo_npmrc, encoding="utf-8") as fh:
            current = fh.read()
    if f"{scope}:registry=" not in current:
        with open(repo_npmrc, "a", encoding="utf-8") as fh:
            fh.write(("" if not current or current.endswith("\n") else "\n") + line + "\n")
        trail.decide("Registry for the UI kit", f"Added '{line}' to the repo .npmrc",
                     "Kit packages install only from the private registry (token stays in ~/.npmrc)")


def _browser(args: argparse.Namespace, cfg: config.Config) -> int:
    url = cfg.get("FACTORY_APP_URL")
    if not url:
        return _print(False, "FACTORY_APP_URL is empty")
    out_dir = os.path.join(trail.trail_dir(), "screenshots")
    os.makedirs(out_dir, exist_ok=True)
    paths = [p.strip() for p in (args.paths or cfg.get("FACTORY_BROWSER_PATHS")).split(",")
             if p.strip()]
    failed = []
    for i, path in enumerate(paths):
        target = url.rstrip("/") + "/" + path.lstrip("/")
        shot = os.path.join(out_dir, f"{datetime.now():%H%M%S}_{i:02d}.png")
        r = checks.run(f'npx -y playwright screenshot --full-page "{target}" "{shot}"',
                       cfg.repo, 180)
        print(f"{target}: {'OK' if r.ok else 'FAIL'} -> {shot if r.ok else r.output[-300:]}")
        if not r.ok:
            failed.append(target)
    return 1 if failed else 0


def _ship(args: argparse.Namespace, cfg: config.Config) -> int:
    board.stage(cfg, "ship", "Final checks before push")
    rep = checks.run_gates(cfg.repo, cfg)
    bad = checks.new_failures(rep)
    if bad:
        trail.decide("Final checks failing", "Ship with failures noted",
                     f"{bad} still fail after all tasks")
        board.set_status(cfg, "blocked", f"Final checks failing: {bad}")
    fresh = "skipped"
    if cfg.bool("FACTORY_FRESH_CLONE_CHECK"):
        board.update(now="Fresh clone check: install, DB reset, test, build")
        fresh = checks.fresh_clone(cfg)
        if fresh != "pass":
            trail.decide("Fresh clone check", "Push anyway; noted", fresh)
    req = ""
    try:
        with open(os.path.join(trail.trail_dir(), "problem.md"), encoding="utf-8") as fh:
            req = fh.read()
    except OSError:
        pass
    trail.factory_doc(cfg, req, rep.markdown(), fresh)
    trail.sync(cfg)
    ok, out = gitops.commit_all(cfg, args.message)
    print(out[-500:])
    if cfg.bool("FACTORY_PUSH"):
        board.update(now=f"Pushing to {cfg.get('FACTORY_GIT_BRANCH')}")
        ok, out = gitops.push(cfg)
        print(out[-800:])
        if not ok:
            board.set_status(cfg, "blocked", "Push failed; see output")
            return 1
    board.set_status(cfg, "working", "Shipped")
    print(f"New failures: {bad or 'none'} | fresh clone: {fresh}")
    return 0


def dispatch(args: argparse.Namespace) -> int:
    cfg = config.load()
    c = args.command
    if c == "board":
        return _board(args, cfg)
    if c == "setup":
        return _setup(cfg)
    if c == "checks":
        return _checks(args, cfg)
    if c == "ui-rules":
        r = sunset.find_rules(cfg.repo)
        print(sunset.prompt_block(r))
        if r.components:
            print(f"\nKit components ({len(r.components)}): " + ", ".join(r.components))
        return 0 if r.found else 1
    if c == "ui-guard":
        return _ui_guard(cfg)
    if c == "browser":
        return _browser(args, cfg)
    if c == "ask":
        ans, _ = trail.ask(cfg, args.question, args.default, args.why)
        print(f"ANSWER: {ans}")
        return 0
    if c == "answer":
        return _print(trail.answer(args.qid, args.text), f"answer saved for {args.qid}")
    if c == "questions":
        print("\n".join(trail.pending_questions()) or "No open questions")
        return 0
    if c == "decide":
        trail.decide(args.topic, args.decision, args.why)
        return _print(True, "decision recorded")
    if c == "stuck":
        trail.stuck(args.note)
        return _print(True, "recorded")
    if c == "commit":
        return _print(*gitops.commit_all(cfg, args.message))
    if c == "revert":
        gitops.revert_uncommitted(cfg)
        return _print(True, "uncommitted edits dropped")
    if c == "issues":
        if args.mark is not None:
            issues.mark_handled(args.mark)
            return _print(True, f"issue #{args.mark} marked handled")
        new = issues.new_issues(cfg)
        for i in new:
            print(f"#{i['number']}: {i['title']}\n{i['body']}\n---")
        print(f"{len(new)} new issue(s)")
        return 0
    if c == "ship":
        return _ship(args, cfg)
    return 1
