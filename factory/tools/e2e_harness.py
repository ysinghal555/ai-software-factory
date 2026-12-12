"""Generic browser crawler: every visible control must do something.

Independent of the tests the agents write. Starts the app (factory.json),
opens it in headless Chromium, and repeatedly clicks every visible, enabled
control (buttons, submit inputs, role=button, same-page links). Before a click
it fills empty text inputs so forms can submit. A click passes if it causes
any observable effect within the settle window:
  * a network request, or
  * a DOM mutation (nodes, attributes, text), or
  * a navigation / URL change, or
  * a dialog (alert/confirm).
A control with no effect is a failure (it is exactly what a user experiences as
"I clicked and nothing happened"). Console errors and uncaught page errors are
also failures.

Ignore list: factory.json "ui": {"crawl_ignore": ["#css-selector", ...]}
(for controls whose no-op is intended; every ignore is logged).
"""

from __future__ import annotations

import json
import os
import sys
import time
from typing import Any, Dict, List

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))

from tools import app_runner  # noqa: E402

_INIT_SCRIPT = """
window.__factoryMutations = 0;
window.__factoryHandlerCalls = 0;
(function () {
  // Count invocations of user-interaction listeners attached to elements
  // (not document/window/body), so a wired control counts even when its
  // effect is device-dependent (e.g. microphone) and invisible headless.
  var TYPES = {click: 1, submit: 1, mousedown: 1, mouseup: 1, pointerdown: 1, pointerup: 1,
               touchstart: 1, touchend: 1, keydown: 1, change: 1, input: 1};
  var origAdd = EventTarget.prototype.addEventListener;
  var origRemove = EventTarget.prototype.removeEventListener;
  var wrapped = new WeakMap();
  EventTarget.prototype.addEventListener = function (type, listener, opts) {
    if (listener && TYPES[type] && this !== window && this !== document &&
        this !== document.body && this !== document.documentElement) {
      var w = wrapped.get(listener);
      if (!w) {
        w = function () {
          window.__factoryHandlerCalls++;
          return typeof listener === 'function' ? listener.apply(this, arguments)
                                                : listener.handleEvent.apply(listener, arguments);
        };
        wrapped.set(listener, w);
      }
      return origAdd.call(this, type, w, opts);
    }
    return origAdd.call(this, type, listener, opts);
  };
  EventTarget.prototype.removeEventListener = function (type, listener, opts) {
    var w = listener && wrapped.get(listener);
    return origRemove.call(this, type, w || listener, opts);
  };
})();
(function () {
  function start() {
    try {
      new MutationObserver(function (m) { window.__factoryMutations += m.length; })
        .observe(document.documentElement, {subtree: true, childList: true, attributes: true,
                                            characterData: true});
    } catch (e) {}
  }
  if (document.documentElement) start(); else document.addEventListener('DOMContentLoaded', start);
})();
"""

_CANDIDATES_JS = """
() => {
  const sel = 'button, input[type=submit], input[type=button], input[type=reset], [role=button], a[href]';
  const out = [];
  const nodes = Array.from(document.querySelectorAll(sel));
  nodes.forEach((el, i) => {
    const r = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    const visible = r.width > 0 && r.height > 0 && style.visibility !== 'hidden' &&
                    style.display !== 'none' && el.offsetParent !== null;
    if (!visible || el.disabled || el.getAttribute('aria-disabled') === 'true') return;
    if (el.tagName === 'A') {
      const href = el.getAttribute('href') || '';
      if (href && !href.startsWith('#') && !href.startsWith('javascript:')) {
        try { if (new URL(href, location.href).origin !== location.origin) return; } catch (e) { return; }
      }
    }
    const id = el.id ? '#' + CSS.escape(el.id) : null;
    const text = (el.innerText || el.value || el.getAttribute('aria-label') || '').trim().slice(0, 60);
    const key = id || (el.tagName + ':' + text + ':' + i);
    el.setAttribute('data-factory-crawl', key);
    const inline = typeof el.onclick === 'function' ||
                   (el.form && typeof el.form.onsubmit === 'function');
    out.push({key: key, id: id, tag: el.tagName.toLowerCase(), text: text, inline: inline});
  });
  return out;
}
"""

_FILL_JS = """
() => {
  let n = 0;
  document.querySelectorAll('input, textarea').forEach(el => {
    const t = (el.getAttribute('type') || 'text').toLowerCase();
    const r = el.getBoundingClientRect();
    if (r.width === 0 || el.disabled || el.readOnly) return;
    if (['text','search','email','url','tel','password','number',''].includes(t) || el.tagName === 'TEXTAREA') {
      if (!el.value) {
        el.value = t === 'email' ? 'qa@example.com' : (t === 'number' ? '3' : 'factory crawl test input');
        el.dispatchEvent(new Event('input', {bubbles: true}));
        el.dispatchEvent(new Event('change', {bubbles: true}));
        n++;
      }
    }
  });
  return n;
}
"""


