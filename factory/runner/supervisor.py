"""Autonomous supervisor: drives a project to DONE / BLOCKED / WAITING_HUMAN with no human.

Loop:
    action = Lifecycle.next(project)            # deterministic: gates, auto-steps, next action
    run    -> the supervisor executes the factory command itself
    delegate -> `opencode run --agent <specialist> --model M` with an exact, self-contained
                instruction (child sessions share no memory), then the factory's own
                verification commands (`then`)
    self   -> `opencode run --agent factory-orchestrator` for orchestrator-level decisions
until DONE, BLOCKED, WAITING_HUMAN, the iteration / wall-clock budget, or a stall.

Replaces the human typing "continue": open models often stop mid-task; the
supervisor simply asks the state machine again. Provider errors are retried with
backoff, then the next fallback model is used. Usage tokens from the stream are
accumulated for Factory Floor. A lease file tells the heartbeat the run is alive.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from core import config as fconfig
from core.state import FactoryState
from observability import usage as usage_mod
from observability.floor_reporter import clear_lease, write_lease

# The provider rejected the credentials: retrying cannot help (found live: a revoked NVIDIA key
# gave 8 sessions of "403 Authorization failed", reported as "no progress at analysis").
AUTH_ERROR_HINTS = ("provider.auth", "authorization failed", "unauthorized", "invalid api key",
                    "incorrect api key", "invalid_api_key", "authentication failed", "forbidden")

# Out of credit / quota: waiting does not help either; move to the fallback model at once.
QUOTA_ERROR_HINTS = ("provider.quota", "requires more credits", "available credits", "insufficient credits",
                     "insufficient_quota", "payment required", "exceeded your current quota")

PROVIDER_ERROR_HINTS = ("429", "rate limit", "ratelimit", "too many requests", "overloaded", "503",
                        "502", "504", "econnreset", "etimedout", "socket hang up", "provider error",
                        "service unavailable", "connection error", "fetch failed")


def _heartbeat_on() -> bool:
    """FACTORY_HEARTBEAT=0 turns the heartbeat off on a local machine; on by default."""
    return os.environ.get("FACTORY_HEARTBEAT", "1") != "0"


def _kill_tree(proc: subprocess.Popen) -> None:
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
        else:
            proc.kill()
    except Exception:  # noqa: BLE001
        pass


def _pid_alive(pid: int) -> bool:
    from observability.heartbeat import pid_alive
    return pid_alive(pid)


def run_opencode(agent: str, model: str, message: str, log_path: str, title: str,
                 timeout_s: int, cwd: str, done_check: Optional[Callable[[], bool]] = None,
                 done_grace_s: float = 60, poll_s: float = 10) -> Dict[str, Any]:
    """Run one headless OpenCode session. Never raises.

    done_check: the factory's own record says this session's job is finished (e.g. its task was
    submitted). Once it has held for done_grace_s the session is ended - its work is already
    recorded, and a model that keeps going only burns time (seen live: 20 min after submit)."""
    cmd = [fconfig.opencode_bin(), "run", "--standalone", "--auto", "--format", "json",
           "--archived", "--agent", agent, "--model", model, "--title", title[:80], message]
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    usage: Dict[str, Dict[str, float]] = {}
    texts: List[str] = []
    errors: List[str] = []
    tools = 0
    session = None
    t0 = time.time()
    timed_out = False
    stopped_done = False
    try:
        with open(log_path, "w", encoding="utf-8") as log:
            proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
                                    errors="replace", bufsize=1)
            fired = threading.Event()
            timer = threading.Timer(timeout_s, lambda: (fired.set(), _kill_tree(proc)))
            timer.start()
            finished = threading.Event()
            if done_check is not None:
                def _watch() -> None:
                    since = None
                    while proc.poll() is None and not finished.is_set():
                        try:
                            ok = bool(done_check())
                        except Exception:  # noqa: BLE001
                            ok = False
                        since = (since or time.time()) if ok else None
                        if since and time.time() - since >= done_grace_s:
                            finished.set()
                            _kill_tree(proc)
                            return
                        time.sleep(poll_s)
                threading.Thread(target=_watch, daemon=True).start()
            try:
                for line in proc.stdout:
                    log.write(line)
                    s = line.strip()
                    if not s.startswith("{"):
                        if s:
                            errors.append(s[:300])
                        continue
                    try:
                        ev = json.loads(s)
                    except json.JSONDecodeError:
                        continue
                    session = session or ev.get("sessionID")
                    part = ev.get("part") or {}
                    typ = ev.get("type")
                    if typ == "step_finish":
                        usage_mod.stream_add(usage, model, part)
                    elif typ == "text" and part.get("text"):
                        texts.append(part["text"])
                    elif typ == "tool_use":
                        tools += 1
                    elif typ == "error" or ev.get("error"):
                        errors.append(json.dumps(ev.get("error") or ev)[:500])
                proc.wait()
            finally:
                timer.cancel()
                timed_out = fired.is_set()
                stopped_done = finished.is_set()
                finished.set()
        code = 0 if stopped_done else proc.returncode
    except Exception as e:  # noqa: BLE001
        code = -1
        errors.append(f"{type(e).__name__}: {e}")
    blob = " ".join(errors).lower()
    failed = code != 0 or (not texts and tools == 0)
    auth_error = failed and any(h in blob for h in AUTH_ERROR_HINTS)
    quota_error = failed and any(h in blob for h in QUOTA_ERROR_HINTS)
    provider_error = failed and (auth_error or quota_error or any(h in blob for h in PROVIDER_ERROR_HINTS))
    return {"exit_code": code, "session": session, "usage": usage, "tool_calls": tools,
            "text_tail": "\n".join(texts)[-1500:], "text_full": "\n".join(texts)[-20000:], "errors": errors[-5:], "timed_out": timed_out,
            "stopped_when_done": stopped_done,
            "provider_error": provider_error, "auth_error": auth_error, "quota_error": quota_error, "seconds": round(time.time() - t0, 1), "log": log_path}


def model_check(model: str) -> Dict[str, Any]:
    """Prove the model is registered and can make a real tool call (needed for agents)."""
    root = fconfig.factory_root()
    res: Dict[str, Any] = {"model": model}
    try:
        r = subprocess.run([fconfig.opencode_bin(), "models"], capture_output=True, text=True, timeout=180,
                           cwd=root, encoding="utf-8", errors="replace")
        res["registered"] = model in r.stdout
    except Exception as e:  # noqa: BLE001
        res["registered"] = False
        res["error"] = str(e)
    if not res["registered"]:
        res["ok"] = False
        return res
    token = hashlib.sha1(str(time.time()).encode()).hexdigest()[:10]
    marker = os.path.join(fconfig.state_dir(), "ping.json")
    if os.path.exists(marker):
        os.remove(marker)
    msg = (f"Run this exact shell command from the current directory, then reply DONE:\n"
           f"python factory/core/cli.py ping {token}")
    log = os.path.join(fconfig.state_dir(), "logs", f"model-check-{token}.jsonl")
    out = run_opencode("factory-orchestrator", model, msg, log, f"model-check {token}", 300, root)
    try:
        ok = json.load(open(marker, encoding="utf-8")).get("token") == token
    except (OSError, json.JSONDecodeError):
        ok = False
    res.update({"tool_call_ok": ok, "tool_calls": out["tool_calls"], "seconds": out["seconds"],
                "errors": out["errors"], "log": log, "ok": ok})
    return res


class Supervisor:
    def __init__(self, ctx, project_id: str, model: str, max_iterations: Optional[int] = None,
                 runner=run_opencode, sleep=time.sleep):
        self.ctx = ctx
        self.st = ctx.state
        self.lc = ctx.lc
        self.pid = project_id
        self.cfg = ctx.cfg
        sv = self.cfg.get("supervisor") or {}
        self.max_iter = max_iterations or int(sv.get("max_iterations", 120))
        self.wall = float(sv.get("max_wall_clock_minutes", 300)) * 60
        self.iter_timeout = int(float(sv.get("iteration_timeout_minutes", 45)) * 60)
        self.stall_limit = int(sv.get("stall_iterations", 4))
        self.retry_attempts = int(sv.get("provider_retry_attempts", 4))
        self.retry_base = float(sv.get("provider_retry_base_seconds", 15))
        self.models = [model] + [m for m in self.cfg.get("fallback_models") or [] if m != model]
        self.model_idx = 0
        self._cur: Optional[str] = None
        self.dead_models: set = set()  # failed for good this run (provider down / key / credit)
        # Per-role models apply only when the run uses the factory's default model; a model the
        # person picked explicitly is used for every role.
        self.agent_models = (dict(self.cfg.get("agent_models") or {})
                             if model == self.cfg.get("model") else {})
        self.runner = runner
        self.sleep = sleep
        self.human_wait = float(sv.get("human_wait_minutes", 120)) * 60
        self.human_poll_s = 30.0
        self._waited = 0.0
        self.root = fconfig.factory_root()
        self.ws = self.st.get_project(project_id)["workspace_path"]
        self._stop = threading.Event()
        self._intake_tries = 0

    # ------------------------------------------------------------ infra

    @property
    def model(self) -> str:
        return self._cur or self.models[self.model_idx]

    def _chain_for(self, agent: str) -> List[str]:
        """The role's preferred model first (planning/judgement roles get the strongest model,
        builders the fast one), then the run's fallback chain; models that failed for good are
        skipped. Never empty: the last resort is always tried."""
        chain: List[str] = []
        for m in ([self.agent_models.get(agent)] if self.agent_models.get(agent) else []) + self.models:
            if m and m not in chain and m not in self.dead_models:
                chain.append(m)
        return chain or [self.models[-1]]

    def log(self, action: str, **kw) -> None:
        self.ctx.audit.log("supervisor", action, self.pid, **kw)

    def _lease_loop(self) -> None:
        from observability import heartbeat as hb
        while not self._stop.wait(30):
            write_lease(fconfig.state_dir(), self.pid, True)
            if _heartbeat_on():
                hb.ensure_running(self.pid)  # revive a dead heartbeat (else the board shows STALLED)

    def _signature(self) -> str:
        st, pid = self.st, self.pid
        parts = [json.dumps(self.lc.phase_status(pid), sort_keys=True)]
        parts += [f"{t['task_id']}:{t['status']}:{t['attempts']}:{t.get('review_cycles')}"
                  for t in st.list_tasks(pid)]
        for table in ("test_results", "reviews", "git_commits", "change_requests"):
            parts.append(str(st.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE project_id=?",
                                             (pid,)).fetchone()[0]))
        parts += [f"{r[0]}:{r[1]}:{r[2]}" for r in st.conn.execute(
            "SELECT defect_id, status, fix_attempts FROM defects WHERE project_id=?", (pid,))]
        p = st.get_project(pid)
        parts += [str(p.get("slug")), str(p.get("status"))]
        from quality_gates.artifacts import latest_change_mtime
        parts.append(str(int(latest_change_mtime(self.ws))))
        for f in ("requirements.md", "scenarios.md", "architecture.md", "tasks.json", "factory.json",
                  "SECURITY_REVIEW.md", "VALIDATION_REPORT.md"):
            fp = os.path.join(self.ws, f)
            parts.append(str(int(os.path.getmtime(fp))) if os.path.exists(fp) else "-")
        return hashlib.sha256("|".join(parts).encode()).hexdigest()

    def _add_usage(self, usage: Dict[str, Dict[str, float]]) -> None:
        if not usage:
            return
        p = self.st.get_project(self.pid)
        acc = json.loads(p.get("usage_stream") or "{}")
        for model, vals in usage.items():
            m = acc.setdefault(model, {k: 0.0 for k in usage_mod.FIELDS})
            for k, v in vals.items():
                m[k] = m.get(k, 0.0) + v
        self.st.conn.execute("UPDATE projects SET usage_stream=? WHERE project_id=?", (json.dumps(acc), self.pid))
        self.st.conn.commit()

    def _provider_block_reason(self, res: Dict[str, Any]) -> str:
        if res.get("quota_error"):
            return (f"model provider is out of credit/quota for {self.model} and no fallback model "
                    f"worked - add credit or run with another --model")
        if res.get("auth_error"):
            prov = self.model.split("/", 1)[0]
            env = {"nvidia": "NVIDIA_API_KEY", "buildathon": "BUILDATHON_LLM_API_KEY",
                   "openrouter": "OPENROUTER_API_KEY"}.get(prov, "the provider's API key")
            return (f"model provider rejected the API key for {self.model} (authorization failed) - "
                    f"check {env}, or run with another --model")
        return ("model provider unavailable after retries and fallbacks: "
                + "; ".join(res.get("errors") or [])[:150])

    def _wait_for_human(self) -> bool:
        """A real open question: keep the run alive (lease + heartbeat show waiting_on_human) and
        continue as soon as it is answered (`cli.py respond`). Returns False after the wait budget."""
        from observability import heartbeat as hb
        limit = self.human_wait
        t0 = time.time()
        self._waited = 0.0
        self.log("human.wait", args={"limit_min": limit / 60})
        while time.time() - t0 < limit:
            if not self.lc.pending_human(self.pid):
                self._waited = time.time() - t0
                self.log("human.answered", result={"waited_s": round(self._waited)})
                return True
            if _heartbeat_on():
                hb.ensure_running(self.pid)
            self.sleep(self.human_poll_s)
        self._waited = time.time() - t0
        return False

    def _done_check(self, action: Dict[str, Any]) -> Optional[Callable[[], bool]]:
        """The factory's own state says a delegated job is finished: an engineer's task left
        in_progress (submitted), or a task review was recorded (task left implemented)."""
        tid = action.get("task_id") or (action.get("record_review") or {}).get("task_id")
        if not tid:
            return None
        want = "implemented" if action.get("record_review") is not None else "in_progress"

        def check() -> bool:
            st = FactoryState(fconfig.db_path())  # own connection: runs on the watcher thread
            try:
                t = st.get_task(tid)
                return bool(t) and t["status"] != want
            finally:
                st.close()
        return check

    def _record_review_from_text(self, task_id: Optional[str], res: Dict[str, Any]) -> None:
        """The reviewer must record its decision itself; if it only stated it, record the explicit
        'DECISION: ...' line on its behalf through the normal evidence API (same guards apply).
        Without an explicit line nothing is recorded and the review step simply repeats."""
        import re
        from core import commands as C
        if task_id:
            t = self.st.get_task(task_id)
            if not t or t["status"] != "implemented":
                return  # already decided (or invalidated)
        else:
            rv = self.st.latest_review(self.pid, None)
            if rv and not self.lc.code_changed_since(self.pid, rv["created_at"]):
                return
        text = res.get("text_full") or res.get("text_tail") or ""
        m = list(re.finditer(r"DECISION:\s*\**\s*(ACCEPT|REJECT|REWORK)\b[\s*\-:–—]*(.*)", text, re.I))
        if not m:
            self.log("review.no_decision", args={"task": task_id})
            return
        decision, reason = m[-1].group(1).upper(), m[-1].group(2).strip()
        notes = (reason or "") + "\n---\n" + text[-1500:]
        out = C.review_record(self.ctx, self.pid, task_id, decision, notes.strip(), "code-reviewer")
        self.log("review.recorded_from_text", args={"task": task_id, "decision": decision}, result=out)

    def _trace(self, agent: str, label: str, res: Dict[str, Any]) -> None:
        """Optional Langfuse generation per agent session (no-op without LANGFUSE_* env)."""
        try:
            from observability.tracing import get_tracer
            tr = get_tracer()
            end = time.time()
            for model, u in (res.get("usage") or {}).items():
                tr.generation(self.pid, f"{agent}: {label}"[:120], model,
                              input_tokens=int(u.get("input_tokens", 0)),
                              output_tokens=int(u.get("output_tokens", 0)),
                              cache_read_tokens=int(u.get("cache_read_tokens", 0)),
                              cost_usd=u.get("cost_usd") or None,
                              start_time=end - float(res.get("seconds") or 0), end_time=end,
                              output=(res.get("text_tail") or "")[-1000:],
                              metadata={"agent": agent, "session": res.get("session"),
                                        "tool_calls": res.get("tool_calls"), "exit_code": res.get("exit_code")})
        except Exception:  # noqa: BLE001 - tracing must never affect a run
            pass

    def _run_cli(self, command: str) -> Tuple[int, str]:
        argv = shlex.split(command, posix=True)
        if argv[:2] == ["python", "factory/core/cli.py"]:
            argv = [sys.executable, fconfig.cli_path()] + argv[2:]
        r = subprocess.run(argv, cwd=self.root, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=3600)
        out = (r.stdout or "") + (r.stderr or "")
        self.log("cli.run", args={"command": command}, result={"exit_code": r.returncode,
                                                               "tail": out[-600:]})
        return r.returncode, out

    def _agent(self, agent: str, message: str, it: int, label: str,
               done_check: Optional[Callable[[], bool]] = None) -> Dict[str, Any]:
        """Run an agent session with provider retry/backoff and model fallback."""
        attempt = 0
        chain = self._chain_for(agent)
        ci = 0
        self._cur = chain[0]
        while True:
            log = os.path.join(self.ws, ".factory", "logs", "opencode", f"iter-{it:03d}-{agent}-{attempt}.jsonl")
            self.st.set_activity(self.pid, f"{label} ({agent}, {self.model.split('/')[-1]})"[:200])
            kw = {"done_check": done_check} if (done_check and self.runner is run_opencode) else {}
            res = self.runner(agent, self.model, message, log, f"{self.pid} {label}"[:80],
                              self.iter_timeout, self.root, **kw)
            self._add_usage(res.get("usage") or {})
            self._trace(agent, label, res)
            self.log("agent.session", args={"agent": agent, "model": self.model, "label": label,
                                            "attempt": attempt},
                     result={k: res.get(k) for k in ("exit_code", "session", "tool_calls", "seconds",
                                                     "provider_error", "timed_out", "stopped_when_done",
                                                     "errors", "log")})
            if not res.get("provider_error"):
                return res
            attempt += 1
            if res.get("auth_error") or res.get("quota_error"):
                attempt = self.retry_attempts  # a rejected key / empty balance never recovers by waiting
            if attempt >= self.retry_attempts:
                if ci + 1 < len(chain):
                    self.dead_models.add(chain[ci])
                    ci += 1
                    self._cur = chain[ci]
                    if self._cur in self.models:
                        self.model_idx = self.models.index(self._cur)
                    self.st.record_event(self.pid, "model_fallback", {"to": self.model, "agent": agent})
                    self.log("model.fallback", args={"to": self.model, "agent": agent})
                    attempt = 0
                    continue
                return res
            wait = min(self.retry_base * (2 ** (attempt - 1)), 300)
            self.st.set_activity(self.pid, f"Model provider error; retrying in {int(wait)}s")
            self.sleep(wait)

    # ------------------------------------------------------------ prompts

    def _delegate_message(self, action: Dict[str, Any]) -> str:
        p = self.st.get_project(self.pid)
        then = action.get("then") or []
        return (
            f"You are working on project {self.pid} ('{p.get('slug') or p['name']}') of the AI Software "
            f"Factory. The project workspace is {self.ws} (absolute path; create/edit files only there). "
            f"The factory root (where you run `python factory/core/cli.py ...`) is the current directory.\n"
            f"Work autonomously: never ask questions; when something is unclear choose the safest sensible "
            f"default and record it. Do not commit or push (the factory does that after verification).\n\n"
            f"YOUR TASK:\n{action['instruction']}\n\n"
            + (("When you are done, run these commands yourself and fix anything they report until they "
                "succeed:\n" + "\n".join(then) + "\n") if then else "")
            + "Do ONLY this task. Do not run `cli.py next`, do not start other phases or tasks; the factory "
              "decides what happens next. Finish with a short summary of what you did.")

    # ------------------------------------------------------------ main loop

    def run(self) -> Dict[str, Any]:
        from observability import heartbeat as hb
        from observability.floor_reporter import read_lease
        other = read_lease(fconfig.state_dir(), self.pid)
        if other and other.get("pid") != os.getpid() and _pid_alive(int(other.get("pid") or 0)):
            # Never let two supervisors drive the same project (duplicate agents, racing commits).
            self.log("run.refused", args={"reason": "another supervisor is running", "pid": other.get("pid")})
            return {"status": "REFUSED", "project_id": self.pid,
                    "summary": f"another supervisor (pid {other.get('pid')}) is already running this project"}
        if _heartbeat_on():
            hb.ensure_running(self.pid)
        write_lease(fconfig.state_dir(), self.pid, True)
        lease_thread = threading.Thread(target=self._lease_loop, daemon=True)
        lease_thread.start()
        t_start = time.time()
        stall = 0
        last_sig = self._signature()
        self_attempts = 0
        result: Dict[str, Any] = {}
        self.log("run.start", args={"model": self.model, "max_iterations": self.max_iter})
        try:
            for it in range(1, self.max_iter + 1):
                if time.time() - t_start > self.wall:
                    result = self._block(f"wall-clock budget of {int(self.wall / 60)} min exhausted")
                    break
                nx = self.lc.next(self.pid)
                status, action = nx["status"], nx["action"]
                self.log("iteration", args={"n": it, "phase": nx["phase"]},
                         result={"status": status, "action": action.get("type"),
                                 "agent": action.get("agent"), "summary": action.get("summary")})
                if status == "WAITING_HUMAN" and self._wait_for_human():
                    t_start += self._waited  # time spent waiting for a person is not work time
                    continue  # answered: carry on by itself, no restart needed
                if status in ("DONE", "BLOCKED", "WAITING_HUMAN"):
                    result = {"status": status, "phase": nx["phase"], "summary": action.get("summary")}
                    break
                typ = action.get("type")
                if typ == "run":
                    for c in action.get("commands") or []:
                        self._run_cli(c)
                elif typ == "delegate" and nx["phase"] == "intake" and self._intake_tries >= 3:
                    # Deterministic fallback: keyword slug from the problem statement.
                    from vcs.naming import fallback_slug
                    from core import commands as C
                    p = self.st.get_project(self.pid)
                    C.name_project(self.ctx, self.pid, fallback_slug(p["problem_statement"]),
                                   p["problem_statement"][:280])
                elif typ == "delegate":
                    if nx["phase"] == "intake":
                        self._intake_tries += 1
                    res = self._agent(action["agent"], self._delegate_message(action), it,
                                      action.get("summary") or action["agent"],
                                      done_check=self._done_check(action))
                    if res.get("provider_error"):
                        result = self._block(self._provider_block_reason(res))
                        break
                    if action.get("record_review") is not None:
                        self._record_review_from_text(action["record_review"].get("task_id"), res)
                    for c in action.get("then") or []:
                        self._run_cli(c)
                elif typ == "self":
                    self_attempts += 1
                    if nx["phase"] == "intake" and self_attempts > 3:
                        # Deterministic fallback: keyword slug from the problem statement.
                        from vcs.naming import fallback_slug
                        from core import commands as C
                        p = self.st.get_project(self.pid)
                        C.name_project(self.ctx, self.pid, fallback_slug(p["problem_statement"]),
                                       p["problem_statement"][:280])
                    else:
                        msg = (f"Project {self.pid}. Workspace {self.ws}. The factory root is the current "
                               f"directory. Never ask questions.\n\n{action['instruction']}")
                        res = self._agent("factory-orchestrator", msg, it, action.get("summary") or "orchestrator")
                        if res.get("provider_error"):
                            result = self._block(self._provider_block_reason(res))
                            break
                elif typ == "blocked":
                    result = self._block(action.get("summary") or "blocked")
                    break
                sig = self._signature()
                if sig == last_sig:
                    stall += 1
                    self.log("stall", result={"count": stall})
                    if stall >= self.stall_limit:
                        result = self._block(f"no progress for {stall} iterations at phase {nx['phase']}: "
                                             f"{action.get('summary')}")
                        break
                else:
                    stall = 0
                    last_sig = sig
            else:
                result = self._block(f"iteration budget ({self.max_iter}) exhausted")
            if not result:
                result = {"status": "BLOCKED", "summary": "unknown"}
        finally:
            self._stop.set()
            clear_lease(fconfig.state_dir(), self.pid)
        p = self.st.get_project(self.pid)
        result.update({"project_id": self.pid, "project_status": p["status"], "repo": p.get("repo_url"),
                       "minutes": round((time.time() - t_start) / 60, 1), "model": self.model})
        self.log("run.end", result=result)
        if result["status"] == "DONE":
            self.ctx.reporter.done(self.pid, p.get("current_activity") or "delivered")  # retry if unsent
        return result

    def _block(self, reason: str) -> Dict[str, Any]:
        self.st.set_activity(self.pid, f"BLOCKED: {reason}"[:200], "blocked")
        self.st.record_event(self.pid, "run_blocked", {"reason": reason})
        self.log("blocked", args={"reason": reason})
        self.ctx.reporter.status_event(self.pid)
        return {"status": "BLOCKED", "summary": reason}
