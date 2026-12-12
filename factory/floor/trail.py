"""The trail judges read: decisions, human questions/answers, factory-logs/, FACTORY.md."""

from __future__ import annotations

import glob
import json
import os
import shutil
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from floor import board
from floor import config as cfgmod
from floor.config import Config


def _iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def trail_dir() -> str:
    path = os.path.join(cfgmod.STATE_DIR, "trail")
    os.makedirs(path, exist_ok=True)
    return path


def _jsonl(name: str, record: dict[str, Any]) -> None:
    with open(os.path.join(trail_dir(), name), "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": _iso(), **record}) + "\n")


def decide(topic: str, decision: str, why: str, by: str = "factory") -> None:
    """Write down every judgement call (asked or decided on purpose)."""
    path = os.path.join(trail_dir(), "decisions.md")
    new = not os.path.exists(path)
    with open(path, "a", encoding="utf-8") as fh:
        if new:
            fh.write("# Decisions\n\n")
        fh.write(f"## {topic}\n- Decision: {decision}\n- Why: {why}\n- By: {by}\n- At: {_iso()}\n\n")


# --- asking a human (file channel: works while the agent runs headless) -------------


def questions_dir() -> str:
    path = os.path.join(cfgmod.STATE_DIR, "questions")
    os.makedirs(path, exist_ok=True)
    return path


def ask(cfg: Config, question: str, default: str, why: str) -> tuple[str, bool]:
    """Post a question, set waiting_on_human, wait for `cli.py answer`; else use the default."""
    qid = uuid.uuid4().hex[:6]
    qfile = os.path.join(questions_dir(), f"{qid}.question.txt")
    afile = os.path.join(questions_dir(), f"{qid}.answer.txt")
    with open(qfile, "w", encoding="utf-8") as fh:
        fh.write(f"{question}\n\nDefault if no answer: {default}\nWhy it matters: {why}\n")
    timeout = cfg.int("FACTORY_HUMAN_TIMEOUT_S")
    print(f"QUESTION {qid}: {question}\n  Answer within {timeout}s with:\n"
          f"  python factory/core/cli.py answer {qid} \"<your answer>\"", flush=True)
    board.set_status(cfg, "waiting_on_human", f"Asking: {question}"[:200])
    deadline = time.time() + timeout
    answer = ""
    while time.time() < deadline:
        if os.path.exists(afile):
            with open(afile, encoding="utf-8") as fh:
                answer = fh.read().strip()
            break
        time.sleep(2)
    board.set_status(cfg, "working", "Back to work")
    if answer:
        _jsonl("human_inputs.jsonl", {"id": qid, "question": question, "answer": answer})
        board.human(cfg, f"Answered: {question}"[:200])
        decide(question, answer, "Human answer", "human")
        return answer, True
    decide(question, default, why or "No answer in time; default chosen on purpose",
           "factory (no answer, used default)")
    return default, False


def answer(qid: str, text: str) -> bool:
    if not os.path.exists(os.path.join(questions_dir(), f"{qid}.question.txt")):
        return False
    with open(os.path.join(questions_dir(), f"{qid}.answer.txt"), "w", encoding="utf-8") as fh:
        fh.write(text)
    return True


def pending_questions() -> list[str]:
    out = []
    for q in sorted(glob.glob(os.path.join(questions_dir(), "*.question.txt"))):
        qid = os.path.basename(q).split(".")[0]
        if not os.path.exists(os.path.join(questions_dir(), f"{qid}.answer.txt")):
            with open(q, encoding="utf-8") as fh:
                out.append(f"{qid}: {fh.readline().strip()}")
    return out


# --- factory-logs/ and FACTORY.md ------------------------------------------------------


def sync(cfg: Config) -> str:
    """Copy logs, agent prompts and the trail into <repo>/factory-logs/."""
    dest = os.path.join(cfg.repo, "factory-logs")
    os.makedirs(dest, exist_ok=True)
    root = cfgmod.FACTORY_ROOT
    copies = {
        os.path.join(cfgmod.STATE_DIR, "events.jsonl"): "events.jsonl",
        os.path.join(cfgmod.STATE_DIR, "board_events.jsonl"): "board_events.jsonl",
        os.path.join(cfgmod.STATE_DIR, "baseline.json"): "baseline.json",
    }
    for src, name in copies.items():
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(dest, name))
    for sub in ("trail", "logs", "questions"):
        src = os.path.join(cfgmod.STATE_DIR, sub)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(dest, sub), dirs_exist_ok=True)
    # The prompts every agent ran with
    for sub in ("agents", "commands"):
        src = os.path.join(root, ".opencode", sub)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(dest, "prompts", sub), dirs_exist_ok=True)
    return dest


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def factory_doc(cfg: Config, requirement: str, gates_md: str, fresh: str) -> str:
    status = board.load_status()
    decisions = _read(os.path.join(trail_dir(), "decisions.md")) or "No judgement calls needed."
    humans = _read(os.path.join(trail_dir(), "human_inputs.jsonl")).splitlines()
    usage = status.get("usage", {}).get("by_model", [])
    stuck = [ln for ln in _read(os.path.join(trail_dir(), "stuck.md")).splitlines() if ln.strip()]
    doc = f"""# FACTORY.md

Generated by the factory on {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC.

## How the factory works
An OpenCode primary agent (factory-orchestrator) runs the lifecycle and delegates to specialist
subagents (business analyst, solution architect, backend/frontend engineers, code reviewer,
QA engineer, independent validator). A Python engine (factory/core/cli.py) owns state, gates,
the progress board, git, checks and this trail. A separate heartbeat process reports every
minute. Stages: {", ".join(cfgmod.STAGES)}.

Agent prompts used: `factory-logs/prompts/`. Full event log: `factory-logs/events.jsonl`.

## How it tested its own work
- Baseline before any change; already failing: {", ".join(json.loads(_read(os.path.join(cfgmod.STATE_DIR, "baseline.json")) or "{}").get("failed_before_changes", [])) or "none"}.
- Type check, tests and build after every task (`cli.py checks`); browser check of the app.
- A separate code-reviewer agent reviews each diff; UI kit guard rejects restyled kit components.
- Fresh clone (install, DB reset, checks): {fresh}.
- Final checks before push:

{gates_md[-3000:]}

## Requirement
{requirement[:2000]}

## Decisions and why
{decisions}

## Where it got stuck and what people did
{chr(10).join(stuck) or "- Nothing recorded as stuck."}
- Human interventions (running total): {status.get("human_interventions", 0)}; answered questions: {len(humans)}
  (see factory-logs/trail/human_inputs.jsonl).

## Cost
""" + ("\n".join(f"- {m['model']}: {m.get('input_tokens', 0)} in / {m.get('output_tokens', 0)} out"
                for m in usage) or "- Not available") + "\n"
    path = os.path.join(cfg.repo, "FACTORY.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(doc)
    return path


def stuck(note: str) -> None:
    with open(os.path.join(trail_dir(), "stuck.md"), "a", encoding="utf-8") as fh:
        fh.write(f"- {_iso()}: {note}\n")
