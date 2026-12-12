"""UI kit (Sunset) support, matched to the real package layout.

Package <scope>/sunset-ui (private registry, scope + registry in .env, token in ~/.npmrc):
  llms.txt, llms-full.txt          package root: rules summary + full docs
  agents/rules.md, agents/setup.md rules, styling policy, provider, layout, lint rules
  agents/components/<name>.md      one file per component
  eslint (export "./eslint")       the kit's own lint rules (sunset/no-seal-bypass, ...)
Rules: components are sealed (no className, style, asChild, render), everything inside
SunsetProvider, never set --sunset-* / --sn-* variables, no theme imports, no other UI kit.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

PACKAGE_DIR = "sunset-ui"
ROOT_RULES = ("llms.txt", "llms-full.txt")
AGENT_RULES = ("rules.md", "setup.md", "global.md", "icons.md")
SKIP = {".git", "dist", "build", "coverage", "factory-logs"}

# Components that accept className/style/asChild for structural reasons (rules.md)
EXCEPTIONS = {"HoverCardTrigger", "ContextMenuTrigger", "InputGroupButton"}
SEALED_PROPS = re.compile(r"\b(className|style|render)\s*=|\basChild\b")
FOREIGN_UI = re.compile(
    r"""from\s+['"](@mui/|@chakra-ui/|antd|@mantine/|react-bootstrap|@headlessui/|"""
    r"""@radix-ui/|semantic-ui-react|primereact|@nextui-org/|lucide-react|react-icons|"""
    r"""@heroicons/|@tabler/icons|[^'"]*components/ui/)""")
# Unscoped public "sunset-ui" is an unrelated old Vue library
WRONG_PACKAGE = re.compile(r"""['"]sunset-ui['"]\s*:""")
TOKEN_OVERRIDE = re.compile(r"--(sunset|sn)-[\w-]+\s*:")
THEME_IMPORT = re.compile(r"""sunset-ui/themes/""")
KIT_INTERNALS = re.compile(r"""(\[data-slot|\.sunset[-_]|\[class\*=['"]?sunset)""", re.I)


@dataclass
class Rules:
    files: list[str] = field(default_factory=list)
    components: list[str] = field(default_factory=list)
    package_dir: str = ""
    package_name: str = ""

    @property
    def found(self) -> bool:
        return bool(self.files)

    def component_doc(self, name: str) -> str:
        """agents/components/<kebab-name>.md for a component, if shipped."""
        kebab = re.sub(r"(?<!^)(?=[A-Z])", "-", name).lower()
        path = os.path.join(self.package_dir, "agents", "components", f"{kebab}.md")
        return path if os.path.isfile(path) else ""


def _package_dirs(repo: str, max_depth: int = 6) -> list[str]:
    hits: list[str] = []
    for root, dirs, _files in os.walk(repo):
        if root[len(repo):].count(os.sep) > max_depth:
            dirs[:] = []
            continue
        if os.path.basename(root) == "node_modules":
            for scope in dirs:
                cand = os.path.join(root, scope, PACKAGE_DIR)
                if scope.startswith("@") and os.path.isdir(cand):
                    hits.append(cand)
            dirs[:] = []
            continue
        dirs[:] = [d for d in dirs if d not in SKIP]
    return sorted(hits, key=len)


def _components_from(pkg: str) -> list[str]:
    """PascalCase names from agents/components/*.md (e.g. alert-dialog.md -> AlertDialog)."""
    comp_dir = os.path.join(pkg, "agents", "components")
    if not os.path.isdir(comp_dir):
        return []
    names = []
    for f in os.listdir(comp_dir):
        if f.endswith(".md"):
            names.append("".join(p.capitalize() for p in f[:-3].split("-")))
    return sorted(names)


def find_rules(repo: str) -> Rules:
    for pkg in _package_dirs(repo):
        files = [os.path.join(pkg, f) for f in ROOT_RULES if os.path.isfile(os.path.join(pkg, f))]
        files += [os.path.join(pkg, "agents", f) for f in AGENT_RULES
                  if os.path.isfile(os.path.join(pkg, "agents", f))]
        # older layout: llms files under agents/
        files += [os.path.join(pkg, "agents", f) for f in ROOT_RULES
                  if os.path.isfile(os.path.join(pkg, "agents", f))]
        if files:
            return Rules(files, _components_from(pkg), pkg,
                         f"{os.path.basename(os.path.dirname(pkg))}/{PACKAGE_DIR}")
    return Rules()


def used_in_repo(repo: str) -> bool:
    for root, dirs, files in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in SKIP and d != "node_modules"]
        if "package.json" in files:
            try:
                with open(os.path.join(root, "package.json"), encoding="utf-8") as fh:
                    if f"/{PACKAGE_DIR}" in fh.read():
                        return True
            except OSError:
                continue
    return False


def guard_diff(diff: str, rules: Rules) -> list[str]:
    """Added lines must follow the kit's styling policy."""
    problems: list[str] = []
    kit = set(rules.components) - EXCEPTIONS
    current = ""
    for line in diff.splitlines():
        if line.startswith("+++ "):
            current = line[6:] if line.startswith("+++ b/") else line[4:]
            continue
        if not line.startswith("+") or line.startswith("+++"):
            continue
        added = line[1:]
        where = f"{current}: {added.strip()[:120]}"
        if current.endswith("package.json") and WRONG_PACKAGE.search(added):
            problems.append(f"Unscoped public 'sunset-ui' added (unrelated package; the kit is "
                            f"the scoped one from the private registry) - {where}")
        if FOREIGN_UI.search(added):
            problems.append(f"Other UI kit / icon set / copied component source - {where}")
        if TOKEN_OVERRIDE.search(added):
            problems.append(f"Sets a --sunset-* / --sn-* variable (never override tokens) - {where}")
        if THEME_IMPORT.search(added):
            problems.append(f"Imports a theme file (styles.css already includes it) - {where}")
        if current.endswith((".css", ".scss", ".less")) and KIT_INTERNALS.search(added):
            problems.append(f"CSS targets the kit's internals - {where}")
        for m in re.finditer(r"<([A-Z][A-Za-z0-9]*)\b([^>]*)", added):
            name, attrs = m.group(1), m.group(2)
            if name in kit and SEALED_PROPS.search(attrs):
                problems.append(f"<{name}> is sealed: no className/style/asChild/render - {where}")
    return problems


def prompt_block(rules: Rules) -> str:
    """Short rule text for agents."""
    where = "\n".join(f"  - {f}" for f in rules.files) or \
        "  - node_modules/<scope>/sunset-ui/llms.txt (after install)"
    return ("Read before writing any screen:\n" + where +
            "\n  - per component: agents/components/<name>.md in the same package\n"
            "Rules: sealed components (no className/style/asChild/render), everything inside "
            "SunsetProvider, styles via import of styles.css + base.css only, layout with "
            "Page/PageHeader/Section/Grid/GridItem/Stack or your own wrapper element, never set "
            "--sunset-*/--sn-* variables, no other UI kit or icon set, Dialog for create/edit "
            "forms, Sheet for row detail/filters.")
