# PAF - personal agentic factory

Personal Agentic Factory (PAF) — a structured, installable, skill-driven AI development framework. It replaces ad-hoc prompting with a repeatable pipeline of specialized agents and skills that takes a feature idea from an issue to a reviewed MR/PR.

## How it works

A set of skills orchestrate specialized agents through a structured development pipeline — from discussing a feature idea, through planning and implementation, to a reviewed and posted MR/PR. Human interception points are enforced at every critical transition; the developer approves before work begins, before execution starts, and before the MR/PR is posted.

The factory accelerates and structures the work; it does not replace human judgement.

## Getting started

Install PAF on any machine with a single command — no cloning required:

```bash
curl -sSL https://raw.githubusercontent.com/PeterAugustinak/agentic-factory/develop/scripts/install.sh | bash
```

This installs the skills, agents, and hook into your Claude Code config (`~/.claude/`). The hook is registered by the PAF skills and agents themselves, not in `settings.json`, so it runs only where PAF runs: sessions that never invoke a PAF skill are unaffected. Re-running upgrades in place (and removes the `settings.json` hook entry older versions wrote). Requires `git` and `python3` to install, plus an authenticated `gh` (GitHub) or `glab` (GitLab) CLI — whichever matches the target project's `origin` remote — to run the skills. After install, start a new Claude Code session and invoke:

**Setup** (run once per repository):

- `/paf:init` — check and fix a repository's readiness for PAF. Using PAF in a repo for the first time? Run `/paf:init` there first.

**Core skills** (end-to-end workflow, in order):

- `/paf:create-issue` — turn a discussed idea into a structured issue, or several linked issues when it should be split
- `/paf:implement-issue` — validate, plan, implement, verify, review, and check the acceptance criteria of an approved issue
- `/paf:check-out` — validate and open an MR/PR for reviewed work

**Helper skills** (specific purposes):

- `/paf:clean-up` — after the MR/PR is merged: switch to the base branch, pull it, and delete the feature branch
- `/paf:create-epic` — turn a discussed topic that spans a whole feature into an epic listing the future issues (a group epic on GitLab, an issue on GitHub)
- `/paf:create-issues-from-epic <epic-number>` — create every issue an epic lists, in its order, and attach each one to the epic (a child issue on GitLab, a sub-issue on GitHub)
- `/paf:report-paf-problem [description]` — report a bug in PAF, or a suggestion for it, to the PAF repository on GitHub, straight from the conversation and without any details of your own project
- `/paf:review <mr-number> [issue-number]` — review an MR/PR with the PAF review agents, against its issue and its earlier review threads, and post each finding you keep as its own comment thread — or, when none are kept, run the pre-merge validation and a guided manual-test walkthrough before a success comment
- `/paf:upgrade-issue-to-paf <issue-number>` — bring an existing issue (for example a hand-written one) up to PAF quality by appending PAF content after the author's untouched description

To remove PAF (skills, agents, hook, and any hook entry an older version left in `settings.json` — nothing else):

```bash
curl -sSL https://raw.githubusercontent.com/PeterAugustinak/agentic-factory/develop/scripts/uninstall.sh | bash
```

## Versioning

PAF carries a semantic version in the `VERSION` file at the repo root, and every change is
recorded in [CHANGELOG.md](CHANGELOG.md).

| Bump | When |
|------|------|
| PATCH | Bug fix |
| MINOR | Backward-compatible feature or enhancement |
| MAJOR | Breaking change — an install-layout or skill-interface change requiring re-configuration |

PAF is pre-1.0: the interface is not yet stable, and `1.0.0` will mark the first release that
declares it so. The bump rules above apply from now on regardless, which is a deliberate choice —
[semver](https://semver.org) leaves `0.y.z` unconstrained.

The installer records the installed version and reports whether a run was a new installation, an
upgrade, or a reinstall. To check what you have installed at any time:

```bash
cat ~/.claude/paf/VERSION
```

## Repository layout

| Directory | Contents |
|-----------|----------|
| `agents/` | Agent definition files (one per agent) |
| `skills/` | Skill files (one directory per skill) |
| `hooks/` | Hook scripts for tool-restriction enforcement |
| `scripts/` | Installer and utility scripts |
| `docs/` | Architecture, contributing guidelines, and project templates |

See [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) for how to add skills, agents, and hooks.
