# review

Human-facing documentation for the `review` skill. The operational definition is [`skills/paf-review/SKILL.md`](../../skills/paf-review/SKILL.md). This file explains how the skill works and is not loaded by Claude at run time.

## Purpose

Give an MR/PR you review — usually someone else's — the same review PAF gives its own changes: check it out locally, run the PAF review agents on it, check it against its issue, and post the findings you keep back to the MR/PR. When you keep none, it runs the project's full pre-merge validation and then walks you through manual test cases one at a time, so a success comment means the tests pass and the change works in use. Re-runs after the author's fixes know the earlier review threads, so they do not repeat what was already raised. `review` is a **helper skill**: you invoke it yourself and it sits outside the feature pipeline.

## How to invoke

With a clean working tree, run:

```
/paf:review <mr-number> [issue-number]
```

The MR/PR number is mandatory. The issue number is optional: without it, the skill uses the issue the MR/PR closes when there is exactly one. Works on GitHub and GitLab, detected from the `origin` remote.

Re-run it only after the author has resolved all earlier threads: the gate lists only the new findings. A finding posted as a plain PR comment on GitHub cannot be resolved; the reviewers read it, and the replies under it, to judge whether it is still open.

## What it posts

- **Findings kept** → each kept finding is its own comment thread, reading `**[<area>]** <message>` — the severity is not posted. Findings that different reviewers raise on the same location with the same fix are one finding, tagged with every area that raised it (`**[simplification, conformance]** <message>`). A finding whose location is a line or a range the MR/PR adds becomes an inline comment on that line or range. Every other one is its own thread: on GitHub a file-level comment when its file is in the PR, otherwise a plain PR comment; on GitLab a discussion thread with no position — led by its location when it has one. No review state and no summary comment are posted: nothing requests changes, and it is never an approval. On GitHub each comment is posted on its own, and a rejected one stops the post, naming the findings that went up and those that did not; on GitLab the comments are draft notes published together, so nothing is visible until all are created.
- **Nothing kept, pre-merge validation fails** → one finding in area `pre-merge`, quoting which check failed and the failing tests, posted the same way, as a general thread. No gate and no walkthrough.
- **Nothing kept, a manual test case fails** → one finding in area `manual-test` per failed case — its steps, the expected result and what you observed — posted the same way, each as a general thread.
- **Nothing kept, pre-merge passes and every case passes** → a success comment on the MR/PR: a short checklist with one `<stage> -> OK` line per stage the run performed (code review, pre-merge, manual tests; a stage run only in part says so in a short parenthesis), one short line per passed test case, and `Looks good to me, approved.` It is a comment only: you approve by hand.

## How it works

