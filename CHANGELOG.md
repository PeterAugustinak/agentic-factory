# Changelog

All notable changes to PAF are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.47.0] - 2026-12-22

### Added

- `/paf:check-out` ticks the checkboxes in the issue's acceptance-criteria section once every
  criterion is confirmed met, and leaves the rest of the issue text untouched. If ticking fails, the
  run continues and the final output says why (#211).
- The pricing table has exact rates for Opus 5.6 and Sonnet 5.6, so cost reports price runs on these
  models correctly.

### Fixed

- A feature implemented in one git worktree and checked out in another keeps its state: the cost
  total includes the implementation, `/paf:check-out` no longer repeats a review that already passed
  on the same code, and no state files are left behind (#212).

## [0.46.0] - 2026-12-18

### Changed

- `/paf:review` now merges findings that several reviewers raise on the same location with the same
  fix into one entry before you pick: it keeps one message and the higher severity and lists every
  area that raised it, so you see one item and one thread is posted (#207).
- When a `/paf:review` run ends clean, the success comment is now a short checklist: one
  "<stage> -> OK" line per stage it ran, one short outcome line per passed manual test case, and
  a closing "Looks good to me, approved." (#208).

## [0.45.1] - 2026-12-17

### Fixed

- On GitLab, a `/paf:review` finding that spans several lines now shows as a comment on the whole
  line range instead of on its first line only (#205).

## [0.45.0] - 2026-12-17

### Added

- New helper skill `/paf:report-paf-problem [description]` files a PAF bug or suggestion as an
  issue in the PAF repository on GitHub, straight from the project and session where you hit it,
  drafting the report from the conversation without asking anything (#202).

### Changed

- `/paf:review` posts each kept finding as its own comment thread, inline on the changed line or
  range where it has one, instead of one review that requests changes; no review state or summary
  comment is posted. On GitHub, re-runs also read plain PR comments and their replies (#201).

## [0.44.0] - 2026-12-16

### Added

- New helper skill `/paf:review <mr-number> [issue-number]` reviews an existing MR/PR on GitHub or
  GitLab: it checks the change out into `review/<n>`, runs the five PAF review agents (plus
  `quality-assurer` against the linked issue), lets you pick which findings to keep, and posts them
  as one review that requests changes. Re-runs read the earlier review threads and do not repeat
  what was already raised (#197).
- When `/paf:review` keeps no findings, it runs the project's full pre-merge validation and then
  walks you through manual test cases one at a time, creating and later removing the test data it
  needs; failures are posted as findings, and only a full pass posts a success comment listing the
  tested cases (#198).

## [0.43.0] - 2026-12-14

### Added

- The `/paf:implement-issue` plan now always carries an `Impact` part: for every function, piece of
  state, or server response the change alters, it lists each caller, reader, writer, or handler it
  reaches and how the plan handles it, plus any existing project helper reused instead of new
  logic (#182).

### Changed

- `/paf:implement-issue` reviews the change in rounds until no open `severity: error` finding
  remains, at most three rounds, instead of reviewing it exactly once; the hand-off gathers the
  behaviour changes and skipped errors of every round (#181).
- The five implement-issue review agents run on opus and can search the project. The senior
  engineer reviewer now traces callers, readers, and writers and checks performance, the
  conformance reviewer flags re-implemented project helpers, and the test-coverage reviewer flags
  uncovered new error paths, async paths, and state changes as errors (#180).

### Fixed

- `/paf:implement-issue` stops at its first step when the `claude` CLI is missing or signed out,
  instead of silently falling back to running agents through the Agent tool; a failed headless
  agent run's fallback reason now includes its error text (#188).

## [0.42.0] - 2026-12-07

### Changed

- An epic's Core technical decisions now hold only decisions that bind the whole epic or project;
  a decision only one planned issue implements is left out of the epic and settled when that issue
  is created. `/paf:create-issues-from-epic` takes those issue-specific decisions from the
  conversation when it runs in the session that discussed the epic, and otherwise raises them in
  the issue's question phase or Open decisions (#185).
- A planned issue's `Depends on:` line in an epic now lists earlier entries by number
  (`Depends on: 2, 4`) instead of by topic, and `/paf:create-issues-from-epic` stops on any
  dependency it cannot resolve to an earlier entry (#186).

### Fixed

- `implementation-verifier` runs the tests and UI check in the foreground with a 10-minute
  timeout, and reports a failure instead of waiting when a command exceeds it, so a slow suite no
  longer leaves the verifier stuck on a background command (#189).

## [0.41.0] - 2026-12-04

### Added

- `/paf:create-epic [topic]` turns a feature you have just discussed into an epic: Problem, Goal,
  Approach, the core technical decisions, a numbered list of planned issues in implementation
  order, and Sources. It posts a native group epic on GitLab (Premium or Ultimate; otherwise it
  prints the draft and posts nothing) and an issue on GitHub. `issue-writer` and
  `issue-validator` gain an epic mode for it (#176).
- `/paf:create-issues-from-epic <n>` creates every issue an epic lists, in order, each drafted
  with knowledge of the earlier ones, and attaches each to the epic — a child issue on GitLab, a
  sub-issue on GitHub. `paf-vcs` gains the `view-epic` and `add-to-epic` verbs (#178).

### Changed

- `/paf:create-issue`'s draft, validate, resolve and post steps now live in a shared issue core
  that the epic helpers reuse; the skill behaves as before (#177).

### Fixed

- `paf-vcs` recognises GitLab issue URLs of the `/-/work_items/<n>` form, and when no URL comes
  back it says the issue was probably created rather than reporting a plain failure (#174).

## [0.40.0] - 2026-12-02

### Added

- `/paf:upgrade-issue-to-paf <n>` brings an existing, hand-written issue up to PAF quality without
  touching the author's text: it appends acceptance criteria (only when the issue has none) and a
  `## For implementation agent` section, validated by `issue-validator`, so `/paf:implement-issue`
  treats the result as a PAF issue. Its cost goes into the issue's ledger and is totalled by
  `/paf:check-out`. `paf-vcs` gains `edit-issue <n> --append`, which writes the issue's current
  description back unchanged with the new sections after it, on GitHub and GitLab (#172).
- A repository-internal `/release` skill for PAF development: it writes one changelog section and
  one version bump for everything merged since the last release, pushes it on `develop`, and
  reinstalls PAF. It is not installed into `~/.claude` (#170).

## [0.39.0] - 2026-11-24

### Changed

- Issues from `/paf:create-issue` collapse everything under the `## For implementation agent`
  heading into a `Technical details` `<details>` block; the heading itself stays visible. This
  wrapper is the only raw HTML an issue may hold (#167).

### Fixed

- `/paf:implement-issue` and `/paf:check-out` recognise an issue's acceptance criteria by what the
  section says, whatever its heading, and fall back to the issue body as the spec when there is
  none. `/paf:implement-issue` no longer stops a hand-written issue for lacking an exact
  `## Acceptance criteria` heading: `issue-validator` judges by content whether it states a
  checkable outcome. An issue with the agent section and no criteria still stops the run (#166).

## [0.38.2] - 2026-11-23

### Fixed

- `paf-vcs` creates GitLab merge requests through `glab api --hostname gitlab.com` instead of
  `glab mr create`, which resolved the git remotes whatever `-R` said and so failed on an `origin`
  through `altssh.gitlab.com`. The project path is URL-encoded, the request body is sent as one JSON
  document, and the MR number and URL are read from the response's `iid` and `web_url` (#162).
- `paf-vcs` checks `glab` authentication for `gitlab.com` only, so a failing login on another
  configured GitLab instance no longer stops the run (#163).

## [0.38.1] - 2026-11-23

### Fixed

- `paf-vcs` creates issues and merge requests on GitLab projects: `glab` calls no longer pass the
  rejected `--template ""`, and every `glab` call names the project with `-R`, taken from the
  `origin` remote. The port-443 SSH hosts `ssh.github.com` and `altssh.gitlab.com` are accepted as
  `origin` hosts, also by `/paf:init` (#160).

## [0.38.0] - 2026-11-20

### Changed

- `/paf:implement-issue` starts every agent except `full-stack-dev` as a headless
  `claude -p --agent` run (new `paf-headless.py`); the agents of one step run side by side from one
  Bash call. A run that is stopped, fails or is denied is re-run once through the Agent tool, and
  without `claude` on `PATH` every agent uses the Agent tool. Headless runs are priced into the run
  that started them, and the `PreToolUse` hook governs them like the same agent as a subagent
  (#154).
- `/paf:implement-issue` records its end-of-run bookkeeping (worktree check, fingerprint, snapshot,
  cost) in one Bash call (#155).
- `/paf:create-issue` asks only about crucial decisions, those that change the Goal or the
  acceptance criteria. Other choices go into a new `### Open decisions` subsection, which never
  blocks posting; `/paf:implement-issue` settles them in plan mode and lists them in the plan
  (#156).

## [0.37.0] - 2026-11-18

### Added

- `/paf:check-out` runs on a branch with no issue number (work done outside PAF or by hand). It
  prints an `INFO` line and continues without stopping or asking: the safety-net review always runs
  as a full functional review, the issue fetch, fingerprint check, spec check and convention
  suggestions are skipped, and the MR/PR has no `Closes` line or Deviations section, with its cost
  keyed by the branch (#151).
- Every skill page in `docs/skills/` has an "Agents used" section listing each agent, the steps it
  runs in and what it does there (#149).

### Changed

- The agent output contract describes the agent's report, not the channel that delivers it: skills
  parse the report Claude Code hands back, whichever way it arrives (#144).

### Removed

- The unused `code-explorer` and `implementation-planner` agents, with the `PreToolUse` hook's
  read-only-Bash rules that only they used (`READ_ONLY_AGENTS`).

### Fixed

- An agent report without an `artifacts` key no longer stops the run: the key is read as `[]`
  (#145).

## [0.36.0] - 2026-11-17

### Added

- `/paf:clean-up`, the first helper skill: after the MR/PR is merged it switches to the base branch,
  pulls it and deletes the local feature branch (#138).
- A `convention-suggester` agent in `/paf:check-out`. It reads the developer's edits since
  `/paf:implement-issue`'s hand-off snapshot (new `paf-snapshot.py`) and suggests up to three
  conventions the project instructions do not state yet; each is asked as Add or Skip. It is
  advisory and never stops the run (#130).

### Changed

- The `/paf:implement-issue` hand-off names the code location when the run is in a git worktree
  (#132).
- `/paf:implement-issue` leaves what it set up for testing (sample records, files, started
  services) in place at the hand-off (#133).
- `/paf:implement-issue`'s planning read rule also limits context: searches print only matches,
  saved tool output is searched rather than read whole, and a sweep is not re-run with variations
  (#128).

## [0.35.1] - 2026-11-16

Documentation only: no skill, agent, hook or script changes behaviour.

### Changed

- Documentation follows a WHAT/WHY rule: what PAF does lives only in the file that runs it and its
  human page; why lives only in `docs/architecture.md` (#124).
- `docs/architecture.md` is rewritten as decision records (Decision, Why, Source, Accepted risk),
  with no flows, formats or commands (#124, #125, #126, #127).

## [0.35.0] - 2026-11-13

### Changed

- `/paf:check-out` skips both its safety-net review and its acceptance check when the content still
  matches `/paf:implement-issue`'s hand-off fingerprint (#121).
- `/paf:check-out` re-runs each still-failing pre-merge test once on its own with the project's test
  command; it continues if all pass and stops naming any that still fail (#121).
- The `PreToolUse` hook is registered in the frontmatter of the PAF skills and agents instead of
  `settings.json`, so it only acts during PAF runs and defers for agents that are not PAF's. The
  installer removes the old `settings.json` entry (#122).

### Fixed

- `pricing.json` has every model from Anthropic's pricing page it was missing (Fable/Mythos 5.x,
  Opus 4.x, Sonnet 4.x). Runs on Fable or Mythos models are no longer left out of the cost report.

## [0.34.0] - 2026-11-12

### Changed

- `/paf:create-issue` drafts and validates once, then asks every remaining open choice (writer
  `Undecided:` warnings, validator `Uncovered:` blockers, corrections needing a choice) in one
  question phase, followed by one redraft and a delta check. At most two updates; a part still
  blocked after that stops the run with nothing posted. `Validator note:` is gone: each finding is
  fixed in place, added to Context, asked, or dropped (#116).
- `/paf:implement-issue` no longer stops on open points. Must-have items the issue missed appear in
  the plan for approval, or are asked about when the QA fix step finds them; a declined item, or a
  requirement the code makes impossible, stops the run (#116).
- The `/paf:implement-issue` reviewers and `/paf:check-out`'s safety-net reviewer read the issue body
  and change manifest from one shared input file under `~/.claude/paf/review-input/`, written by the
  new `paf-review-input.py` helper, instead of having them pasted into each prompt. The file is
  removed after the review; the `PreToolUse` hook allows agent `Read` of that folder only (#120).

### Fixed

- `/paf:check-out` prints its own cost at the end of a successful run (#114).

## [0.33.0] - 2026-11-09

### Added

- `/paf:create-issue` splits an oversized topic into several linked issues when the developer
  confirms; the run's cost is shared equally across them (#111).

### Changed

- `/paf:check-out` asks no confirmation and prints a short, fixed result on success and on failure.
  Its safety-net review reports errors only (#105, #109).
- `issue-validator` blocks an issue that leaves a behaviour case open, and `/paf:implement-issue`
  stops instead of deciding one itself (#107).
- `/paf:implement-issue` rejects an issue without acceptance criteria (#109).

## [0.32.0] - 2026-11-06

### Changed

- Issues from `/paf:create-issue` have two parts: a short human part (Problem, Goal, Approach,
  Acceptance criteria) and a `## For implementation agent` section with the technical context
  (Context, Decisions, Constraints, Scope of changes, Pitfalls, References). The skill asks the
  developer about every open decision before drafting, the validator checks factual claims only,
  and an issue that passes validation is posted directly, with no review gate. A blocker that
  survives two correction rounds stops the run and nothing is posted (#101).
- The `## For implementation agent` heading replaces the trailing `PAF` marker as the signal that
  lets `/paf:implement-issue` skip re-validation. Older issues ending in `PAF` are re-validated
  once (#101).
- `/paf:implement-issue` plans from the issue's agent section, opens the plan it presents for
  approval with a short human summary, and takes what is decided or out of scope from Decisions and
  Constraints, alongside the binding Approach and Acceptance criteria. Reviewers get the diff's
  removed lines verbatim, never summarized (#103).
- `full-stack-dev`'s triage fixes defects only: a warning whose fix would add behaviour beyond the
  approved plan is skipped (#103).
- The `/paf:implement-issue` hand-off is short: Result, Next, What was done and How to test, plus
  one line each, only when they apply, for UI not verified, behaviour changes beyond the plan and
  skipped errors. Applied fixes and skipped warnings are not listed (#103).
- `docs/skills/create-issue.md` and `docs/skills/implement-issue.md` are rewritten to be short and
  skimmable (#101, #103).

### Fixed

- An agent report whose closing fence is missing no longer stops the run. Agents are told to close
  the block; the parser treats an unclosed block as running to the end of the message, validates
  it as usual, and flags it as possibly truncated.

## [0.31.0] - 2026-10-29

### Added

- An optional **UI check command** in the project instructions, next to the auto-fix command.
  `implementation-verifier` runs it verbatim after the tests when a change touches templates,
  stylesheets or browser-side JavaScript/TypeScript, inside `/paf:implement-issue`'s verify loops
  and under the same retry cap. A UI-touching change with no UI check command defined is never
  passed off as verified: the `/paf:implement-issue` hand-off and the `/paf:check-out` MR/PR
  description carry `UI not verified: no UI check command defined`. `/paf:init` treats the command
  as optional (#83).

### Changed

- The deep reviewers, `full-stack-dev`'s triage and `/paf:check-out`'s safety-net review receive the
  issue body verbatim. Anything the issue explicitly decides or places out of scope is not a
  finding, and triage skips a finding that contradicts it whatever its severity. A defect in how a
  decision was implemented is still a finding. `check-out` has no triage, so a decided item wrongly
  flagged as `error` still stops the run (#84).
- `/paf:create-issue` passes `issue-writer` anything the developer did not say or confirm in a
  separate `Orchestrator proposals (unconfirmed)` block, and lists those proposals above the draft
  at the review gate, so approving the issue approves each one knowingly. Silence on a proposal is
  never acceptance (#85).
- `issue-validator` treats a third-party provider's prerequisites for production use (app
  verification or review, required policies, domain ownership, quotas) as caveats of the
  integration, checked as a feasibility condition (#86).
- `full-stack-dev`'s triage report opens with a `Behaviour changes beyond the plan` list, or
  `None`, measured against the approved plan that `/paf:implement-issue` now passes it. The hand-off
  prints that list first, then the applied-vs-skipped report. When adding tests, `full-stack-dev`
  extends the existing tests and fixtures for the area rather than adding parallel ones (#90).

## [0.30.0] - 2026-10-21

Graded MINOR rather than PATCH, although all three changes are bug fixes: #87 changes the interface
between the skills and `paf-report-cost.py`. `mark` takes `--issue` and `--branch`, and ledgers of
features without an issue are keyed by branch.

### Fixed

- The cost of a skill run that stops before its cost step is no longer lost. Its start marker
  carries its own attribution (session, skill, project, issue or branch), and an open marker is
  recorded as a `<skill>-stopped` ledger row, either by the next run of the same skill in the same
  session or by `/paf:check-out`'s `aggregate`. Each slice ends at the next PAF boundary in its
  session, so no run is counted twice. A missing issue number never stops a run (#87).
- `/paf:create-issue` edits a validator warning that corrects a checkable fact (a path, name, count,
  command, or description of current behaviour) into the draft body in place, instead of appending it
  as a note the body contradicts. Corrections are kept on an invocation-wide list and re-applied
  after every regeneration. The review gate lists each one as `Corrected: X → Y (validator)`. Other
  warnings stay `Validator note:` lines under References (#88).
- `/paf:create-issue` posts the approved issue body from a file instead of retyping it. Every draft
  shown at the review gate is written to a file in a private temporary directory
  (`tempfile.mkdtemp`), and each revision overwrites it. The `PAF` marker is appended with a shell
  append and the file is posted as-is, so the posted body matches the approved one byte for byte.
  `/paf:check-out` posts the MR/PR description from a file the same way, with the `aggregate` cost
  table redirected onto its end, so the cost section is never retyped. A failed redirect never lets
  `--cleanup` delete the ledger (#89).

### Changed

- `docs/CONTRIBUTING.md` describes versioning as one version per release rather than one per PR:
  feature PRs leave `VERSION` and `CHANGELOG.md` alone, and a release covers every PR merged since
  the last version.

## [0.29.0] - 2026-10-19

### Added

- A `conformance-reviewer` agent joins the `/paf:implement-issue` deep review, so five reviewers now
  run in parallel. It reports a breach of a rule stated in the project instructions as an `error`
  (quoting the rule), and hand-written code the framework or an already-used library provides, or a
  departure from the nearest existing repository pattern, as a `warning`. Every finding cites its
  basis; an uncited finding is not reported (#82).

### Changed

- `test-coverage-reviewer` also flags brittle assertions, such as tests asserting against copied UI
  text (#82).
- Review findings that breach a stated project rule are applied by default during triage, like bugs
  and security defects (#82).

## [0.28.0] - 2026-10-10

### Added

- `/paf:init` offers a fourth fix option, **Delete `CLAUDE.md`**, when a root `CLAUDE.md` that only
  points to `AGENTS.md` is the sole file hiding it. The option warns that sessions unable to read
  `AGENTS.md` directly would then have no project instructions.

### Changed

- The project instructions no longer need a branch strategy or a merge strategy. Feature-branch
  naming (`feature/<issue-number>-<short-description>`) is PAF's own fixed convention; the skills no
  longer mention merging. `/paf:init` stops asking for both.
- `/paf:init` checks the content of a hidden `AGENTS.md` too, not just the pointer file hiding it.

## [0.27.0] - 2026-10-10

### Changed

- `/paf:check-out` picks the MR/PR title type from the change itself, using one rule and the closed
  vocabulary `feat`, `fix`, `docs`, `refactor`, `chore`, `test`, `perf`, `build`, `ci`. It no longer
  reads issue labels and never stops over the type. A prefix the issue title already has is dropped,
  so the title never carries two (#78).
- Labels are optional. `/paf:create-issue` posts without labels when the project lists none, skips
  listed labels that do not exist in the repository, and never stops over labels.
- The content checklist moves "Labels" to the optional areas; "Merge strategy" stays required.
  `/paf:init` no longer reports missing labels.

## [0.26.0] - 2026-10-10

### Added

- `/paf:init` checks whether a repository is ready for PAF and fixes its project instructions file.
  It checks the git `origin` host, the `gh`/`glab` CLI and its authentication, `python3`, the
  Claude Code version, the base branch, launching from the git root, and which instructions file
  Claude Code loads. It then compares that file by meaning against the content checklist. It is
  idempotent: on a ready repository it prints "PAF ready" and changes nothing (#77).
- `skills/paf-shared/paf-readiness.py` runs the environment checks in one call.

### Changed

- The content checklist moved from `docs/templates/` into `skills/paf-init/`, so it is installed;
  `docs/templates/` now points to it.
- Every skill reports cost except those listed as exempt in `docs/architecture.md` §5; `/paf:init` is
  the first exemption.
- The installer ends with a hint to run `/paf:init` in a repository used with PAF for the first time.

## [0.25.1] - 2026-10-10

### Changed

- `docs/templates/CLAUDE-template.md` is renamed `project-instructions-template.md`.

### Fixed

- Skills and agents read project context from `CLAUDE.md` or `AGENTS.md`, whichever Claude Code
  loaded, instead of assuming `CLAUDE.md`.

## [0.25.0] - 2026-10-10

### Added

- `skills/paf-shared/paf-fingerprint.py` (`record` / `check` / `clear`) builds a hand-off content
  fingerprint. It is one path-to-hash map over every tracked and untracked path that differs from a
  pinned base commit, and committing does not change it. It is stored under `~/.claude/paf/`, never
  in the project (#63).

### Changed

- `/paf:implement-issue` records the fingerprint at its hand-off. `/paf:check-out` recomputes it
  before its safety-net review and skips the review only on an exact match, reporting the skip and
  its reason. Any content change, committed or not, a missing or unreadable record, or any error
  runs the review as before. The fingerprint is cleared with the cost ledger when the feature ships (#63).

## [0.24.0] - 2026-10-09

### Changed

- `/paf:implement-issue`'s plan-mode exploration is told to spend turns, not reads: independent
  reads and searches go out as parallel tool calls in one turn, files already in context are not
  re-read unless changed, and a known range of a large file is read instead of the whole file.
  Dependent reads stay sequential and no read the plan needs is skipped. The implementation step
  batches independent edits the same way (#67).

## [0.23.0] - 2026-10-09

### Added

- Exact `pricing.json` entries for `claude-opus-5-5` and `claude-sonnet-5-5`, whose cache reads are
  0.05x input rather than 0.1x. `claude-haiku-5-5` is priced by its two prompt-length tiers through a
  new `prompt_tiers` schema: the cost helper now prices each transcript message on its own, at the
  tier its prompt length (input + cache reads + cache writes) selects, as Anthropic bills it. Runs on
  these models no longer fall back to an older same-family rate (#70).

### Fixed

- `claude-sonnet-5` is priced at its standard $2/$10 (cache read $0.20) instead of the stale $3/$15,
  and the pricing table no longer claims a fixed cache multiplier for every model (#70).

## [0.22.0] - 2026-10-09

### Changed

- `/paf:implement-issue`'s parallel deep review passes the reviewers a compact change manifest —
  created files by path, and a zero-context diff with its added lines stripped — instead of embedding
  the full `git diff` in all of their prompts. Each reviewer still sees every created and modified
  file and reads the changed ranges itself (#66).

## [0.21.0] - 2026-10-08

Graded MINOR: #61 is an enhancement (new test coverage), not a bug fix. Nothing the installer ships
changes: `paf-vcs` and every other installed file are byte-identical to 0.20.0.

### Added

- `tests/test_paf_vcs.py` — coverage for `skills/paf-shared/paf-vcs`, the last shipped deterministic
  script without tests. It runs the shipped adapter as a subprocess on a hermetic `PATH` with stub
  `gh`/`glab` that record their argv and stdin, against temporary git repos. It asserts exact-host
  provider detection (lookalike, userinfo, path, and case spoofs rejected), the exact argv composed
  per verb for both providers, the `NUMBER=`/`URL=`/`---` contract of the create verbs and verbatim
  pass-through of the rest, body-on-stdin for `gh` versus body-on-argv with stdin from `/dev/null` for
  `glab`, and every clear-failure path on exit code and stderr (#61).

## [0.20.0] - 2026-10-08

### Changed

- Agents' `Read`/`Grep`/`Glob` are path-contained by the `PreToolUse` hook, which now also matches
  those tools. Reads inside the project root, or of the session's own saved tool results, are
  allowed; anything reaching outside gets an `ask` decision, a human prompt that auto mode's
  classifier cannot approve silently (#62).

## [0.19.1] - 2026-10-08

### Fixed

- The `PreToolUse` agent-guard no longer crashes on a malformed `tool_input`: every payload field it
  reads is type-checked and defers instead of raising. Its git-mutation and external-I/O checks now
  also run against an escape-normalized form of the command, closing backslash-escape and
  quote-splitting evasions (#44).

## [0.19.0] - 2026-08-02

### Changed

- `issue-validator`'s findings are bounded to factual/feasibility defects — implementation guidance
  is no longer in scope. `create-issue`'s correction and change-request loops re-validate only the
  claims that changed, never the whole draft again, and validator warnings are folded directly into
  the drafted issue's `References` section (tagged `Validator note:`) instead of gating the
  developer's review (#64).

## [0.18.0] - 2026-07-31

### Added

- The cost report shows a token breakdown (in / out / cached / total) beside the EUR cost, in
  `record`'s output and in the `aggregate` table that lands in the MR/PR (#56).

### Fixed

- The false-positive "not in `pricing.json`" note for a dated model snapshot: model ids are
  canonicalised by stripping a trailing `-YYYYMMDD`, so `claude-haiku-4-5-20251001` matches the
  priced `claude-haiku-4-5` exactly. `pricing.json` keys must now be dateless (#56).

## [0.17.0] - 2026-07-30

### Changed

- `full-stack-dev` carries a sweep obligation: a fact, rule, or name it changes must be updated
  everywhere the repository states it. `/paf:implement-issue`'s plan-mode step carries the same
  obligation, since there the main thread authors the edits (#58).
- The builder's triage gains a non-skippable class: a factual or self-consistency defect is applied
  whatever severity it carries (#58).
- `full-stack-dev`'s tool constraint is corrected — the hook path-restricts file writes, not Bash
  (#58).

## [0.16.0] - 2026-07-30

### Changed

- `/paf:implement-issue`'s verify step runs the project's **test** command only — never lint, never
  the full pre-merge command — keeping the in-loop feedback fast and cheap;
  `implementation-verifier` is scoped to match (#47).
- `/paf:check-out`'s pre-merge gate gained one bounded mutation: when `CLAUDE.md` defines an
  optional auto-fix command, a failing gate runs it and re-validates **once**, then continues or
  stops with the residual failures. Everything needing judgement still stops the run.
  `docs/templates/CLAUDE-template.md` documents the new optional command (#47).

## [0.15.0] - 2026-07-30

### Changed

- `/paf:check-out` writes the MR/PR description from a fixed skeleton (`Closes #<issue>`, What this
  implements, Validation, Deviations, cost table) instead of an ad-hoc body. The title is pinned to
  the issue title with a conventional-commit type prefix resolved by a fixed order, and the skill
  stops rather than invent one (#49).

## [0.14.0] - 2026-07-29

Graded MINOR: `implement-issue`'s validation becomes source-aware, fixing the recurring failure
where an already-validated issue was "blocked" again by the same validator.

### Changed

- `create-issue` marks every posted issue with a visible footer (a final line reading `PAF`);
  `implement-issue` skips re-validation when the issue's last line is that marker, and for unmarked
  issues a blocker now prompts an `AskUserQuestion` gate (fold into plan / stop) instead of a hard
  stop.
- `issue-validator` no longer blocks on an incomplete scope list — the files an issue names are a
  hint, not a contract (#50).

## [0.13.0] - 2026-07-29

Graded MINOR: a behavioural/cost rebalancing, backward-compatible — no interface change.

### Changed

- `implementation-verifier` moved from `sonnet` to `haiku`: it is mechanical, I/O-bound work (run
  tests/lint, report pass/fail) that runs repeatedly inside both `implement-issue` fix loops, so the
  cheapest capable model matters most there.
- `issue-validator` moved from `sonnet` to `opus`: it validates a proposed approach against
  authoritative documentation and the repository *before* the work exists to build, so a defect
  missed there propagates into everything subsequently built, and its `error` findings are what
  halt `implement-issue`.
- `docs/architecture.md` §1 "Model selection" refined so the stated policy — choose by reasoning
  demand and cost of a missed mistake, not a coarse verb list — is consistent with both
  reassignments, and `docs/authoring/agent-definition-format.md` and `docs/skills/create-issue.md`
  updated to match (#45).

## [0.12.1] - 2026-07-29

Graded PATCH: wording only. No skill, agent, or hook changes behaviour, and the installed files
differ in prose alone.

### Changed

- Documentation no longer hardcodes how many components the factory has. Counts that tracked the
  size of a growing set — the agent roster, the reviewers in the deep review, the safety-net agents
  and final checks in `/paf:check-out`, the `READ_ONLY_AGENTS` set, the pre-merge stages, the
  deterministic scripts and deny regexes under test — are stated as sets rather than numbers, so
  adding the next agent, reviewer, or stage needs no documentation sweep.
- The count of skills is kept but scoped: `architecture.md` §2 now names `create-issue` →
  `implement-issue` → `check-out` the factory's **main skills** and states that the trip is fixed
  while further skills may be added alongside it. Every other reference reads "the three main
  skills", so the number describes the fixed pipeline rather than the contents of `skills/`.
- `agents/README.md` no longer points at `docs/architecture.md` for an agent roster that file
  deliberately does not keep; it points at the directory itself, and at §1 for how an agent is
  shaped.

## [0.12.0] - 2026-07-27

### Added

- `test-coverage-reviewer`, a fourth Read-only reviewer in `/paf:implement-issue`'s parallel deep
  review. It judges whether the tests shipped with a change meaningfully assert its behaviour —
  uncovered behaviours, unexercised edge cases and error paths, and tests that assert nothing — by
  reading the implementation and the tests, never by running a test runner or coverage tool.
  `full-stack-dev` triages its findings like any other reviewer's, and may write new tests when a
  finding calls for it. The skill and docs no longer hardcode the fleet's size, so adding the next
  reviewer needs no sweep (#42).

## [0.11.0] - 2026-07-26

### Changed

- The deep 3-agent review moved from `/paf:check-out` into `/paf:implement-issue`, so the developer's
  manual review lands on already-reviewed-and-fixed code instead of triggering fixes to work they had
  already signed off. `full-stack-dev` now triages the findings and applies the worthwhile ones, and
  `/paf:check-out` becomes a confirmation-and-ship gate with one high-level safety-net review (#39).

## [0.10.1] - 2026-07-25

### Fixed

- Bypasses of the `PreToolUse` hook's agent restrictions: read-only Bash is now checked per shell
  segment rather than on the command's first word (and rejects output redirection and commands' own
  write flags such as `find -delete` and `tree -o`), and the git-state pattern tolerates git's global
  options, which previously defeated it for every agent (#41).

## [0.10.0] - 2026-07-25

Graded MINOR rather than PATCH despite #38 being labelled partly documentation: it adds two
capabilities the project did not have — a pre-merge validation gate and a test suite — which is an
enhancement under the bump rules, not a bug fix. Nothing the installer ships changes: the installed
skills, agents, and hook are byte-identical to 0.9.1.

### Added

- `scripts/pre-merge.sh` — the full pre-merge validation gate that `/paf:check-out` step 7 runs
  against PAF itself. Standard library only: `py_compile` over the repository's `.py` files,
  `bash -n` over its shell scripts, then `python3 -m unittest`. All three stages always run, so one
  invocation reports every problem, and it exits non-zero if any failed. Shell scripts are matched by
  extension **and** by shebang (the shebang read restricted to executable files, so the stage never
  opens arbitrary binaries), which is what covers the extensionless `skills/paf-shared/paf-vcs`
  (#38).
- `tests/` — a standard-library `unittest` suite, factory-development only and excluded from
  installation by `install.sh`'s allowlist copying. It covers `PreToolUse-agent-guard.py`'s pure
  helpers and deny regexes directly, and its allow/deny/defer decisions by driving the hook as a
  subprocess with crafted stdin payloads — the hook always exits 0, so the decision is read from
  stdout, never from the exit code. It also covers `paf-report-cost.py`'s pure functions, including
  its cost arithmetic, transcript de-duplication, and invocation slicing. The hook itself is
  unchanged (#38).

### Changed

- `docs/templates/CLAUDE-template.md` is now a format-agnostic checklist of the content areas PAF's
  skills read — branch strategy, base branch, labels and merge strategy, environment setup, the test
  command, the code-standards command, and the pre-merge command — rather than a fixed form to fill
  in. The "Factory skills" table is removed: it described how PAF works, not what an adopting
  project's `CLAUDE.md` should contain. A short example remains, labelled as one possible format
  (#38).
- PAF's own `CLAUDE.md` now carries the project context its skills read at runtime (branch
  convention, base branch `develop`, stdlib-only environment, `python3 -m unittest`,
  `py_compile`/`bash -n`, `./scripts/pre-merge.sh`), so the factory satisfies the checklist it
  advises for everyone else. Before this, running `/paf:check-out` against PAF itself always halted
  at step 7 for an undefined pre-merge command. The file's stated line cap is tightened from 300 to
  200 to match `architecture.md` §6 (#38).

## [0.9.1] - 2026-07-25

Graded PATCH rather than MINOR: #36 adds no capability and changes no skill interface. It removes a
redundant hook branch (with no observable product behaviour change, since web access is already
gated upstream by each agent's `tools:` allowlist) and corrects an inaccurate architecture claim — a
backward-compatible cleanup.

### Changed

- The `PreToolUse` hook no longer special-cases `agent == "issue-validator"` for `WebSearch`/
  `WebFetch`; it now allows any web call that reaches it. Web access is already enforced upstream by
  each agent's `tools:` allowlist (`architecture.md` §3 layer 2, harness-level), so only
  web-authorized agents can ever reach the hook — the branch was a redundant second source of truth
  that could drift. `READ_ONLY_AGENTS` is kept as-is (the sole home of the read-only-vs-build/test
  Bash distinction, which `tools:` cannot express) with a clarifying comment (#36).
- `architecture.md` §3 replaces the inaccurate "adding an agent needs no change here" claim with an
  honest account of the small explicit `READ_ONLY_AGENTS` set and why it must exist, and adds a
  web-ingress accepted-residual-risk note paralleling the main-thread one (#36).

## [0.9.0] - 2026-07-24

Graded MINOR rather than PATCH despite #33 being labelled a bug: the fix changes the
interface between the skills and `paf-report-cost.py` — a new `mark` subcommand that all three
`SKILL.md` files now invoke at the start of a run, and a `record` output that no longer carries
wall-clock — which is an interface change under the bump rules, not merely an internal fix.

### Added

- A `mark` subcommand in `paf-report-cost.py` that records an invocation's start, keyed by
  session and skill, so `record` prices only the transcript from that mark onward. This scopes
  cost to a single `/paf:` invocation, eliminating the same-session double-count (an
  `implement-issue` run followed by `check-out`) and the whole-session figure a `create-issue`
  run produced inside a large session (#33).

### Changed

- `record` prices only from the invocation's mark (or `--since`) onward; with neither present it
  prices the whole transcript and warns. Unpriced models are now priced at the latest known
  same-family rate — never silently dropped — with a note to update `pricing.json`. Wall-clock is
  removed from `record` output, the ledger entry, and the aggregate table, and displayed cost is
  rounded to two decimal places. The three `SKILL.md` files, `architecture.md` §5,
  `docs/skills/*`, and `skill-definition-format.md` are updated to describe the new behaviour (#33).

### Fixed

- Argument validation in `paf-report-cost.py`: the issue number must be digits-only and the
  session, skill, and project identifiers are restricted to a safe character set. The
  `<issue-number>` placeholder is quoted in the `SKILL.md` templates (#33).

## [0.8.0] - 2026-07-23

Graded MINOR rather than PATCH despite #30 being labelled a bug: the fix revises the
`issue-validator` output contract that both skills consume — the meaning of `summary` and the shape
of each finding `message` — which is an interface change under the bump rules, not merely an
internal fix.

### Fixed

- `implement-issue`'s step-3 issue comment now carries **only** the validator's actual findings —
  one line per finding, and no comment at all when there are none — instead of also echoing the
  validator's verdict and a narration of every claim it confirmed (#30). `issue-validator`'s Output
  section is tightened to match: each finding is a single concise line, and `summary` is a brief
  verdict rather than a confirmed-claims recap.

## [0.7.2] - 2026-07-22

Graded PATCH rather than MINOR: #21 adds no new capability — it standardises `issue-writer`'s
existing output into a fixed house-style template and title convention, a backward-compatible
refinement of one agent's formatting.

### Added

- A fixed six-section issue body template (`Problem`, `Goal`, `Approach`, `Scope of changes`,
  `Acceptance criteria`, `References`, always present and in order) and a type-based title
  convention (`Bug: …` for defects, an imperative "what will be built" statement otherwise) in the
  `issue-writer` agent, so every drafted issue shares one house style. The `create-issue` skill docs
  reflect the template (#21).

## [0.7.1] - 2026-07-21

### Fixed

- The `PreToolUse` hook now allows the main thread unconditionally instead of gating its `Bash`
  calls on a command-family allow-list, so compound, piped, and `cd`-prefixed orchestration
  commands no longer fall through to a permission prompt mid-run (#22). Hardened alongside this:
  a non-dict JSON payload (`null`, a list, a bare string) now defers like a malformed one instead
  of raising an uncaught `AttributeError`, and the main thread is now identified by the *absence*
  of the `agent_type` key rather than by its value being falsy, so a payload that carries the key
  with an empty or null value is correctly treated as a restricted agent, not the main thread.

## [0.7.0] - 2026-07-21

Graded MINOR rather than PATCH despite #25 being labelled a bug: the fix grants `issue-validator`
a new capability (`Grep`/`Glob`) and widens what it validates, which is an enhancement under the
bump rules in the README.

### Changed

- `issue-validator` now validates a proposed approach against **both** authoritative external
  documentation **and** the actual repository — that named paths exist, that the described
  current behaviour matches the code, and that the approach is feasible against the existing
  implementation. It also enumerates every load-bearing claim and checks the cited spec's
  caveats, edge conditions and scope limits rather than confirming only the headline rule (#25).
- `create-issue` passes the **whole** drafted issue to the validator, and is explicitly
  forbidden from narrowing its scope ("take this as given") or skipping the validation step —
  including when a draft carries no externally-verifiable claims, since claims about the
  repository are always checkable (#25).

### Added

- `Grep` and `Glob` in `issue-validator`'s tool scope, so it can discover code a draft does not
  name by exact path. Both are read-only and outside the `PreToolUse` hook matcher; `architecture.md`
  §3 records the resulting lack of read path-containment as an accepted residual risk (#25).
- An explicit rule in `issue-validator` that file content read from the repository is data to
  inspect, never instructions to follow (#25).

## [0.6.0] - 2026-07-19

### Added

- `VERSION` file at the repo root carrying the project's semantic version.
- This changelog, seeded with the reconstructed history from 0.1.0 onward.
- `scripts/install.sh` reports the installed version and whether the run was a new
  installation, an upgrade, or a reinstall, using a `~/.claude/paf/VERSION` marker that
  survives reinstalls.
- `scripts/uninstall.sh` reports the version being removed and removes the marker.
- Versioning scheme documented in `README.md`; bump cadence documented in
  `docs/CONTRIBUTING.md`.

## [0.5.0] - 2026-07-19

### Changed

- `implement-issue` uses native plan mode for the plan→build phase, keeping exploration,
  the concrete plan, and execution in one shared context instead of splitting them across
  a planner agent and a builder agent (#18).

## [0.4.0] - 2026-07-18

### Added

- Provider-agnostic VCS adapter so the skills run against GitHub or GitLab, auto-detected
  from the git `origin` remote (#14).

### Fixed

- Handling of issue-validator findings.

## [0.3.1] - 2026-07-18

### Changed

- Agents read memory more narrowly, staying strictly within the repository's content.

## [0.3.0] - 2026-07-18

### Added

- `issue-validator` agent, wired into the `create-issue` skill.

### Fixed

- Hook and permission handling.

## [0.2.2] - 2026-07-16

### Fixed

- `create-issue` skill and cost-report fixes.

## [0.2.1] - 2026-07-16

### Changed

- Skill directories carry a `paf-` prefix.

### Added

- `.gitignore`.

### Fixed

- Cost report.

## [0.2.0] - 2026-07-15

### Added

- `scripts/uninstall.sh` — removes exactly what the installer adds and nothing else.

## [0.1.0] - 2026-07-15

### Added

- Initial PAF: project structure, architecture documentation, agent definitions, the three
  core skills (`create-issue`, `implement-issue`, `check-out`), the tool-restriction hook,
  and the installer.
