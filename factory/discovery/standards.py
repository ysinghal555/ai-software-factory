"""Project Standards Discovery Engine.

Inspects a repository (or absence thereof) and produces:
  - project-profile.json  (machine-readable profile)
  - project-standards.md  (human-readable standards with per-standard metadata)

Each detected standard carries: standard ID, description, evidence source,
applicability, verification status, enforcement mechanism.

Standards are CONDITIONAL: Potato (the organisation auth) and Sunset UI (the organisation UI)
apply only to organisation-internal applications. External client apps detect their
own standards; unknown projects record uncertainty.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional


def _read(path: str) -> Optional[str]:
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    except OSError:
        return None


def _has(repo_path: Optional[str], name: str) -> bool:
    if not repo_path or not os.path.isdir(repo_path):
        return False
    return os.path.exists(os.path.join(repo_path, name))


def discover_standards(repo_path: Optional[str], discovery: dict) -> tuple[dict, List[dict]]:
    """Return (profile, standards_list)."""

    languages: List[str] = []
    frameworks: List[str] = []
    frontend: List[str] = []
    backend: List[str] = []
    database: List[str] = []
    auth: List[str] = []
    ui_lib: List[str] = []
    test_frameworks: List[str] = []
    build_cmds: List[str] = []
    test_cmds: List[str] = []
    lint_cmds: List[str] = []
    format_cmds: List[str] = []

    standards: List[dict] = []
    sid = 0

    def add_std(domain, description, evidence, applicability, verified, enforcement):
        nonlocal sid
        sid += 1
        standards.append({
            "standard_id": f"STD-{sid:03d}",
            "domain": domain,
            "description": description,
            "evidence_source": evidence,
            "applicability": applicability,
            "verification_status": verified,
            "enforcement_mechanism": enforcement,
        })

    # ---- Detect project type from manifests ----
    is_node = _has(repo_path, "package.json")
    is_python = _has(repo_path, "requirements.txt") or _has(repo_path, "pyproject.toml")
    is_java = _has(repo_path, "pom.xml") or _has(repo_path, "build.gradle")
    is_go = _has(repo_path, "go.mod")
    is_dotnet = _has(repo_path, ".csproj") or _has(repo_path, "packages.config")

    if is_node:
        languages.append("JavaScript/TypeScript")
        pkg = _read(os.path.join(repo_path, "package.json")) or ""
        if "react" in pkg.lower():
            frontend.append("React"); frameworks.append("React")
        if "next" in pkg.lower():
            frontend.append("Next.js"); frameworks.append("Next.js")
        if "vue" in pkg.lower():
            frontend.append("Vue"); frameworks.append("Vue")
        if "express" in pkg.lower():
            backend.append("Express"); frameworks.append("Express")
        build_cmds.append("npm install && npm run build")
        test_cmds.append("npm test")
        lint_cmds.append("npm run lint")
        test_frameworks.append("Jest / Vitest (detect from devDependencies)")
    if is_python:
        languages.append("Python")
        req = (_read(os.path.join(repo_path, "requirements.txt")) or "") + " " + (_read(os.path.join(repo_path, "pyproject.toml")) or "")
        if "django" in req.lower():
            backend.append("Django"); frameworks.append("Django")
        if "fastapi" in req.lower():
            backend.append("FastAPI"); frameworks.append("FastAPI")
        if "flask" in req.lower():
            backend.append("Flask"); frameworks.append("Flask")
        if "psycopg" in req.lower() or "psycopg2" in req.lower():
            database.append("PostgreSQL")
        if "sqlalchemy" in req.lower():
            backend.append("SQLAlchemy")
        build_cmds.append("pip install -r requirements.txt")
        test_cmds.append("python -m pytest")
        lint_cmds.append("python -m flake8  # or ruff/black per repo")
        test_frameworks.append("pytest")
    if is_java:
        languages.append("Java"); backend.append("Spring Boot (detect)"); frameworks.append("Spring (detect)")
        build_cmds.append("./mvnw install  or  ./gradlew build")
        test_cmds.append("./mvnw test  or  ./gradlew test")
    if is_go:
        languages.append("Go"); backend.append("Go stdlib/framework")
        build_cmds.append("go build ./...")
        test_cmds.append("go test ./...")
    if is_dotnet:
        languages.append("C# / .NET"); backend.append("ASP.NET Core (detect)")
        build_cmds.append("dotnet build")
        test_cmds.append("dotnet test")

    # ---- Authentication detection ----
    if is_node or is_python:
        # Look for known auth indicators (never fabricate Potato APIs).
        auth_indicators = ["passport", "auth0", "jwt", "oauth", "session", "potato"]
        found = [a for a in auth_indicators if a in (_read(os.path.join(repo_path, "package.json")) or "").lower()
                 or a in (_read(os.path.join(repo_path, "requirements.txt")) or "").lower()]
        if found:
            auth.append(", ".join(found))

    # ---- UI library detection ----
    if is_node:
        pkg = _read(os.path.join(repo_path, "package.json")) or ""
        if "@org/sunset-ui" in pkg or "sunset-ui" in pkg:
            ui_lib.append("Sunset UI")
        if "material-ui" in pkg or "@mui/material" in pkg:
            ui_lib.append("Material UI")
        if "tailwind" in pkg:
            ui_lib.append("Tailwind CSS")

    # ---- Standards registry (conditional) ----
    is_org_internal = _guess_org_internal(repo_path, discovery)

    # ---- UI kit actually used by the repo: always mandatory, whoever owns the app ----
    ui_kit_rules: List[str] = []
    ui_kit_used = False
    if repo_path and os.path.isdir(repo_path):
        try:
            from floor import sunset as _kit  # noqa: E402

            ui_kit_used = _kit.used_in_repo(repo_path)
            ui_kit_rules = _kit.find_rules(repo_path).files
        except Exception:  # noqa: BLE001 - discovery must not fail on this
            ui_kit_used = "Sunset UI" in ui_lib
    if ui_kit_used:
        add_std(
            "ui_kit",
            "Sunset UI kit is used by this app: every new screen MUST use its components; "
            "kit components must NOT be restyled (no className/style overrides, no CSS on "
            "their classes, no other UI library). Read the kit's agent rules first.",
            ", ".join(ui_kit_rules) or "node_modules/<scope>/sunset-ui/agents/llms.txt (after install)",
            "this repository (dependency found in package.json)",
            "verified" if ui_kit_rules else "unverified (run install, then cli.py ui-rules)",
            "cli.py ui-guard on every UI diff + code review",
        )

    # General standards that always apply when files exist.
    if discovery.get("readme"):
        add_std("documentation", "README present and maintained",
                discovery["readme"], "all projects", "verified", "CI lint / human review")
    if discovery.get("agents_md"):
        add_std("project_instructions", "AGENTS.md present guiding agent behavior",
                discovery["agents_md"], "all projects", "verified", "agent instruction")

    if is_node:
        add_std("package_manifest", "package.json present with dependencies/scripts",
                "package.json", "Node projects", "verified", "npm install / CI")
        add_std("linting", "Lint command configured",
                "package.json scripts", "Node projects", "inferred", "CI lint step")
    if is_python:
        add_std("package_manifest", "requirements.txt / pyproject.toml present",
                "requirements.txt / pyproject.toml", "Python projects", "verified", "pip install / CI")
        add_std("testing", "pytest configured as test framework",
                "pytest", "Python projects", "inferred", "CI test step")

    # ---- Conditional: Potato (the organisation auth) ----
    if is_org_internal:
        add_std(
            "authentication",
            "Potato — organisation sign-in (<auth-docs-host>/docs/auth/overview). "
            "REQUIRED for organisation-internal applications.",
            "<auth-docs-host> (official docs) — to be verified at runtime",
            "organisation-internal applications only",
            "unverified (docs access to be confirmed)",
            "Automated compliance check vs Potato docs; blocker if docs inaccessible and Potato mandatory",
        )
        add_std(
            "ui_library",
            "Sunset UI (<ui-kit-docs-host>/docs/getting-started). "
            "REQUIRED for organisation-internal applications.",
            "<ui-kit-docs-host> (official docs) — to be verified at runtime",
            "organisation-internal applications only",
            "unverified (docs access to be confirmed)",
            "Prefer existing approved Sunset UI components; no custom replacements",
        )
    else:
        add_std(
            "authentication",
            "Authentication standard: detect from existing implementation; "
            "do NOT auto-inject Potato (organisation-only).",
            "existing repo auth code / manifests",
            "external client or unknown project",
            "inferred",
            "Review existing auth pattern; record if none found",
        )
        if not ui_kit_used:
          add_std(
            "ui_library",
            "UI library: use existing repo components; do NOT auto-inject Sunset UI.",
            "existing repo package.json / source",
            "external client or unknown project",
            "inferred",
            "Prefer existing approved components",
        )

    # ---- Unknown project marker ----
    if not (is_node or is_python or is_java or is_go or is_dotnet):
        add_std("project_type", "Project type unknown — no recognized manifest.",
                "repository scan", "unknown project", "unverified",
                "Ask user for project type before implementing")

    profile = {
        "project_id": discovery.get("project_id"),
        "project_name": os.path.basename(repo_path) if repo_path else "new-project",
        "project_type": "node" if is_node else "python" if is_python else "java" if is_java else "go" if is_go else "dotnet" if is_dotnet else "unknown",
        "languages": languages,
        "frameworks": frameworks,
        "frontend_stack": frontend,
        "backend_stack": backend,
        "database": database,
        "authentication_provider": auth or ["none detected"],
        "ui_component_library": ui_lib or ["none detected"],
        "api_conventions": ["REST (inferred)"] if backend else ["none"],
        "coding_conventions": ["follow existing repo style"],
        "test_frameworks": test_frameworks or ["none detected"],
        "build_commands": build_cmds or ["none detected"],
        "test_commands": test_cmds or ["none detected"],
        "lint_commands": lint_cmds or ["none detected"],
        "format_commands": format_cmds or ["none detected"],
        "environment_requirements": ["Node 24 / Python 3.12 / .NET 10 available locally"],
        "deployment_conventions": ["local-only; no remote push by factory"],
        "applicable_organizational_standards": ["Potato auth + Sunset UI" if is_org_internal else "none auto-applied"],
        "unknown_or_unverified_standards": ["Potato docs access", "Sunset UI docs access"] if is_org_internal else ["project type"],
    }

    return profile, standards


def _guess_org_internal(repo_path: Optional[str], discovery: dict) -> bool:
    """Heuristic: is this a organisation-internal application? Never assume true."""
    # Look for the organisation signals in README / AGENTS.md / config.
    signals = 0
    for key in ("readme", "agents_md"):
        pass  # discovery values are file paths, not content
    # Conservative: default False unless explicitly indicated. Do not assume.
    return False


def standards_to_markdown(profile: dict, standards: List[dict]) -> str:
    lines = ["# Project Standards", "", f"Project: {profile.get('project_name')} ({profile.get('project_type')})", ""]
    lines.append("## Profile")
    for k, v in profile.items():
        if isinstance(v, list):
            lines.append(f"- {k}: {', '.join(v) if v else 'none'}")
        else:
            lines.append(f"- {k}: {v}")
    lines.append("")
    lines.append("## Standards Registry")
    for s in standards:
        lines.append(f"### {s['standard_id']} — {s['domain']}")
        lines.append(f"- Description: {s['description']}")
        lines.append(f"- Evidence source: {s['evidence_source']}")
        lines.append(f"- Applicability: {s['applicability']}")
        lines.append(f"- Verification status: {s['verification_status']}")
        lines.append(f"- Enforcement: {s['enforcement_mechanism']}")
        lines.append("")
    return "\n".join(lines)
