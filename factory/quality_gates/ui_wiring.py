"""Static UI wiring check (stdlib only).

Catches the class of bug that escaped in proj_79c4fdb7a0: a button that is
looked up in JavaScript but never wired to a handler, so clicking it does
nothing.

Errors (fail the gate):
  E1  an interactive element is looked up into a variable that is never used
      again   e.g. const ackBtn = document.getElementById('ack-btn');  // unused
  E2  an interactive element with an id is never referenced by any script and
      has no inline on* handler (and is not a submit button of a wired form)
  E3  a script looks up an id that exists in no HTML file and is never
      created dynamically (the lookup returns null -> runtime TypeError)
  E4  JSX/TSX: onClick={name} where `name` is not defined or imported in the file

Warnings (reported, do not fail): non-interactive lookups that are never used.
"""

from __future__ import annotations

import os
import re
import sys
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "logs", "dist", "build",
             "tests", "test", "e2e", ".pytest_cache", ".factory", "coverage"}

_LOOKUP_VAR = re.compile(
    r"(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:document|window\.document)\s*\.\s*"
    r"(getElementById|querySelector)\s*\(\s*(['\"`])([^'\"`]+)\3\s*\)")
_LOOKUP_ANY = re.compile(
    r"\.\s*(getElementById|querySelector|querySelectorAll)\s*\(\s*(['\"`])([^'\"`]+)\2\s*\)")
_DYNAMIC_ID = re.compile(r"""(?:\.id\s*=\s*|id\s*=\s*\\?["'`]|['"]id['"]\s*,\s*)['"`]?([\w\-]+)""")
_JSX_HANDLER = re.compile(r"\bon[A-Z]\w*\s*=\s*\{\s*([A-Za-z_$][\w$]*)\s*\}")


class _HTMLCollector(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.elements: List[Dict[str, Any]] = []
        self.scripts: List[str] = []
        self._in_script = False
        self._script_buf: List[str] = []
        self._form_stack: List[Optional[str]] = []

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "script":
            self._in_script = not a.get("src")
            self._script_buf = []
        if tag == "form":
            self._form_stack.append(a.get("id"))
        self.elements.append({"tag": tag, "attrs": a, "line": self.getpos()[0],
                              "form": self._form_stack[-1] if self._form_stack else None,
                              "in_form": bool(self._form_stack)})

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag == "form" and self._form_stack:
            self._form_stack.pop()

    def handle_endtag(self, tag):
        if tag == "script" and self._in_script:
            self.scripts.append("".join(self._script_buf))
            self._in_script = False
        if tag == "form" and self._form_stack:
            self._form_stack.pop()

    def handle_data(self, data):
        if self._in_script:
            self._script_buf.append(data)


def _is_interactive(el: Dict[str, Any]) -> bool:
    tag, a = el["tag"], el["attrs"]
    if tag == "button":
        return True
    if tag == "input" and a.get("type", "text").lower() in ("button", "submit", "reset", "image"):
        return True
    if tag == "a":
        href = a.get("href", "")
        return href == "" or href.startswith("#") or href.lower().startswith("javascript:")
    return a.get("role", "").lower() == "button"


def _is_submit(el: Dict[str, Any]) -> bool:
    tag, a = el["tag"], el["attrs"]
    t = a.get("type", "").lower()
    return (tag == "button" and t in ("", "submit")) or (tag == "input" and t in ("submit", "image"))


def _has_inline_handler(el: Dict[str, Any]) -> bool:
    return any(k.startswith("on") and v.strip() for k, v in el["attrs"].items())


def _walk(root: str):
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS and not x.startswith(".")]
        for fn in files:
            yield os.path.join(d, fn)


def _strip_comments(js: str) -> str:
    js = re.sub(r"/\*[\s\S]*?\*/", " ", js)
    return re.sub(r"(^|[^:\\'\"])//[^\n]*", r"\1", js)


def _selector_id(sel: str, method: str) -> Optional[str]:
    if method == "getElementById":
        return sel.strip()
    m = re.fullmatch(r"\s*#([\w\-]+)\s*", sel)
    return m.group(1) if m else None


