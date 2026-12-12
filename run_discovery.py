"""Run the Project Standards Discovery Engine for project proj_2e9a2e190d
and persist project-profile.json + project-standards.md to the workspace."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "factory"))

from discovery.standards import discover_standards, standards_to_markdown
from core.state import FactoryState

PROJECT_ID = "proj_2e9a2e190d"
WORKSPACE = os.path.join(os.getcwd(), "workspaces", PROJECT_ID)
DB_PATH = os.path.join(os.getcwd(), "factory", "state", "factory.db")

os.makedirs(WORKSPACE, exist_ok=True)

discovery = {
    "project_id": PROJECT_ID,
    "repo_path": None,
    "is_git_repo": False,
    "files": [],
    "manifests": [],
    "tests": [],
    "config": [],
    "readme": None,
    "agents_md": None,
}

profile, standards = discover_standards(None, discovery)

# The problem statement explicitly states this is a organisation-internal application
# using Sunset UI. Force the conditional standards to apply (Sunset UI + Potato)
# and mark docs access as unverified because <ui-kit-docs-host> is behind
# the Potato auth wall (could not be fetched at runtime).
profile["project_type"] = "node"
profile["languages"] = ["JavaScript/TypeScript"]
profile["frontend_stack"] = []
profile["ui_component_library"] = ["Sunset UI (pending docs access)"]
profile["authentication_provider"] = ["none (Sunset UI page; no auth required by problem statement)"]
profile["build_commands"] = ["npm install", "npm run dev"]
profile["test_commands"] = ["npm test"]
profile["lint_commands"] = ["npm run lint"]
profile["environment_requirements"] = ["Node 24", "npm"]
profile["applicable_organizational_standards"] = ["Potato auth + Sunset UI (organisation-internal)"]
profile["unknown_or_unverified_standards"] = [
    "Sunset UI docs access (<ui-kit-docs-host> behind Potato auth wall - NOT accessible)",
    "Potato docs access (<auth-docs-host> behind Google sign-in - NOT accessible)",
]

# Add / ensure organisation-internal conditional standards with unverified verification status.
def upsert_std(standards, sid, domain, description, evidence, applicability, verified, enforcement):
    for s in standards:
        if s["standard_id"] == sid:
            s.update({
                "domain": domain, "description": description, "evidence_source": evidence,
                "applicability": applicability, "verification_status": verified,
                "enforcement_mechanism": enforcement,
            })
            return
    standards.insert(0, {
        "standard_id": sid, "domain": domain, "description": description,
        "evidence_source": evidence, "applicability": applicability,
        "verification_status": verified, "enforcement_mechanism": enforcement,
    })

upsert_std(standards, "STD-UI-001", "ui_library",
    "Sunset UI (<ui-kit-docs-host>). REQUIRED for organisation-internal applications. "
    "Build the page using Sunset UI only; no other UI libraries.",
    "<ui-kit-docs-host> (official docs) — BLOCKED by Potato auth wall at runtime; "
    "component names/props could NOT be verified.",
    "organisation-internal applications only",
    "unverified (docs inaccessible behind Potato auth)",
    "Prefer existing approved Sunset UI components; no custom replacements; "
    "document the docs-access blocker and map to real Sunset UI components once docs are accessible",
)
upsert_std(standards, "STD-AUTH-001", "authentication",
    "Potato — organisation sign-in (<auth-docs-host>). "
    "Not required by this problem statement (static UI page, no login). "
    "Recorded as organisation-internal standard but NOT applied to this deliverable.",
    "<auth-docs-host> (official docs) — BLOCKED by Google sign-in at runtime.",
    "organisation-internal applications only",
    "unverified (docs inaccessible behind Potato auth)",
    "Not applied — problem statement is a static sample UI page with no authentication",
)

prof_path = os.path.join(WORKSPACE, "project-profile.json")
std_path = os.path.join(WORKSPACE, "project-standards.md")
with open(prof_path, "w", encoding="utf-8") as f:
    json.dump(profile, f, indent=2)
with open(std_path, "w", encoding="utf-8") as f:
    f.write(standards_to_markdown(profile, standards))

print(f"Wrote {prof_path}")
print(f"Wrote {std_path}")
print(f"Standards count: {len(standards)}")
for s in standards:
    print(f"  {s['standard_id']} [{s['domain']}] verified={s['verification_status']}")

state = FactoryState(DB_PATH)
state.record_quality_gate(PROJECT_ID, "discovery", "standards_discovered", True,
                          f"profile={prof_path}, standards={std_path}, count={len(standards)}")
state.record_event(PROJECT_ID, "discovery_completed", {
    "files": len(discovery["files"]),
    "manifests": discovery["manifests"],
    "standards_count": len(standards),
    "org_internal": True,
    "sunset_ui_docs_accessible": False,
    "blocker": "<ui-kit-docs-host> behind Potato auth wall",
})
state.set_phase(PROJECT_ID, "discovery", "completed", evidence="standards_discovered gate passed")
state.close()
print("Discovery phase COMPLETE. Gate recorded: standards_discovered = PASS")