1. **Start.** Marks its cost, checks the arguments and the `claude` CLI, and stops without changing anything when the working tree is not clean.
2. **Read the MR/PR.** `paf-vcs view-change-request` gives the target branch and the issues the MR/PR closes — the platform's closing references, or, when it has none, the closing keywords in the description. An issue argument wins; otherwise exactly one closing issue is used; otherwise the review runs without a fulfilment check.
3. **Check out.** `paf-vcs checkout-change-request` fetches the MR/PR head — forks included — into the local branch `review/<n>` (reset when it already exists) and switches to it. The review base is the merge base of the head and the target branch. `review/<n>` stays checked out when the skill ends. It holds the MR/PR author's code, untrusted: Claude Code applies that branch's project settings (hooks included) and agents to the reviewers and to your own running session, and to your next one. Look at `.claude/` before you run this skill on an MR/PR you do not trust. The switch never overwrites an ignored local file (such as `.env`); it stops instead. Why: [`architecture.md` §5](../architecture.md#reviewing-an-existing-mrpr-review).
4. **Review input.** A helper writes one file under `~/.claude/paf/review-input/` (never in the project): the issue, the created files, the change manifest, and the MR/PR's earlier review threads — comments, replies and resolved state — and, on GitHub, its plain PR comments. Reviewers do not repeat a finding an open thread already raises, and do not re-raise one the author answered unless the answer is wrong.
5. **Review.** The five review agents run in parallel; `quality-assurer` runs with them when an issue is known. Each finding's area is the agent that raised it. Every agent is told how to write a finding that is posted as a comment: exactly one repository-root location (`path:line` or `path:start-end`, on lines the change adds), one finding per place, a message written to the MR/PR author with no path or line in it, and a plain code block with the fix when one applies. Findings from different agents on the identical location with the same fix are combined into one entry: one original message, unchanged, the higher severity, and every raising area listed.
6. **Gate.** You get a numbered list of the entries — areas, severity, location, one line each; a combined finding is one entry, and one answer covers it — and answer `post all`, `drop <numbers>` or `post none`. The MR/PR is clean only when nothing is kept.
7. **Pre-merge validation** (clean review only). Runs the project's full pre-merge command from the project instructions. If the command cannot run at all (not found, environment not running), the run stops with nothing posted. Failed tests named in its output are re-run once each on their own, with the project's test command, as a flakiness check; when they all pass, pre-merge counts as passed. Any other failure (lint, a test that fails again, output that names no test) is posted as a `pre-merge` finding and the run ends.
8. **Manual-test walkthrough.** Derives test cases from the issue's acceptance criteria — or the MR/PR description when there is no issue — and the diff. Before a case that needs data, it creates the data through the project's own code (framework shell, fixtures or seed files, management commands or CLI, test factories — worked out from the repository on each run, never raw SQL) and puts the IDs, logins and URLs into the steps. It asks you about one case at a time; answer `passed` or `failed: <what you saw>`. A failed case is noted and the walkthrough goes on. At the end it removes every record it created, newest first, and reports any it could not remove; data the application created while you tested stays.
9. **Post.** Each kept finding, or each failed case, as its own thread; or the success comment, a checklist of the stages performed and the passed cases.
10. **Output.** A short result overview, then the cost.

`review` never edits the MR/PR's code and never runs the project's auto-fix command: it reports on the MR/PR as the author left it. The pre-merge validation and the data creation run the MR/PR author's code on your machine. Why: [`architecture.md` §5](../architecture.md#reviewing-an-existing-mrpr-review).

Any other failure stops the run with a `Result: failure` block; nothing is posted, except that on GitHub a post that fails part-way leaves the findings already posted up, and the block names them.

## Agents used

| Agent | Step | Role |
|-------|------|------|
| [`senior-engineer-reviewer`](../../agents/senior-engineer-reviewer.md) | 5 | Functional correctness and performance — area `bug`. |
| [`code-simplifier`](../../agents/code-simplifier.md) | 5 | Unnecessary complexity — area `simplification`. |
| [`security-engineer`](../../agents/security-engineer.md) | 5 | Security — area `security`. |
| [`test-coverage-reviewer`](../../agents/test-coverage-reviewer.md) | 5 | Meaningful test coverage — area `test-coverage`. |
| [`conformance-reviewer`](../../agents/conformance-reviewer.md) | 5 | Project rules, framework features, helpers, patterns — area `conformance`. |
| [`quality-assurer`](../../agents/quality-assurer.md) | 5, only with an issue | Checks the change against the issue's acceptance criteria — area `issue-fulfilment`. |

## Human interception points

- **The findings gate** — the numbered findings list, with `AskUserQuestion`, before anything is posted. No answer stops the run with nothing posted.
- **The walkthrough** — one `AskUserQuestion` per manual test case, the next case only after you answer. No answer removes the records the skill created, then stops the run with nothing posted.
- A stop ends the run with a message; settle it and re-run `/paf:review`.

## Orchestration

```text
/paf:review <mr> [issue]
     |
     v
  [skill] mark cost; args, claude CLI, clean tree --fail--> stop, nothing changed
     |
     v
  [skill] paf-vcs view-change-request  -> target, closing issues -> issue or none
     |
     v
  [skill] paf-vcs checkout-change-request  -> review/<mr>, review base
     |
     v
  [skill] paf-review-input.py write --change-request  -> review input file
     |
     v
  [agent] 5 reviewers (+ quality-assurer with an issue), in parallel
     |
     v
  [human] numbered findings: post all / drop <numbers> / post none
     |                                   |
     |  something kept                   v  nothing kept
     |                          [skill] full pre-merge validation
     |                                  (failed tests re-run once each)
     |                                   |
     |<------------- fails --------------+
     |                                   v  passes
     |                          [skill+human] walkthrough, one case at a time
     |                                  (test data in, cleaned up after)
     |                                   |
     |<--------- a case failed ----------+
     v                                   v  every case passed
  [skill] paf-vcs post-review          [skill] paf-vcs comment-change-request
     |      (one thread per finding)        |      (success comment: stage checklist + cases)
     v                                      v
  [skill] result overview, then cost
```

Legend: `[skill]` = work the skill does itself in the main thread; `[agent]` = a subagent; `[human]` = you. The diagram reads top to bottom.

## Cost reporting

The run reports its cost like any skill that invokes agents, priced from its start mark onward, and prints it last — on a stop too. It is not added to any feature ledger: a review is not a feature of this repository's pipeline, so `/paf:check-out` would never total it. How it is priced: [`paf-report-cost.py`](../../skills/paf-shared/paf-report-cost.py); design rationale: [`architecture.md` §5](../architecture.md#reviewing-an-existing-mrpr-review).

## Related files

- [`skills/paf-review/SKILL.md`](../../skills/paf-review/SKILL.md): the skill.
- [`skills/paf-shared/paf-vcs`](../../skills/paf-shared/paf-vcs): the `view-change-request`, `checkout-change-request`, `list-review-threads`, `post-review` and `comment-change-request` verbs.
- [`skills/paf-shared/paf-review-input.py`](../../skills/paf-shared/paf-review-input.py): the reviewers' input file, with `--change-request` for the review threads.
- [`scripts/install.sh`](../../scripts/install.sh): lists it under Helper skills.