def crawl(base_url: str, ignore: List[str], max_clicks: int = 60, settle_ms: int = 900,
          timeout_s: int = 240) -> Dict[str, Any]:
    from playwright.sync_api import sync_playwright  # imported lazily

    results: List[Dict[str, Any]] = []
    console_errors: List[str] = []
    page_errors: List[str] = []
    ignored: List[str] = []
    deadline = time.time() + timeout_s

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context()
        ctx.add_init_script(_INIT_SCRIPT)
        page = ctx.new_page()
        requests: List[str] = []
        dialogs: List[str] = []
        page.on("request", lambda r: requests.append(r.method + " " + r.url))
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: page_errors.append(str(e)))

        def _dialog(d):
            dialogs.append(d.message)
            try:
                d.accept()
            except Exception:  # noqa: BLE001
                pass

        page.on("dialog", _dialog)
        page.goto(base_url, wait_until="networkidle", timeout=30000)
        clicked: set = set()
        while len(clicked) < max_clicks and time.time() < deadline:
            cands = [c for c in page.evaluate(_CANDIDATES_JS) if c["key"] not in clicked]
            todo = []
            for c in cands:
                if any(c["id"] == s or (s.startswith("#") is False and s in c["key"]) for s in ignore):
                    ignored.append(c["key"])
                    clicked.add(c["key"])
                else:
                    todo.append(c)
            if not todo:
                break
            c = todo[0]
            clicked.add(c["key"])
            page.evaluate(_FILL_JS)
            page.wait_for_timeout(50)
            before_req = len(requests)
            before_dialogs = len(dialogs)
            url_before = page.url
            page.evaluate("() => { window.__factoryMutations = 0; window.__factoryHandlerCalls = 0; }")
            err = None
            try:
                page.locator(f'[data-factory-crawl="{c["key"]}"]').first.click(timeout=5000)
            except Exception as e:  # noqa: BLE001
                err = str(e).splitlines()[0][:200]
            page.wait_for_timeout(settle_ms)
            try:
                mutations, handlers = page.evaluate(
                    "() => [window.__factoryMutations || 0, window.__factoryHandlerCalls || 0]")
            except Exception:  # noqa: BLE001  (page navigated)
                mutations, handlers = 0, 0
            effect = {
                "requests": requests[before_req:][:5],
                "mutations": mutations,
                "handlers_invoked": handlers + (1 if c.get("inline") else 0),
                "navigated": page.url != url_before,
                "dialogs": dialogs[before_dialogs:],
            }
            has_effect = bool(effect["requests"] or mutations or effect["handlers_invoked"]
                              or effect["navigated"] or effect["dialogs"])
            results.append({"control": c, "effect": effect, "ok": has_effect and not err,
                            "error": err})
            if effect["navigated"]:
                try:
                    page.goto(base_url, wait_until="networkidle", timeout=30000)
                except Exception:  # noqa: BLE001
                    break
        browser.close()

    dead = [r for r in results if not r["ok"]]
    failures = [f"control {r['control']['key']} ('{r['control']['text']}') "
                + (f"could not be clicked: {r['error']}" if r["error"] else
                   "had no observable effect (no handler ran, no request, no DOM change, "
                   "no navigation) - the control is not wired")
                for r in dead]
    failures += [f"console error: {e}" for e in console_errors[:10]]
    failures += [f"uncaught page error: {e}" for e in page_errors[:10]]
    return {"ok": not failures and bool(results), "controls_clicked": len(results),
            "failures": failures if results else ["no clickable controls found on the page"],
            "ignored": ignored, "results": results}


def run(ws: str) -> Dict[str, Any]:
    """Start the app from factory.json, crawl it, stop it."""
    fj = os.path.join(ws, "factory.json")
    try:
        cfg = json.load(open(fj, encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return {"ok": False, "failures": [f"cannot read factory.json: {e}"], "controls_clicked": 0}
    app_cfg = cfg.get("app") or {}
    if not app_cfg.get("start"):
        return {"ok": False, "failures": ["factory.json app.start missing"], "controls_clicked": 0}
    started = app_runner.start(ws, app_cfg)
    if not started["ok"]:
        return {"ok": False, "failures": ["app failed to start: " + started["error"]],
                "controls_clicked": 0}
    try:
        url = started["base_url"] + "/" + str(app_cfg.get("url", "/")).lstrip("/")
        ignore = list((cfg.get("ui") or {}).get("crawl_ignore") or [])
        try:
            res = crawl(url, ignore)
        except Exception as e:  # noqa: BLE001
            res = {"ok": False, "failures": [f"crawler error: {e}"], "controls_clicked": 0}
        res["url"] = url
        return res
    finally:
        app_runner.stop(ws)


if __name__ == "__main__":
    out = run(os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "."))
    slim = {k: v for k, v in out.items() if k != "results"}
    print(json.dumps(slim, indent=2))
    raise SystemExit(0 if out["ok"] else 1)
