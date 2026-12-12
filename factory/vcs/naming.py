"""Project / repository naming.

The orchestrator proposes a meaningful name; this module validates it
deterministically. If the model fails 3 times, a keyword slug is derived from
the problem statement (never random).
"""

from __future__ import annotations

import re
from typing import List

NAME_RE = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
GENERIC = {"project", "app", "application", "test", "demo", "sample", "my-app", "my-project",
           "new-project", "software", "system", "tool", "service", "website", "repo", "code",
           "factory", "untitled", "example", "temp", "tmp", "foo", "bar"}
STOP = set("""a an the and or of to for in on with by from into that this these those can could
should would will be is are was were it its as at via which who whom whose what when where why
how all any each every some such than then there their they them we our you your i me my
create build make develop implement design system solution based using use user users able
capable provide providing offer offering application app platform tool software service
simple basic new also etc other others through other between within without about across
including include includes need needs needed want wants allow allows support supports""".split())


def validate_name(name: str) -> List[str]:
    errs = []
    if not name:
        return ["name is empty"]
    if len(name) < 3 or len(name) > 40:
        errs.append("name must be 3-40 characters")
    if not NAME_RE.match(name):
        errs.append("name must be lowercase words joined by single hyphens (a-z, 0-9), "
                    "starting with a letter, e.g. 'mindful-support-assistant'")
    if name in GENERIC:
        errs.append(f"'{name}' is too generic; describe what the product does")
    words = [w for w in name.split("-") if w]
    if len(words) < 2:
        errs.append("use 2-4 words that describe the product (e.g. 'invoice-scanner')")
    if len(words) > 5:
        errs.append("use at most 5 words")
    if re.search(r"(^|-)[0-9a-f]{6,}($|-)", name):
        errs.append("name looks random (hex id); use meaningful words")
    return errs


def fallback_slug(problem: str, max_words: int = 4) -> str:
    words = re.findall(r"[a-z][a-z0-9]+", problem.lower())
    picked: List[str] = []
    for w in words:
        if w in STOP or len(w) < 3 or w in picked:
            continue
        picked.append(w)
        if len(picked) == max_words:
            break
    while len(picked) < 2:
        picked.append("project" if "project" not in picked else "app")
    slug = "-".join(picked)[:40].strip("-")
    return slug


def with_suffix(name: str, n: int) -> str:
    suffix = f"-v{n}"
    return (name[: 40 - len(suffix)].rstrip("-")) + suffix
