# Contributing to PAF

## Where documentation goes

- **WHAT** PAF does — steps and their order, output formats, commands, the hook's rules — goes only in the file that runs it (a `SKILL.md`, an agent file, the hook, a script), plus its human page: `docs/skills/<skill>.md` for a skill, `hooks/README.md` for the hook, `agents/README.md` for the agents, `docs/authoring/*.md` for the agent and skill file formats.
- **WHY** — decisions, their reasons, sources, and accepted risks — goes only in `docs/architecture.md`. Never restate WHAT there; point to the file that implements it.
- **Deliberate copies** the runtime needs stay: the output-contract block in every agent file (an `@import` does not expand in an agent body), and the strict-sourcing paragraph inline in every `SKILL.md`.
- **Record format** in `docs/architecture.md`: a bold title, then **Decision**, **Why**, **Source**, and **Accepted risk** (only when one exists) — no step-by-step flow, output format, or command line. Adapted from Michael Nygard, "Documenting Architecture Decisions" (2011); see the introduction of `docs/architecture.md`.

## Adding a skill

1. Create a directory under `skills/`: `skills/<skill-name>/`
2. Add `skills/<skill-name>/SKILL.md` following `docs/authoring/skill-definition-format.md`
3. Required frontmatter: `description` (what + when), `disable-model-invocation: true` — factory skills are explicit-invocation only — and the `hooks` block that registers the `PreToolUse` hook (copy it from any PAF skill; `hooks/README.md`). Never set `context: fork` (a forked skill runs as a subagent and cannot orchestrate agents).
4. Skills are orchestrators — they invoke agents, enforce human gates, and handle VCS I/O. Every skill also reports cost, except those exempted in `docs/architecture.md` §5. No cognitive work in skill files, except the main-thread exceptions documented in `docs/architecture.md` §2.
5. Document the new skill in `skills/README.md`, and add its human-facing explanation (diagram, flow) in `docs/skills/<skill-name>.md`, with an `## Agents used` section directly after `## How it works`: a table of every agent the skill invokes (agent linked to its file, the page's step numbers that call it, what it does in this skill), or one line saying the skill calls no agents

Invoke after install: `/skill-name`

## Adding an agent

1. Create `agents/<agent-name>.md`
2. Required frontmatter fields: `name`, `description`, `model`, `tools`, and the `hooks` block that registers the `PreToolUse` hook (copy it from any PAF agent; `hooks/README.md`)
3. Add the agent's `name` to `PAF_AGENTS` in `hooks/PreToolUse-agent-guard.py` — the hook gives no decision to an agent missing from that set
4. Write a focused system prompt: role, expected input, required output (must follow the output contract in `docs/authoring/agent-definition-format.md`)
5. Agents are specialists — no orchestration, no external I/O, no VCS API calls
6. Record any new design decision in `docs/architecture.md` as a decision record (never the agent itself — it keeps no roster), and update `agents/README.md` if needed

## Adding a hook

1. Create `hooks/<EventName>-<purpose>.{sh,py}` with an appropriate shebang
2. Make it executable: `chmod +x hooks/<EventName>-<purpose>.{sh,py}`
3. The script receives the hook payload as **JSON on stdin** (`tool_name`, `tool_input`, `agent_type`, `cwd`, ...) and `CLAUDE_PROJECT_DIR` in its environment. To block a `PreToolUse` call, print a `permissionDecision: "deny"` object (`hookSpecificOutput`) on stdout, or exit 2. See the Claude Code hook documentation.
4. Register it through the frontmatter `hooks` field of the skills and agents it must govern, never in `settings.json`, which would run it in every session (`docs/architecture.md` §3)
5. If the hook changes a tool access scope, record the decision in `docs/architecture.md` §3, and document the hook and its rules as implemented in `hooks/README.md`

## PR process

- Branch from `develop`: `git checkout -b feature/<issue-number>-<short-description>`
- PR targets `develop`
- Merge to `master` via a release PR from `develop`

## Versioning and the changelog

Bumping `VERSION` and writing the `CHANGELOG.md` entry is done by the internal `/release` skill
(`.claude/skills/release/SKILL.md`), used only when developing PAF itself and never installed by
`scripts/install.sh`. It is deliberately not built into `check-out`: that skill is project-agnostic,
whereas this versioning scheme is PAF-specific, so building it in would break `check-out` on every
other project.

There is **one version per release**, not per PR. Feature PRs do not touch `VERSION` or
`CHANGELOG.md`. At release, every PR merged since the last version goes into a single dated
`## [x.y.z] - YYYY-MM-DD` section, and `VERSION` is bumped once, by the highest bump any of those
PRs requires under the rules in the [README](../README.md).
