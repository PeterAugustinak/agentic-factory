# CLAUDE.md — agentic-factory

Guidance for agents (and humans) working **on** the factory itself. This file must stay under 200 lines.

## Project overview

PAF (Personal Agentic Factory) is a set of Claude Code skills, agents, and hooks that take a feature
from idea to merge request. It is not an application — it is installed into a user's `~/.claude`
config by `scripts/install.sh`. Entry points: the skills in `skills/` — `/paf:init` (repository
readiness), the three main pipeline skills (`/paf:create-issue`, `/paf:implement-issue`,
`/paf:check-out`), and the helper skills `/paf:clean-up` (post-merge housekeeping),
`/paf:upgrade-issue-to-paf` (bring an existing issue up to PAF quality),
`/paf:create-epic` (draft and post an epic that lists the future issues),
`/paf:create-issues-from-epic` (create and attach every issue an epic lists),
`/paf:review` (review an MR/PR and post the findings) and
`/paf:report-paf-problem` (report a PAF bug or suggestion to the PAF repository) — the
specialist agents in `agents/`, and the
`PreToolUse` enforcement hook in `hooks/`.

## No guessing — verify everything

Contributing to this project — implementing the current issues or any future enhancement — **must not rely on guesses**. Every architecture decision and implementation choice MUST be verified against an actual source:

- Prefer official **Anthropic / Claude Code documentation** (code.claude.com/docs, docs.anthropic.com).
- Otherwise, a current **industry standard or established best practice**, cited explicitly.

If something is genuinely undocumented, say so and verify it empirically before deciding — never present a guess as a recommendation. Decisions captured in issues and in `docs/architecture.md` carry their source so they stay auditable; keep it that way.

## Documentation rule — WHAT vs WHY

- **WHAT** PAF does (steps and their order, output formats, commands, the hook's rules) lives only in the file that runs it — a `SKILL.md`, an agent file, the hook, a script — plus its human page: `docs/skills/<skill>.md`, `hooks/README.md`, `agents/README.md`, `docs/authoring/*.md`.
- **WHY** (decisions, reasons, sources, accepted risks) lives only in `docs/architecture.md`, which never restates WHAT and points to the implementing file instead.
- **Deliberate copies** the runtime needs: the output-contract block in every agent file, and the strict-sourcing paragraph inline in every `SKILL.md`.
- **Record format** in `docs/architecture.md`: Decision, Why, Source, Accepted risk (only when one exists) — no flow, output format, or command line. Adapted from Michael Nygard, "Documenting Architecture Decisions" (2011).

## Repository layout

```
agentic-factory/
├── agents/         # Agent definition files (.md), one per agent
├── skills/         # Skill directories, one per skill (skills/<name>/SKILL.md)
├── hooks/          # Hook scripts (PreToolUse enforcement, etc.)
├── scripts/        # Installer and utility scripts (not installed)
│   ├── install.sh            # Installer — copies PAF into ~/.claude
│   ├── uninstall.sh          # Removes an installed PAF
│   └── pre-merge.sh          # Full pre-merge validation gate
├── tests/          # Stdlib unittest suite for the deterministic scripts (not installed)
├── docs/
│   ├── architecture.md       # Single source of truth for all design decisions
│   ├── CONTRIBUTING.md       # How to add skills, agents, and hooks
│   ├── authoring/            # How to author a component (agent/skill definition formats)
│   ├── skills/               # Per-skill documentation (diagram + how it works)
│   └── templates/            # Pointer to the content checklist (skills/paf-init/project-instructions-template.md)
├── CLAUDE.md       # This file
└── README.md       # Project overview and install command
```

## Quick reference

**Adding a skill:** `skills/<name>/SKILL.md` — orchestrator only, explicit invocation, must report cost (exemptions: `docs/architecture.md` §5), and carries the `hooks` block that registers the `PreToolUse` hook. See `docs/CONTRIBUTING.md`.

**Adding an agent:** `agents/<name>.md` — specialist only, no orchestration. Output must follow the contract in `docs/authoring/agent-definition-format.md`. Carries the `hooks` block, and its name goes into `PAF_AGENTS` in the hook. See `docs/CONTRIBUTING.md`.

**Adding a hook:** `hooks/<EventName>-<purpose>.sh` — must be executable. If tool scope changes, record the decision in `docs/architecture.md` §3 and the rule in `hooks/README.md`. See `docs/CONTRIBUTING.md`.

## Project conventions

- **Feature branches:** `feature/<issue-number>-<short-description>` (the issue number links the branch to its issue and lets the factory attribute cost to the feature)
- **Base branch (MR/PR target):** `develop`
- **Labels:** `enhancement`, `bug`, `documentation`
- **Merge strategy:** squash merge

## Local development

**Environment:** none to set up. PAF runs on the **Python 3 and Bash standard libraries only** — zero
third-party dependencies is a hard principle, so there is nothing to install and no virtualenv or
container to enter. `git` and the `gh` CLI are needed for VCS operations.

```bash
# Run tests (from the repository root)
python3 -m unittest

# Code standards — syntax gate (no third-party linter by design)
python3 -m py_compile <file.py>
bash -n <file.sh>

# Full pre-merge validation (whole syntax + test suite; run once by /paf:check-out before opening the PR)
./scripts/pre-merge.sh
```

## Key constraints

- Skills are explicit-invocation only — no auto-trigger phrase matching
- Agents never orchestrate other agents — skills own sequencing
- `docs/architecture.md` is the single source of truth — do not re-decide what it already decided
- Zero third-party dependencies — Python 3 / Bash standard library only
- This file must stay under 200 lines
