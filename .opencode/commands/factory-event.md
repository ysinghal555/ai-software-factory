# /factory-event

Event run: deliver a feature (backend + frontend) on an existing repo, fully on your own,
committing and pushing to `main`, reporting to the progress board throughout.

Usage: /factory-event <path to problem statement file>

All settings come from `.env` (FACTORY_* keys). Run every `cli.py` command from the factory
root as `python factory/core/cli.py <command>`. The repo you work on is `FACTORY_TARGET_REPO`
(printed by `setup`). Nobody else writes code, edits files or commits after the start:
**you** do all of it, through subagents and these commands.

## Hard rules

1. Report as you go. Before every stage: `board stage <stage> --now "<what you do>"`.
   Stages, in this order: setup, discovery, analysis, architecture, planning,
   implementation, review, qa, validation, ship, issues. (`now` is shown on the big screen:
   one short line.) A heartbeat process reports every minute on its own.
2. Commit only through `commit` / `ship` (they use the factory's git identity). Never use
   your own `git commit` / `git push`. Never force-push.
3. Every existing test must keep passing. `checks` compares against the baseline taken in
   setup; a task is done only when `checks` exits 0 (no NEW failures).
4. The app uses the Sunset UI kit. Before any screen: run `ui-rules` and read the files it
   prints (package-root llms.txt, agents/rules.md, setup.md, global.md, icons.md) and the
   agents/components/<name>.md doc of every component you use. Build screens only from kit
   components inside `<SunsetProvider theme="light">`, importing `<scope>/sunset-ui/styles.css`
   and `base.css` once (never `themes/`). Components are sealed: no className, style, asChild
   or render on them (only HoverCardTrigger, ContextMenuTrigger, InputGroupButton take
   asChild); no CSS on their internals; never set --sunset-* / --sn-* variables; no other UI
   kit or icon set (icons = Phosphor). Dialog for create/edit forms, Sheet for row detail and
   filters. Layout with Page/PageHeader/Section/Grid/Stack or your own wrapper elements.
   `ui-guard` (policy + the kit's ESLint rules when configured) must exit 0 before a UI
   task is committed.
   The kit is already a dependency and comes from a private registry. Never add or
   install packages to "fix" it, and never install the unscoped public `sunset-ui`
   (an unrelated library). If install fails with 401/403/404 for the kit:
   `board status blocked --now "UI kit registry token missing"`, `stuck`, and wait.
5. Unclear spec: `ask "<question>" --default "<your pick>" --why "<why it matters>"`
   (waits for a human, else uses your default and records it). Small calls you make
   yourself: `decide "<topic>" "<decision>" --why "<why>"`. Never guess silently.
6. Stuck (tool broke, no progress after 3 tries): `board status blocked --now "<why>"`,
   `stuck "<what and what you tried>"`, then try another approach.
7. Never print or write tokens/keys.

## Steps

1. **setup** - `setup`. Read its output: commands, baseline failures, UI kit rule files.
   If it fails, `board status blocked`, `stuck`, fix the cause if you can, run it again.
2. **discovery** - Read the problem file. Inspect the repo (README, AGENTS.md, package.json
   scripts, api/ and web/ apps, DB schema + migrations, routes, existing screens, tests).
   Run `ui-rules` and read the rule files. Write notes for the subagents.
3. **analysis** - Business analyst subagent: requirements with acceptance criteria a person
   could check by clicking through the app; backend (schema, migration, API, validation,
   auth, errors) AND frontend (screens, loading/empty/error states, form validation).
   Unclear points -> `ask` / `decide`.
4. **architecture** - Solution architect subagent: simplest design that follows the repo's
   patterns.
5. **planning** - 2-8 small ordered tasks (DB + migration, API + API tests, web screens +
   component tests, README). Then `board progress 0/<N>`.
6. **implementation** - for each task, in order:
   a. `board stage implementation --now "<task id> <title>"`.
   b. Delegate to backend-engineer / frontend-engineer with: requirement, task, repo notes,
      the UI kit rule file paths (UI tasks), and "add tests; keep existing tests passing;
      do not commit".
   c. `checks --task <id>`. New failures -> send the output back to the engineer; max 3 tries.
   d. UI tasks: `ui-guard` must be clean.
   e. **review** - `board stage review --now "Reviewing <id>"`. Code-reviewer subagent
      (did not write the code) reviews `git diff` vs task + acceptance criteria + UI kit
      rules: ACCEPT / REJECT / REWORK. Not ACCEPT -> back to b (max 3 tries).
   f. ACCEPT -> `commit "feat: <title> (<id>)"`, then `board progress <done>/<N>`.
   g. Still failing after 3 tries -> `revert`, `stuck "<id>: <why>"`, `decide`, move on.
7. **qa** - QA engineer subagent: run the app, click through every acceptance criterion
   (`browser --paths "/,/<new page>"` screenshots), add missing tests. Fix via engineers,
   re-run `checks`, review, `commit`.
8. **validation** - Independent validator compares the result to the problem statement.
   Gaps -> back to implementation.
9. **ship** - Update README.md for the feature (via an engineer, then `commit`).
   Then `ship "chore(factory): trail and FACTORY.md"`. It runs final checks, a fresh-clone
   check, writes FACTORY.md, copies logs/prompts to factory-logs/, commits and pushes.
   If push fails: `board status blocked`, fix (e.g. rebase conflict), run `ship` again.
10. **done** - `board done "<feature> shipped, <passed>/<total> tests passing"`.
    This is compulsory. Send it once the feature is pushed.
11. **issues** - Loop until stopped: `board stage issues --now "Watching for new issues"`,
    `issues`. For each new issue: steps 3-9 for that issue (commit messages end with
    "Closes #N"), `issues --mark N`, then `board done "<issue> shipped"` again.
    No new issues: wait about 60 seconds (`python -c "import time; time.sleep(60)"`) and check again.
