"""Local mock of the Factory Floor ingest server, enforcing the reporting guide.

    python tests/mock_floor_server.py --port 8787 --token <token> --log floor-received.jsonl

Rules checked (from the guide): Bearer token (401), JSON body <= 32 KB, type enum,
pipeline stages (1-20, <= 30 chars, unique), stage must be a declared stage, status enum,
now <= 200 chars, links <= 5 (http/https), usage shape, 30 messages/minute (429).
Every request is appended to the log with the response code and any problems, so a
run can be audited afterwards (`--summary` prints the contract report).
"""

from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TYPES = {"heartbeat", "pipeline", "stage_change", "human_intervention", "artifact", "done"}
STATUSES = {"working", "blocked", "waiting_on_human", "done"}


class State:
    stages = None
    times = []
    lock = threading.Lock()
    token = None
    log = None


def check(body):
    problems = []
    t = body.get("type")
    if t not in TYPES:
        problems.append(f"type must be one of {sorted(TYPES)}")
    if t == "pipeline":
        st = body.get("stages")
        if not isinstance(st, list) or not 1 <= len(st) <= 20:
            problems.append("stages: 1-20 names")
        elif len(set(st)) != len(st) or any(len(s) > 30 for s in st):
            problems.append("stages: unique, <= 30 chars")
        else:
            State.stages = st
    if "stage" in body and State.stages and body["stage"] not in State.stages:
        problems.append(f"stage '{body['stage']}' not in pipeline")
    if "status" in body and body["status"] not in STATUSES:
        problems.append("bad status")
    if len(str(body.get("now", ""))) > 200:
        problems.append("now > 200 chars")
    links = body.get("links") or {}
    if len(links) > 5 or any(not str(v).startswith(("http://", "https://")) for v in links.values()):
        problems.append("links: <= 5 http(s) urls")
    u = body.get("usage")
    if u is not None and not isinstance(u.get("by_model", []), list):
        problems.append("usage.by_model must be a list")
    return problems


class H(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n)
        code, problems, body = 202, [], None
        if (self.headers.get("User-Agent") or "").startswith("Python-urllib"):
            code, problems = 403, ["error code: 1010 (real board CDN blocks the default Python agent)"]
        elif self.headers.get("Authorization") != f"Bearer {State.token}":
            code = 401
        elif n > 32 * 1024:
            code, problems = 400, ["body > 32KB"]
        else:
            with State.lock:
                now = time.time()
                State.times = [x for x in State.times if now - x < 60] + [now]
                if len(State.times) > 30:
                    code = 429
            if code == 202:
                try:
                    body = json.loads(raw)
                    problems = check(body)
                    code = 400 if problems else 202
                except json.JSONDecodeError:
                    code, problems = 400, ["invalid JSON"]
        with State.lock, open(State.log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"rx": time.time(), "code": code, "problems": problems,
                                "size": n, "body": body}) + "\n")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"problems": problems} if problems else {"ok": True}).encode())

    def log_message(self, *a):
        pass


def summary(path):
    rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    ok = [r for r in rows if r["code"] == 202]
    types = [r["body"]["type"] for r in ok]
    hb = [r["rx"] for r in ok if r["body"]["type"] == "heartbeat"]
    gaps = [round(b - a, 1) for a, b in zip(hb, hb[1:])]
    done_idx = [i for i, t in enumerate(types) if t == "done"]
    after_done = types[done_idx[0] + 1:] if done_idx else []
    rep = {
        "messages": len(rows), "accepted": len(ok),
        "rejected": [(r["code"], r["problems"]) for r in rows if r["code"] != 202][:10],
        "first_type": types[0] if types else None,
        "counts": {t: types.count(t) for t in sorted(set(types))},
        "heartbeat_gap_seconds": {"max": max(gaps) if gaps else None,
                                  "median": sorted(gaps)[len(gaps) // 2] if gaps else None},
        "max_silence_seconds": max((b - a for a, b in zip([r["rx"] for r in ok], [r["rx"] for r in ok][1:])),
                                   default=None),
        "done_count": len(done_idx), "messages_after_done": after_done,
        "stages_seen": sorted({r["body"].get("stage") for r in ok if r["body"].get("stage")}),
        "last_usage": next((r["body"].get("usage") for r in reversed(ok) if r["body"].get("usage")), None),
        "human_interventions_max": max((r["body"].get("human_interventions", 0) or 0 for r in ok), default=0),
    }
    print(json.dumps(rep, indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--token", default="local-test-token")
    ap.add_argument("--log", default="floor-received.jsonl")
    ap.add_argument("--summary", action="store_true")
    a = ap.parse_args()
    if a.summary:
        summary(a.log)
    else:
        State.token, State.log = a.token, a.log
        print(f"mock Factory Floor on http://127.0.0.1:{a.port}/v1/events", flush=True)
        ThreadingHTTPServer(("127.0.0.1", a.port), H).serve_forever()
