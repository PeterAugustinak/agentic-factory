# skills/

Skill files for PAF. Each skill is a directory containing a `SKILL.md` entrypoint. Skills are orchestrators — they sequence agent invocations, enforce human interception points, and handle external I/O (GitHub API, cost reporting).

## What belongs here

One directory per skill, plus a shared `_shared/` directory (no `SKILL.md`) for cross-skill helpers. Each skill's command comes from its frontmatter `name`, which PAF sets to a `paf:`-prefixed value (e.g. `name: "paf:create-issue"` → `/paf:create-issue`).

## File naming and structure

```
skills/
└── <skill-name>/
    └── SKILL.md        # Required — main instructions and orchestration logic
```

Skill names are lowercase, hyphenated. Examples: `create-issue`, `implement-issue`, `check-out`.

## Install target

The installer places each skill **flat** at `~/.claude/skills/<skill-name>/`, and `_shared/` at `~/.claude/skills/paf-shared/`. Personal skills are discovered only by a top-level directory under `~/.claude/skills/` — a `paf/` subfolder is not discovered — so the `paf:` prefix comes from each skill's frontmatter `name`, not the path.

## Skills in this factory

### Setup (run once per repository)

| Skill | Command | Purpose |
|-------|---------|---------|
| `init` | `/paf:init` | Check and fix a repository's readiness for PAF (run first in a new repo) |

### Core skills (end-to-end workflow, in order)

| Skill | Command | Purpose |
|-------|---------|---------|
| `create-issue` | `/paf:create-issue` | Produce a structured issue (human part + agent section) from a feature idea — or several linked issues when it should be split |
| `implement-issue` | `/paf:implement-issue` | Plan and implement a feature from an approved issue |
| `check-out` | `/paf:check-out` | Review, fix, and post a PR for completed work |

### Helper skills (specific purposes)

| Skill | Command | Purpose |
|-------|---------|---------|
| `clean-up` | `/paf:clean-up` | After the MR/PR is merged: switch to the base branch, pull it, and delete the feature branch |
| `create-epic` | `/paf:create-epic` | Turn a discussed topic that spans a whole feature into an epic listing the future issues — a group epic on GitLab, an issue on GitHub |
| `create-issues-from-epic` | `/paf:create-issues-from-epic` | Create every issue an epic lists, in its order, and attach each one to the epic — a child issue on GitLab, a sub-issue on GitHub |
| `report-paf-problem` | `/paf:report-paf-problem` | Report a bug in PAF, or a suggestion for it, to the PAF repository on GitHub, straight from the conversation and without any details of your own project |
| `review` | `/paf:review` | Review an MR/PR with the PAF review agents and post each finding you keep as its own comment thread; when none are kept, run the pre-merge validation and a guided manual-test walkthrough before a success comment |
| `upgrade-issue-to-paf` | `/paf:upgrade-issue-to-paf` | Bring an existing issue up to PAF quality by appending PAF content after the author's untouched description |