def check(root: str) -> Dict[str, Any]:
    html_files, js_files, jsx_files = [], [], []
    for p in _walk(root):
        low = p.lower()
        if low.endswith((".html", ".htm")):
            html_files.append(p)
        elif low.endswith((".js", ".mjs")) and not low.endswith(".min.js"):
            js_files.append(p)
        elif low.endswith((".jsx", ".tsx")):
            jsx_files.append(p)

    errors: List[str] = []
    warnings: List[str] = []
    elements: List[Dict[str, Any]] = []
    scripts: Dict[str, str] = {}

    for hp in html_files:
        c = _HTMLCollector()
        try:
            c.feed(open(hp, encoding="utf-8", errors="replace").read())
        except Exception as e:  # noqa: BLE001
            warnings.append(f"{os.path.relpath(hp, root)}: could not parse HTML ({e})")
            continue
        for el in c.elements:
            el["file"] = os.path.relpath(hp, root)
            elements.append(el)
        for i, s in enumerate(c.scripts):
            if s.strip():
                scripts[f"{os.path.relpath(hp, root)}<inline script {i + 1}>"] = _strip_comments(s)
    for jp in js_files + jsx_files:
        scripts[os.path.relpath(jp, root)] = _strip_comments(
            open(jp, encoding="utf-8", errors="replace").read())

    all_js = "\n".join(scripts.values())
    html_ids = {el["attrs"]["id"]: el for el in elements if el["attrs"].get("id")}
    dynamic_ids = set(_DYNAMIC_ID.findall(all_js))

    # E1: looked-up variable never used again.
    for name, js in scripts.items():
        for m in _LOOKUP_VAR.finditer(js):
            var, method, sel = m.group(1), m.group(2), m.group(4)
            eid = _selector_id(sel, method)
            uses = len(re.findall(rf"(?<![\w$.]){re.escape(var)}(?![\w$])", all_js)) - 1
            if uses > 0:
                continue
            el = html_ids.get(eid) if eid else None
            target = f"#{eid}" if eid else sel
            if el is not None and _is_interactive(el) and not _has_inline_handler(el):
                errors.append(
                    f"E1 {name}: '{var}' holds interactive element {target} "
                    f"({el['file']}:{el['line']} <{el['tag']}>) but is never used - "
                    f"no event listener is attached, so clicking it does nothing")
            else:
                warnings.append(f"W1 {name}: '{var}' ({target}) is looked up but never used")

    # Ids referenced anywhere in scripts (string literal or #selector).
    def referenced(eid: str) -> bool:
        return bool(re.search(rf"""['"`]#?{re.escape(eid)}['"`\s\]\.:]""", all_js) or
                    re.search(rf"#{re.escape(eid)}\b", all_js))

    wired_forms = {el["attrs"]["id"] for el in elements
                   if el["tag"] == "form" and el["attrs"].get("id")
                   and (referenced(el["attrs"]["id"]) or _has_inline_handler(el))}
    any_form_listener = bool(re.search(r"""addEventListener\(\s*['"]submit['"]""", all_js))

    # E2: interactive element never referenced.
    for el in elements:
        eid = el["attrs"].get("id")
        if not eid or not _is_interactive(el) or _has_inline_handler(el):
            continue
        if referenced(eid):
            continue
        if _is_submit(el) and el["in_form"] and (el["form"] in wired_forms or
                                                  (el["form"] is None and any_form_listener)):
            continue
        errors.append(f"E2 {el['file']}:{el['line']}: interactive <{el['tag']} id=\"{eid}\"> is "
                      f"never referenced by any script and has no inline handler")

    # E3: script looks up an id that does not exist.
    if html_files:
        for name, js in scripts.items():
            for m in _LOOKUP_ANY.finditer(js):
                eid = _selector_id(m.group(3), m.group(1))
                if eid and eid not in html_ids and eid not in dynamic_ids:
                    errors.append(f"E3 {name}: looks up #{eid}, which no HTML file defines "
                                  f"(lookup returns null at runtime)")

    # E4: JSX handlers that are not defined.
    for jp in jsx_files:
        src = scripts[os.path.relpath(jp, root)]
        for m in _JSX_HANDLER.finditer(src):
            fn = m.group(1)
            if fn in ("undefined", "null"):
                errors.append(f"E4 {os.path.relpath(jp, root)}: handler bound to {fn}")
                continue
            defined = re.search(
                rf"(function\s+{re.escape(fn)}\b|(const|let|var)\s+{re.escape(fn)}\b|"
                rf"import[^;]*\b{re.escape(fn)}\b|\b{re.escape(fn)}\s*\(|[{{,]\s*{re.escape(fn)}\s*[,}}])",
                src)
            if not defined:
                errors.append(f"E4 {os.path.relpath(jp, root)}: onX={{{fn}}} but '{fn}' is not "
                              f"defined or imported")

    interactive = [el for el in elements if _is_interactive(el)]
    return {
        "ok": not errors,
        "errors": sorted(set(errors)),
        "warnings": sorted(set(warnings)),
        "checked": {"html_files": len(html_files), "script_files": len(scripts),
                    "interactive_elements": len(interactive)},
    }


if __name__ == "__main__":
    import json
    res = check(sys.argv[1] if len(sys.argv) > 1 else ".")
    print(json.dumps(res, indent=2))
    raise SystemExit(0 if res["ok"] else 1)
