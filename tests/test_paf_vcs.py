"""Tests for skills/paf-shared/paf-vcs.

The adapter is Bash, so every test runs the shipped script as a SUBPROCESS and
asserts on its stdout, stderr, and exit code — the same process-boundary seam
`tests/test_agent_guard.py` uses for the hook.

No network: `gh`/`glab` are replaced by a stub that records each call (argv, the
stdin it received, and whether that stdin was `/dev/null`) and answers with canned
output. The PATH is hermetic — a tools dir symlinking only the externals the
adapter needs, plus the stub dir — because the real `gh`/`glab` are commonly
installed beside `bash` (e.g. `/opt/homebrew/bin`), so prepending a stub dir to the
ambient PATH could never prove the "CLI not installed" path.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.support import PAF_VCS

# The externals paf-vcs (and its `#!/usr/bin/env bash` shebang) runs. Nothing else
# is on the PATH the script sees.
TOOLS = ("bash", "git", "sed", "grep", "tail", "cat", "python3")

# The stub is a Python script run through a `#!/bin/sh` exec wrapper, so no
# interpreter path is ever baked into a shebang (spaces / length limits).
STUB_WRAPPER = '#!/bin/sh\nexec "$PAF_STUB_PYTHON" "$PAF_STUB_SCRIPT" "$@"\n'

STUB = """
import json, os, stat, sys

def is_devnull(fd):
    st = os.fstat(fd)
    return stat.S_ISCHR(st.st_mode) and st.st_rdev == os.stat("/dev/null").st_rdev

devnull = is_devnull(0)
data = sys.stdin.buffer.read().decode("utf-8")  # bytes, so carriage returns are kept
with open(os.environ["PAF_STUB_LOG"], "a") as log:
    log.write(json.dumps({"argv": sys.argv[1:], "stdin": data, "stdin_is_devnull": devnull}) + "\\n")
api_answers = json.loads(os.environ.get("PAF_STUB_API_RESPONSES", "{}"))
for endpoint, (answer, answer_rc) in api_answers.items():
    # The epic verbs make several api calls: each endpoint can get its own answer.
    if sys.argv[1:2] == ["api"] and endpoint in sys.argv[2:]:
        if isinstance(answer, list):
            # A list answers the endpoint's calls in order (the last one repeats).
            with open(os.environ["PAF_STUB_LOG"]) as log:
                seen = sum(1 for line in log if endpoint in json.loads(line)["argv"])
            answer = answer[min(seen, len(answer)) - 1]
            if isinstance(answer_rc, list):
                answer_rc = answer_rc[min(seen, len(answer_rc)) - 1]
        sys.stdout.write(answer)
        sys.exit(answer_rc)
if sys.argv[1:3] == ["issue", "view"] and "PAF_STUB_VIEW_OUTPUT" in os.environ:
    # edit-issue reads the issue first: its view call gets its own answer.
    sys.stdout.write(os.environ["PAF_STUB_VIEW_OUTPUT"])
    sys.exit(int(os.environ.get("PAF_STUB_VIEW_RC", "0")))
if sys.argv[1:2] == ["api"] and any(a.startswith("namespaces/") for a in sys.argv[2:]) \\
        and "PAF_STUB_NAMESPACE_OUTPUT" in os.environ:
    # check-epic reads the namespace first: that call gets its own answer.
    sys.stdout.write(os.environ["PAF_STUB_NAMESPACE_OUTPUT"])
    sys.exit(int(os.environ.get("PAF_STUB_NAMESPACE_RC", "0")))
if sys.argv[1:3] == ["auth", "status"]:
    # An unscoped probe checks every configured instance, so a failing other host fails it.
    if sys.argv[1:] == ["auth", "status"] and os.environ.get("PAF_STUB_OTHER_HOST_FAILS"):
        sys.exit(1)
    sys.exit(int(os.environ.get("PAF_STUB_AUTH_RC", "0")))
sys.stdout.write(os.environ.get("PAF_STUB_OUTPUT", ""))
sys.stderr.write(os.environ.get("PAF_STUB_STDERR", ""))
sys.exit(int(os.environ.get("PAF_STUB_RC", "0")))
"""

GITHUB = "https://github.com/o/r.git"
GITLAB = "https://gitlab.com/o/r.git"
ORIGINS = {"gh": GITHUB, "glab": GITLAB}
# The auth probe each provider CLI must receive: glab is scoped to gitlab.com.
AUTH_ARGV = {"gh": ["auth", "status"], "glab": ["auth", "status", "--hostname", "gitlab.com"]}
# The `-R` value every glab call gets for the GITLAB origin.
GLAB_REPO = "https://gitlab.com/o/r"
BRANCH = "feature/7-x"

# A body that would break any quoting/word-splitting/expansion mistake: quotes,
# command substitution in both syntaxes, a glob, a leading flag, several lines.
NASTY_BODY = "line one\n\"double\" 'single' $(id) `id` *\n--repo evil/x\n\nlast line"
NASTY_TITLE = "--repo evil/x; rm -rf / $(id)"

ISSUE_URL = {"gh": "https://github.com/o/r/issues/42", "glab": "https://gitlab.com/o/r/-/issues/42"}
CHANGE_URL = {"gh": "https://github.com/o/r/pull/17", "glab": "https://gitlab.com/o/r/-/merge_requests/17"}
CREATE_URL = {"create-issue": ISSUE_URL, "create-change-request": CHANGE_URL}
CREATE_VERBS = tuple(CREATE_URL)


def glab_mr_argv(project_id):
    """The glab argv that creates an MR through the REST API for `project_id`."""
    return ["api", "--hostname", "gitlab.com", "--method", "POST",
            "-H", "Content-Type: application/json",
            f"projects/{project_id}/merge_requests", "--input", "-"]


def mr_json(iid=17, url=CHANGE_URL["glab"], description="body", **extra):
    """A create-MR API response, compact as glab prints it when piped."""
    return json.dumps({"iid": iid, "web_url": url, "description": description, **extra})


def is_glab_mr(provider, verb):
    return provider == "glab" and verb == "create-change-request"

STDIN_VERBS = ("create-issue", "comment-issue", "create-change-request")

# Minimal valid arguments per verb. Every verb that touches a provider is here.
SIMPLE_ARGS = {
    "auth-status": (),
    "create-issue": ("--title", "T"),
    "view-issue": ("61",),
    "comment-issue": ("61",),
    "list-labels": (),
    "create-change-request": ("--base", "develop", "--title", "T"),
}

# The epic verbs, kept apart from SIMPLE_ARGS because they neither pass `-R` nor
# follow the issue/MR output tables; the provider-detection loops cover them too.
EPIC_ARGS = {
    "check-epic": (),
    "create-epic": ("--title", "T"),
    "view-epic": ("6",),
    "add-to-epic": ("6", "42"),
}
# The MR/PR verbs of a review; the provider-detection loops cover them too.
MR_ARGS = {
    "view-change-request": ("7",),
    "checkout-change-request": ("7", "--target", "develop"),
    "list-review-threads": ("7",),
    "post-review": ("7", "--base", "HEAD"),
    "comment-change-request": ("7",),
}
PROVIDER_VERB_ARGS = {**SIMPLE_ARGS, **EPIC_ARGS, **MR_ARGS}

# The verbs whose glab call is told the project with `-R` (MR creation uses the API instead).
GLAB_REPO_VERBS = [v for v in SIMPLE_ARGS if v not in ("auth-status", "create-change-request")]
GLAB_PROJECT_VERBS = GLAB_REPO_VERBS + ["create-change-request"]

# verb -> (full-featured args, the exact argv each provider CLI must receive).
CASES = {
    "create-issue": (
        ("--title", NASTY_TITLE, "--label", "bug", "--label", "two words"),
        {
            "gh": ["issue", "create", "--title", NASTY_TITLE, "--body-file", "-",
                   "--label", "bug", "--label", "two words"],
            "glab": ["issue", "create", "-R", GLAB_REPO, "--yes", "--title", NASTY_TITLE,
                     "--description", NASTY_BODY, "--label", "bug", "--label", "two words"],
        },
    ),
    "view-issue": (("61",), {"gh": ["issue", "view", "61"],
                            "glab": ["issue", "view", "-R", GLAB_REPO, "61"]}),
    "comment-issue": (
        ("61",),
        {
            "gh": ["issue", "comment", "61", "--body-file", "-"],
            "glab": ["issue", "note", "-R", GLAB_REPO, "61", "--message", NASTY_BODY],
        },
    ),
    "list-labels": ((), {"gh": ["label", "list"], "glab": ["label", "list", "-R", GLAB_REPO]}),
    "create-change-request": (
        ("--base", "develop", "--title", NASTY_TITLE),
        {
            "gh": ["pr", "create", "--base", "develop", "--title", NASTY_TITLE, "--body-file", "-"],
            "glab": glab_mr_argv("o%2Fr"),
        },
    ),
}


class VcsRunner:
    """Builds the hermetic sandbox and runs paf-vcs inside it. A mixin, so a
    TestCase built on it does not re-run another TestCase's tests."""

    def setUp(self):
        self.fresh()

    def fresh(self):
        """A brand-new sandbox; the previous one (if any) is removed first.
        Call it per subTest iteration instead of re-running setUp()."""
        previous = getattr(self, "_tmp", None)
        if previous is not None:
            previous.cleanup()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = os.path.realpath(self._tmp.name)
        self.tools = self._mkdir("tools")
        self.stubs = self._mkdir("stubs")
        self.home = self._mkdir("home")
        self.repo = self._mkdir("repo")
        self.log = os.path.join(self.root, "calls.jsonl")
        self.stub_script = os.path.join(self.root, "stub.py")
        for tool in TOOLS:
            real = shutil.which(tool)
            if real is None:
                self.skipTest(f"{tool} not found on PATH")
            os.symlink(real, os.path.join(self.tools, tool))
        self.stub_env = {}
        self.git("init", "-q", "-b", "main")

    def _mkdir(self, name):
        path = os.path.join(self.root, name)
        os.mkdir(path)
        return path

    def env(self):
        env = {
            "PATH": f"{self.stubs}{os.pathsep}{self.tools}",
            "HOME": self.home,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CEILING_DIRECTORIES": self.root,
            "PAF_STUB_LOG": self.log,
            "PAF_STUB_PYTHON": sys.executable,
            "PAF_STUB_SCRIPT": self.stub_script,
        }
        env.update(self.stub_env)
        return env

    def git(self, *args, cwd=None):
        subprocess.run(
            ["git", *args], cwd=cwd or self.repo, env={**self.env(), "PATH": self.tools},
            check=True, capture_output=True,
        )

    def set_origin(self, url):
        self.git("remote", "add", "origin", url)

    def use(self, provider, origin=None):
        """Origin on the provider's host (or `origin`), its CLI stubbed, a named
        branch checked out."""
        self.provider = provider
        self.set_origin(origin or ORIGINS[provider])
        self.install_stub(provider)
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com",
                 "commit", "-q", "--allow-empty", "-m", "init")
        self.git("checkout", "-q", "-b", BRANCH)

    def install_stub(self, name):
        with open(self.stub_script, "w") as f:
            f.write(STUB)
        path = os.path.join(self.stubs, name)
        with open(path, "w") as f:
            f.write(STUB_WRAPPER)
        os.chmod(path, 0o755)

    def vcs(self, *args, stdin="", cwd=None):
        return subprocess.run(
            [str(PAF_VCS), *args], cwd=cwd or self.repo, input=stdin,
            capture_output=True, text=True, env=self.env(),
        )

    def run_verb(self, provider, verb, args=None, stdin="body", output=None, origin=None, **stub_env):
        """`use(provider, origin)` then run `verb`. Create verbs get a valid URL as stdout
        unless `output` is given; `stub_env` sets further PAF_STUB_* variables."""
        self.use(provider, origin)
        if output is None:
            if is_glab_mr(provider, verb):
                output = mr_json()
            else:
                output = CREATE_URL[verb][provider] + "\n" if verb in CREATE_VERBS else ""
        self.stub_env["PAF_STUB_OUTPUT"] = output
        self.stub_env.update(stub_env)
        return self.vcs(verb, *(SIMPLE_ARGS[verb] if args is None else args), stdin=stdin)

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(line) for line in f]

    def provider_call(self):
        """The single non-auth call; the auth probe must precede it."""
        calls = self.calls()
        self.assertEqual(len(calls), 2, calls)
        self.assertEqual(calls[0]["argv"], AUTH_ARGV[self.provider])
        return calls[1]

    def assertFailed(self, proc, fragment, code=1):
        self.assertEqual(proc.returncode, code, proc.stderr)
        self.assertIn(fragment, proc.stderr)


class ProviderDetectionTests(VcsRunner, unittest.TestCase):
    def detect(self, url):
        self.set_origin(url)
        self.install_stub("gh")
        self.install_stub("glab")
        return self.vcs("provider")

    def test_supported_hosts_in_every_remote_shape(self):
        for host, provider in (("github.com", "gh"), ("ssh.github.com", "gh"),
                               ("gitlab.com", "glab"), ("altssh.gitlab.com", "glab")):
            for url in (
                f"https://{host}/o/r.git",
                f"git@{host}:o/r.git",
                f"ssh://git@{host}/o/r",
                f"ssh://git@{host}:22/o/r",
                f"ssh://git@{host}:443/o/r.git",
                f"https://user:tok@{host}/o/r",
            ):
                with self.subTest(url=url):
                    self.fresh()
                    proc = self.detect(url)
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(proc.stdout, f"{provider}\n")
                    # `provider` only reads the remote; it never touches a CLI.
                    self.assertEqual(self.calls(), [])

    def test_lookalike_hosts_are_rejected_not_substring_matched(self):
        for host in ("notgithub.com", "github.com.evil.example", "gitlab.com.evil.example",
                     "evilgitlab.com", "example.com", "ssh.github.com.evil.example",
                     "altssh.gitlab.com.evil.example", "evilssh.github.com", "altssh.github.com",
                     "ssh.gitlab.com"):
            with self.subTest(host=host):
                self.fresh()
                proc = self.detect(f"https://{host}/o/r.git")
                self.assertFailed(proc, f"unsupported VCS host '{host}'")
                self.assertEqual(proc.stdout, "")

    def test_userinfo_path_and_case_spoofs_are_rejected(self):
        for url, host in (
            ("https://github.com@evil.example/o/r", "evil.example"),
            ("https://github.com:x@evil.example/o/r", "evil.example"),
            ("https://evil.example/github.com/o/r", "evil.example"),
            ("https://evil.example:443/github.com", "evil.example"),
            ("/tmp/github.com/o/r", ""),  # a local path has no host at all
            ("https://GitHub.com/o/r", "GitHub.com"),  # host match is case-sensitive
        ):
            with self.subTest(url=url):
                self.fresh()
                proc = self.detect(url)
                self.assertFailed(proc, f"unsupported VCS host '{host}'")
                self.assertEqual(proc.stdout, "")

    def test_ssh_host_alias_is_rejected(self):
        proc = self.detect("work-gl:group/repo")
        self.assertFailed(proc, "unsupported VCS host 'work-gl'")
        self.assertEqual(proc.stdout, "")

    def test_unsupported_host_is_rejected_by_every_provider_verb(self):
        for verb, args in PROVIDER_VERB_ARGS.items():
            with self.subTest(verb=verb):
                self.fresh()
                self.set_origin("git@github.com.evil.example:o/r.git")
                self.install_stub("gh")
                proc = self.vcs(verb, *args, stdin="body")
                self.assertFailed(proc, "unsupported VCS host 'github.com.evil.example'")
                self.assertEqual(self.calls(), [])

    def test_missing_origin_is_rejected_by_every_provider_verb(self):
        for verb, args in PROVIDER_VERB_ARGS.items():
            with self.subTest(verb=verb):
                self.fresh()
                self.install_stub("gh")
                proc = self.vcs(verb, *args, stdin="body")
                self.assertFailed(proc, "'origin' remote")
                self.assertEqual(self.calls(), [])

    def test_credentials_in_remote_never_reach_stderr(self):
        proc = self.detect("https://user:SECRET-TOKEN@example.com/o/r.git")
        self.assertFailed(proc, "unsupported VCS host 'example.com'")
        self.assertNotIn("SECRET-TOKEN", proc.stderr)

    def test_no_origin_remote(self):
        self.install_stub("gh")
        proc = self.vcs("provider")
        self.assertFailed(proc, "'origin' remote")

    def test_not_a_git_repository(self):
        outside = self._mkdir("outside")
        proc = self.vcs("provider", cwd=outside)
        self.assertFailed(proc, "'origin' remote")


class ArgvTests(VcsRunner, unittest.TestCase):
    """The exact argv composed for each provider, per verb."""

    def test_every_verb_for_both_providers(self):
        for verb, (args, per_provider) in CASES.items():
            for provider, argv in per_provider.items():
                with self.subTest(verb=verb, provider=provider):
                    self.fresh()
                    proc = self.run_verb(provider, verb, args, stdin=NASTY_BODY)
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(self.provider_call()["argv"], argv)

    def test_auth_status(self):
        for provider in ("gh", "glab"):
            with self.subTest(provider=provider):
                self.fresh()
                self.use(provider)
                proc = self.vcs("auth-status")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout, f"provider: {provider} (authenticated)\n")
                self.assertEqual([c["argv"] for c in self.calls()], [AUTH_ARGV[self.provider]])

    def test_create_issue_without_labels_adds_no_label_flag(self):
        for provider in ("gh", "glab"):
            with self.subTest(provider=provider):
                self.fresh()
                proc = self.run_verb(provider, "create-issue")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertNotIn("--label", self.provider_call()["argv"])


class RepoResolutionTests(VcsRunner, unittest.TestCase):
    """glab is always told the project via `-R`; gh never is."""

    def test_every_glab_verb_gets_the_gitlab_url_of_the_origin_project(self):
        for origin in (
            "git@gitlab.com:g/sub/r.git",
            "https://user:SECRET@gitlab.com/g/sub/r.git",
            "ssh://git@altssh.gitlab.com:443/g/sub/r.git",
            "git@altssh.gitlab.com:g/sub/r",
            "https://gitlab.com/g/sub/r/",
            "https://gitlab.com/g/sub/r.git/",
            "ssh://git@gitlab.com:22/g/sub/r.git",
            "git@gitlab.com:/g/sub/r.git",
        ):
            for verb in GLAB_REPO_VERBS:
                with self.subTest(origin=origin, verb=verb):
                    self.fresh()
                    proc = self.run_verb("glab", verb, origin=origin)
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    argv = self.provider_call()["argv"]
                    self.assertEqual(argv[2:4], ["-R", "https://gitlab.com/g/sub/r"], argv)
                    self.assertNotIn("SECRET", json.dumps(argv))
            with self.subTest(origin=origin, verb="create-change-request"):
                self.fresh()
                proc = self.run_verb("glab", "create-change-request", origin=origin)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                argv = self.provider_call()["argv"]
                self.assertEqual(argv, glab_mr_argv("g%2Fsub%2Fr"))
                self.assertNotIn("-R", argv)
                self.assertNotIn("SECRET", json.dumps(argv))

    def test_origin_without_a_project_path_fails_before_calling_glab(self):
        for origin in ("https://gitlab.com/", "https://gitlab.com", "git@gitlab.com:"):
            for verb in GLAB_PROJECT_VERBS:
                with self.subTest(origin=origin, verb=verb):
                    self.fresh()
                    proc = self.run_verb("glab", verb, origin=origin)
                    self.assertFailed(proc, "could not read the project path from the origin remote")
                    self.assertEqual([c["argv"] for c in self.calls()], [AUTH_ARGV[self.provider]])

    def test_mr_creation_rejects_a_project_path_gitlab_cannot_have(self):
        for origin in ("git@gitlab.com:r.git", "https://gitlab.com/r", "git@gitlab.com:g/r r.git",
                       "git@gitlab.com:g/r%2Fx.git", "git@gitlab.com:g/r?x", "git@gitlab.com:g//r",
                       "git@gitlab.com:g/r#x", "git@gitlab.com:g/$(id)"):
            with self.subTest(origin=origin):
                self.fresh()
                proc = self.run_verb("glab", "create-change-request", origin=origin)
                self.assertFailed(proc, "is not a gitlab.com project path")
                self.assertEqual([c["argv"] for c in self.calls()], [AUTH_ARGV[self.provider]])
                self.assertEqual(proc.stdout, "")

    def test_issue_verbs_do_not_validate_the_project_path(self):
        for verb in GLAB_REPO_VERBS:
            with self.subTest(verb=verb):
                self.fresh()
                proc = self.run_verb("glab", verb, origin="git@gitlab.com:r.git")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(self.provider_call()["argv"][2:4], ["-R", "https://gitlab.com/r"])

    def test_gh_argv_is_unchanged_on_the_port_443_host(self):
        for verb, (args, per_provider) in CASES.items():
            with self.subTest(verb=verb):
                self.fresh()
                proc = self.run_verb("gh", verb, args, NASTY_BODY, origin="ssh://git@ssh.github.com:443/o/r.git")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(self.provider_call()["argv"], per_provider["gh"])


class StdinPlumbingTests(VcsRunner, unittest.TestCase):
    def test_body_goes_to_stdin_for_gh_and_glab_mrs_and_to_argv_for_glab_issues(self):
        for provider in ("gh", "glab"):
            for verb in STDIN_VERBS:
                with self.subTest(provider=provider, verb=verb):
                    self.fresh()
                    proc = self.run_verb(provider, verb, stdin=NASTY_BODY)
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    call = self.provider_call()
                    if is_glab_mr(provider, verb):
                        self.assertEqual(json.loads(call["stdin"])["description"], NASTY_BODY)
                        self.assertFalse(call["stdin_is_devnull"])
                        self.assertNotIn(NASTY_BODY, call["argv"])
                    elif provider == "gh":
                        self.assertEqual(call["stdin"], NASTY_BODY)
                        self.assertFalse(call["stdin_is_devnull"])
                        self.assertNotIn(NASTY_BODY, call["argv"])  # kept off argv
                    else:
                        self.assertIn(NASTY_BODY, call["argv"])
                        self.assertEqual(call["stdin"], "")
                        self.assertTrue(call["stdin_is_devnull"])

    def test_trailing_newlines_of_the_body_are_stripped(self):
        sent = "keep\n\nmid\n\n\n"
        kept = "keep\n\nmid"
        for provider in ("gh", "glab"):
            for verb in STDIN_VERBS:
                with self.subTest(provider=provider, verb=verb):
                    self.fresh()
                    proc = self.run_verb(provider, verb, stdin=sent)
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    call = self.provider_call()
                    if is_glab_mr(provider, verb):
                        self.assertEqual(json.loads(call["stdin"])["description"], kept)
                    elif provider == "gh":
                        self.assertEqual(call["stdin"], kept)
                    else:
                        self.assertIn(kept, call["argv"])
                        self.assertNotIn(sent, call["argv"])

    def test_read_only_verbs_and_auth_probe_read_devnull(self):
        for provider in ("gh", "glab"):
            for verb in ("view-issue", "list-labels"):
                with self.subTest(provider=provider, verb=verb):
                    self.fresh()
                    proc = self.run_verb(provider, verb, stdin="must not be forwarded")
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    for call in self.calls():
                        self.assertTrue(call["stdin_is_devnull"], call)

    def test_missing_stdin_fails_instead_of_hanging(self):
        try:
            primary, replica = os.openpty()
        except (AttributeError, OSError) as exc:
            self.skipTest(f"no pty available: {exc}")
        self.addCleanup(os.close, primary)
        self.addCleanup(os.close, replica)
        for verb in (*STDIN_VERBS, "create-epic", "post-review", "comment-change-request"):
            with self.subTest(verb=verb):
                self.fresh()
                self.use("gh")
                proc = subprocess.run(
                    [str(PAF_VCS), verb, *PROVIDER_VERB_ARGS[verb]], cwd=self.repo, stdin=replica,
                    capture_output=True, text=True, env=self.env(), timeout=10,
                )
                self.assertFailed(proc, f"{verb}: expected content on stdin")
                self.assertEqual(self.calls(), [])


class OutputContractTests(VcsRunner, unittest.TestCase):
    def test_create_verbs_print_number_url_separator_then_raw_output(self):
        for provider in ("gh", "glab"):
            for verb, number in (("create-issue", "42"), ("create-change-request", "17")):
                if is_glab_mr(provider, verb):
                    continue  # GitLabMergeRequestTests
                with self.subTest(provider=provider, verb=verb):
                    self.fresh()
                    url = CREATE_URL[verb][provider]
                    raw = f"Creating in o/r\n\n{url}\n"
                    proc = self.run_verb(provider, verb, output=raw)
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(proc.stdout, f"NUMBER={number}\nURL={url}\n---\n{raw}")

    def test_url_printed_only_on_stderr_is_still_found(self):
        for provider in ("gh", "glab"):
            for verb, number in (("create-issue", "42"), ("create-change-request", "17")):
                if is_glab_mr(provider, verb):
                    continue  # only the API response on stdout is read
                with self.subTest(provider=provider, verb=verb):
                    self.fresh()
                    url = CREATE_URL[verb][provider]
                    proc = self.run_verb(provider, verb, output="", PAF_STUB_STDERR=f"Created {url}\n")
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(proc.stdout, f"NUMBER={number}\nURL={url}\n---\nCreated {url}\n")

    def test_last_url_in_output_wins(self):
        decoy = "https://github.com/o/r/issues/1"
        proc = self.run_verb("gh", "create-issue", output=f"see {decoy}\n{ISSUE_URL['gh']}\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(proc.stdout.startswith(f"NUMBER=42\nURL={ISSUE_URL['gh']}\n---\n"))

    def test_glab_work_items_issue_url_is_recognised(self):
        url = "https://gitlab.com/o/r/-/work_items/42"
        raw = f"Creating issue in o/r\n\n{url}\n"
        proc = self.run_verb("glab", "create-issue", output=raw)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, f"NUMBER=42\nURL={url}\n---\n{raw}")

    def test_output_without_url_fails_without_guessing(self):
        for provider in ("gh", "glab"):
            for verb in CREATE_VERBS:
                if is_glab_mr(provider, verb):
                    continue  # GitLabMergeRequestTests
                with self.subTest(provider=provider, verb=verb):
                    self.fresh()
                    proc = self.run_verb(provider, verb, output="created, but no link printed\n")
                    self.assertFailed(proc, "the provider CLI reported success")
                    self.assertIn("probably created", proc.stderr)
                    self.assertIn("before re-posting", proc.stderr)
                    self.assertNotIn("NUMBER=", proc.stdout)
                    self.assertNotIn("URL=", proc.stdout)

    def test_cli_failure_surfaces_output_and_its_exit_status(self):
        for provider in ("gh", "glab"):
            for verb in CREATE_VERBS:
                for channel in ("PAF_STUB_OUTPUT", "PAF_STUB_STDERR"):
                    with self.subTest(provider=provider, verb=verb, channel=channel):
                        self.fresh()
                        text = f"boom {CREATE_URL[verb][provider]}\n"
                        stub = {"PAF_STUB_OUTPUT": "", "PAF_STUB_STDERR": "", channel: text}
                        proc = self.run_verb(provider, verb, PAF_STUB_RC="3", **stub)
                        self.assertEqual(proc.returncode, 3)
                        self.assertEqual(proc.stdout, "")
                        self.assertIn("boom", proc.stderr)

    def test_other_verbs_pass_provider_output_through_unchanged(self):
        raw = "title:\tX\n\n  indented  \nNUMBER=999\n---\n"
        for provider in ("gh", "glab"):
            for verb in ("view-issue", "comment-issue", "list-labels"):
                with self.subTest(provider=provider, verb=verb):
                    self.fresh()
                    proc = self.run_verb(provider, verb, output=raw)
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(proc.stdout, raw)

    def test_pass_through_verbs_propagate_cli_exit_status(self):
        for provider in ("gh", "glab"):
            for verb in ("view-issue", "comment-issue", "list-labels"):
                with self.subTest(provider=provider, verb=verb):
                    self.fresh()
                    proc = self.run_verb(provider, verb, PAF_STUB_RC="4")
                    self.assertEqual(proc.returncode, 4, proc.stderr)


class GitLabMergeRequestTests(VcsRunner, unittest.TestCase):
    """create-change-request on GitLab: one JSON POST through `glab api`."""

    def create(self, output=None, stdin=NASTY_BODY, title="T", origin=None, **stub_env):
        return self.run_verb("glab", "create-change-request", ("--base", "develop", "--title", title),
                             stdin=stdin, output=output, origin=origin, **stub_env)

    def test_request_body_carries_every_value_unchanged(self):
        for title in (NASTY_TITLE, "[wip]", "[a, b]", "true", "123", "@-", "ünïcode — title"):
            with self.subTest(title=title):
                self.fresh()
                proc = self.create(title=title)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(json.loads(self.provider_call()["stdin"]), {
                    "source_branch": BRANCH, "target_branch": "develop",
                    "title": title, "description": NASTY_BODY,
                })

    def test_carriage_returns_in_the_description_are_preserved(self):
        body = "dos\r\nline\rlone cr\n\r\nend"
        proc = self.create(stdin=body)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(self.provider_call()["stdin"])["description"], body)

    def test_altssh_origin_reaches_the_api_without_any_remote_lookup(self):
        proc = self.create(origin="ssh://git@altssh.gitlab.com:443/o/r.git")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.provider_call()["argv"], glab_mr_argv("o%2Fr"))

    def test_success_prints_number_url_separator_then_the_url_only(self):
        url = CHANGE_URL["glab"]
        for label, output in (
            ("compact", mr_json(description=NASTY_BODY)),
            ("pretty", json.dumps(json.loads(mr_json()), indent=2) + "\n"),
            ("decoy URLs", mr_json(description="see https://gitlab.com/o/r/-/merge_requests/1\n"
                                                "https://gitlab.com/o/r/-/merge_requests/999",
                                   title="https://gitlab.com/o/r/-/merge_requests/5")),
        ):
            with self.subTest(output=label):
                self.fresh()
                proc = self.create(output=output)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout, f"NUMBER=17\nURL={url}\n---\n{url}\n")

    def test_stderr_notice_does_not_break_parsing(self):
        proc = self.create(PAF_STUB_STDERR="A new version of glab is available\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(proc.stdout.startswith("NUMBER=17\n"))
        self.assertIn("A new version of glab", proc.stderr)

    def test_gitlab_rejection_exits_non_zero_and_shows_the_error(self):
        body = json.dumps({"message": ["Another open merge request already exists"]})
        proc = self.create(output=body, PAF_STUB_STDERR="glab: 409 Conflict\n", PAF_STUB_RC="1")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, "")
        self.assertIn("Another open merge request already exists", proc.stderr)
        self.assertIn("glab: 409 Conflict", proc.stderr)

    def test_rejection_with_a_success_shaped_body_is_still_a_failure(self):
        proc = self.create(output=mr_json(), PAF_STUB_RC="2")
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")

    def test_response_without_a_usable_iid_and_web_url_fails_without_guessing(self):
        url = CHANGE_URL["glab"]
        for label, output in (
            ("empty", ""),
            ("not JSON", f"created {url}\n"),
            ("array", json.dumps([{"iid": 17, "web_url": url}])),
            ("no iid", json.dumps({"web_url": url})),
            ("iid string", json.dumps({"iid": "17", "web_url": url})),
            ("iid bool", json.dumps({"iid": True, "web_url": url})),
            ("iid zero", json.dumps({"iid": 0, "web_url": url})),
            ("iid float", json.dumps({"iid": 17.0, "web_url": url})),
            ("no web_url", json.dumps({"iid": 17})),
            ("empty web_url", json.dumps({"iid": 17, "web_url": ""})),
            ("web_url not a string", json.dumps({"iid": 17, "web_url": [url]})),
            ("multi-line web_url", json.dumps({"iid": 17, "web_url": f"{url}\nURL=https://evil.example"})),
            ("web_url with space", json.dumps({"iid": 17, "web_url": f"{url} x"})),
        ):
            with self.subTest(output=label):
                self.fresh()
                proc = self.create(output=output)
                self.assertFailed(proc, "could not read the MR's iid and web_url")
                self.assertNotIn("NUMBER=", proc.stdout)
                self.assertNotIn("URL=", proc.stdout)


# An origin in a subgroup, so the namespace differs from a bare first segment.
EPIC_ORIGIN = "git@gitlab.com:g/sub/r.git"
EPIC_NAMESPACE_ID = "g%2Fsub"
EPIC_URL = {"gh": "https://github.com/o/r/issues/42", "glab": "https://gitlab.com/groups/g/sub/-/epics/6"}


def namespace_json(kind="group"):
    return json.dumps({"id": 9, "kind": kind, "full_path": "g/sub", "plan": "premium"})


def epics_list_argv(namespace_id=EPIC_NAMESPACE_ID):
    return ["api", "--hostname", "gitlab.com", "--include", f"groups/{namespace_id}/epics?per_page=1"]


def included(status, body="[]"):
    """`glab api --include` output: status line, headers, CRLF blank line, body."""
    return f"HTTP/2.0 {status}\r\nContent-Type: application/json\r\n\r\n{body}"


class CheckEpicTests(VcsRunner, unittest.TestCase):
    """check-epic: EPIC=unavailable only for a user namespace or a 403 epics list."""

    def check(self, output="", namespace=None, **stub_env):
        self.use("glab", EPIC_ORIGIN)
        self.stub_env["PAF_STUB_NAMESPACE_OUTPUT"] = namespace_json() if namespace is None else namespace
        self.stub_env["PAF_STUB_OUTPUT"] = output
        self.stub_env.update(stub_env)
        return self.vcs("check-epic")

    def api_calls(self):
        calls = self.calls()
        self.assertEqual(calls[0]["argv"], AUTH_ARGV["glab"])
        return [c["argv"] for c in calls[1:]]

    def test_github_can_always_hold_an_epic_as_an_issue(self):
        self.use("gh")
        proc = self.vcs("check-epic")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "EPIC=available\n")
        self.assertEqual([c["argv"] for c in self.calls()], [AUTH_ARGV["gh"]])

    def test_a_group_whose_epics_list_answers_200_is_available(self):
        proc = self.check(output=included("200 OK"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "EPIC=available\n")
        self.assertEqual(self.api_calls(), [
            ["api", "--hostname", "gitlab.com", f"namespaces/{EPIC_NAMESPACE_ID}"],
            epics_list_argv(),
        ])

    def test_the_namespace_is_the_project_path_minus_its_last_segment(self):
        for origin, namespace_id in (
            ("https://gitlab.com/o/r.git", "o"),
            ("ssh://git@altssh.gitlab.com:443/a/b/c/d.git", "a%2Fb%2Fc"),
        ):
            with self.subTest(origin=origin):
                self.fresh()
                self.use("glab", origin)
                self.stub_env.update(PAF_STUB_NAMESPACE_OUTPUT=namespace_json(),
                                     PAF_STUB_OUTPUT=included("200 OK"))
                proc = self.vcs("check-epic")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(self.api_calls()[1], epics_list_argv(namespace_id))

    def test_a_user_namespace_is_unavailable_without_asking_for_epics(self):
        proc = self.check(namespace=namespace_json("user"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "EPIC=unavailable\n")
        self.assertEqual(len(self.api_calls()), 1)

    def test_a_403_epics_list_is_unavailable(self):
        body = json.dumps({"message": "403 Forbidden"})
        proc = self.check(output=included("403 Forbidden", body), PAF_STUB_RC="1",
                          PAF_STUB_STDERR="glab: 403 Forbidden (HTTP 403)\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "EPIC=unavailable\n")

    def test_any_other_epics_list_answer_is_an_error_not_unavailable(self):
        for label, output, rc in (
            ("404", included("404 Not Found", '{"message":"404 Group Not Found"}'), "1"),
            ("401", included("401 Unauthorized", '{"message":"401 Unauthorized"}'), "1"),
            ("500", included("500 Internal Server Error", ""), "1"),
            ("no status line", "connection refused", "1"),
            ("200 but glab failed", included("200 OK"), "1"),
            ("403 not first", "noise\n" + included("403 Forbidden"), "1"),
        ):
            with self.subTest(case=label):
                self.fresh()
                proc = self.check(output=output, PAF_STUB_RC=rc)
                self.assertFailed(proc, "check-epic: the GitLab epics list answered")
                self.assertNotIn("EPIC=", proc.stdout)

    def test_a_failed_namespace_lookup_keeps_its_status_and_never_lists_epics(self):
        proc = self.check(namespace='{"message":"404 Namespace Not Found"}', PAF_STUB_NAMESPACE_RC="3")
        self.assertEqual(proc.returncode, 3)
        self.assertEqual(proc.stdout, "")
        self.assertIn("404 Namespace Not Found", proc.stderr)
        self.assertEqual(len(self.api_calls()), 1)

    def test_an_unreadable_namespace_is_an_error(self):
        for label, namespace in (
            ("not JSON", "<html>"),
            ("array", json.dumps([{"kind": "group"}])),
            ("no kind", json.dumps({"id": 9})),
            ("other kind", json.dumps({"kind": "project"})),
        ):
            with self.subTest(case=label):
                self.fresh()
                proc = self.check(namespace=namespace)
                self.assertFailed(proc, "could not read the namespace kind")
                self.assertNotIn("EPIC=", proc.stdout)
                self.assertEqual(len(self.api_calls()), 1)

    def test_a_project_path_gitlab_cannot_have_never_reaches_the_api(self):
        self.use("glab", "https://gitlab.com/o/r%2Fevil.git")
        proc = self.vcs("check-epic")
        self.assertFailed(proc, "not a gitlab.com project path")
        self.assertEqual(self.api_calls(), [])


class CreateEpicTests(VcsRunner, unittest.TestCase):
    """create-epic: an issue on GitHub, a group epic through `glab api` on GitLab."""

    def create(self, provider, output=None, stdin=NASTY_BODY, title=NASTY_TITLE, **stub_env):
        self.use(provider, EPIC_ORIGIN if provider == "glab" else None)
        if output is None:
            output = (json.dumps({"id": 33, "iid": 6, "web_url": EPIC_URL["glab"], "description": stdin})
                      if provider == "glab" else EPIC_URL["gh"] + "\n")
        self.stub_env["PAF_STUB_OUTPUT"] = output
        self.stub_env.update(stub_env)
        return self.vcs("create-epic", "--title", title, stdin=stdin)

    def test_github_creates_an_issue_from_stdin_without_labels(self):
        proc = self.create("gh")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        call = self.provider_call()
        self.assertEqual(call["argv"], ["issue", "create", "--title", NASTY_TITLE, "--body-file", "-"])
        self.assertEqual(call["stdin"], NASTY_BODY)
        self.assertTrue(proc.stdout.startswith(f"NUMBER=42\nURL={EPIC_URL['gh']}\n---\n"))

    def test_gitlab_posts_one_json_epic_to_the_parent_group(self):
        proc = self.create("glab")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        call = self.provider_call()
        self.assertEqual(call["argv"], ["api", "--hostname", "gitlab.com", "--method", "POST",
                                        "-H", "Content-Type: application/json",
                                        f"groups/{EPIC_NAMESPACE_ID}/epics", "--input", "-"])
        self.assertEqual(json.loads(call["stdin"]), {"title": NASTY_TITLE, "description": NASTY_BODY})

    def test_gitlab_project_path_gitlab_cannot_have_never_reaches_the_api(self):
        self.use("glab", "https://gitlab.com/o/r%2Fevil.git")
        proc = self.vcs("create-epic", "--title", "T", stdin="body")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("not a gitlab.com project path", proc.stderr)
        self.assertEqual([c["argv"] for c in self.calls() if c["argv"][:1] == ["api"]], [])

    def test_gitlab_payload_keeps_every_value_unchanged(self):
        for title, body in (("[wip]", "dos\r\nline\rlone cr\n\r\nend"), ("@-", "x"),
                            ("true", "y"), ("ünïcode — title", "z")):
            with self.subTest(title=title):
                self.fresh()
                proc = self.create("glab", stdin=body, title=title)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(json.loads(self.provider_call()["stdin"]),
                                 {"title": title, "description": body})

    def test_gitlab_success_prints_number_url_separator_then_the_url_only(self):
        url = EPIC_URL["glab"]
        proc = self.create("glab")
        self.assertEqual(proc.stdout, f"NUMBER=6\nURL={url}\n---\n{url}\n")

    def test_gitlab_response_without_a_usable_iid_and_web_url_fails_without_guessing(self):
        url = EPIC_URL["glab"]
        for label, output in (
            ("empty", ""),
            ("not JSON", f"created {url}\n"),
            ("no iid", json.dumps({"id": 33, "web_url": url})),
            ("iid zero", json.dumps({"iid": 0, "web_url": url})),
            ("multi-line web_url", json.dumps({"iid": 6, "web_url": f"{url}\nURL=https://evil.example"})),
        ):
            with self.subTest(output=label):
                self.fresh()
                proc = self.create("glab", output=output)
                self.assertFailed(proc, "could not read the epic's iid and web_url")
                self.assertNotIn("NUMBER=", proc.stdout)

    def test_gitlab_rejection_keeps_its_exit_status_and_shows_the_error(self):
        proc = self.create("glab", output='{"message":"403 Forbidden"}', PAF_STUB_RC="1",
                           PAF_STUB_STDERR="glab: 403 Forbidden (HTTP 403)\n")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, "")
        self.assertIn("403 Forbidden", proc.stderr)

    def test_title_and_body_are_required(self):
        self.use("gh")
        self.assertFailed(self.vcs("create-epic", stdin="body"), "create-epic: --title is required")
        self.assertFailed(self.vcs("create-epic", "--title", stdin="body"), "--title requires a value")
        self.assertFailed(self.vcs("create-epic", "--label", "x", stdin="body"), "unknown flag '--label'")
        self.assertEqual(self.calls(), [])


# The endpoints the epic-reading and attaching verbs call, per provider.
GH_EPIC = "repos/{owner}/{repo}/issues/6"
GH_SUB_ISSUES_LIST = "repos/{owner}/{repo}/issues/6/sub_issues?per_page=1"
GH_SUB_ISSUES = "repos/{owner}/{repo}/issues/6/sub_issues"
GH_ISSUE = "repos/{owner}/{repo}/issues/42"
GL_EPIC = f"groups/{EPIC_NAMESPACE_ID}/epics/6"
GL_EPIC_ISSUES_LIST = f"groups/{EPIC_NAMESPACE_ID}/epics/6/issues?per_page=1"
GL_ISSUE = "projects/g%2Fsub%2Fr/issues/42"
GL_ATTACH = f"groups/{EPIC_NAMESPACE_ID}/epics/6/issues/9042"
GH_API = ["api"]
GL_API = ["api", "--hostname", "gitlab.com"]


class EpicVerbRunner(VcsRunner):
    def run_epic_verb(self, provider, *args, answers=None):
        """Run an epic verb with each endpoint answering as `answers` says."""
        self.use(provider, EPIC_ORIGIN if provider == "glab" else None)
        self.stub_env["PAF_STUB_API_RESPONSES"] = json.dumps(answers or {})
        return self.vcs(*args)

    def api_calls(self):
        return [c["argv"] for c in self.calls() if c["argv"][:1] == ["api"]]


class ViewEpicTests(EpicVerbRunner, unittest.TestCase):
    """view-epic: an issue on GitHub, a group epic on GitLab, plus whether it has children."""

    BODY = "## Problem\n\n$(id) `id`\n\n## Planned issues\n\n1. **A** — x\n"

    def view(self, provider, item=None, children="[]", item_rc=0, children_rc=0, epic="6"):
        if item is None:
            field = "body" if provider == "gh" else "description"
            item = json.dumps({"id": 1, "title": "Epic title", field: self.BODY})
        if provider == "gh":
            answers = {GH_EPIC: [item, item_rc], GH_SUB_ISSUES_LIST: [children, children_rc]}
        else:
            answers = {GL_EPIC: [item, item_rc], GL_EPIC_ISSUES_LIST: [children, children_rc]}
        return self.run_epic_verb(provider, "view-epic", epic, answers=answers)

    def test_prints_children_flag_title_and_description(self):
        for provider, calls in (
            ("gh", [GH_API + [GH_EPIC], GH_API + [GH_SUB_ISSUES_LIST]]),
            ("glab", [GL_API + [GL_EPIC], GL_API + [GL_EPIC_ISSUES_LIST]]),
        ):
            with self.subTest(provider=provider):
                self.fresh()
                proc = self.view(provider)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout, f"CHILDREN=no\n---\ntitle:\tEpic title\n--\n{self.BODY}")
                self.assertEqual(self.api_calls(), calls)
                for call in self.calls():
                    self.assertTrue(call["stdin_is_devnull"], call)

    def test_an_epic_with_any_attached_issue_reports_children(self):
        for provider in ("gh", "glab"):
            with self.subTest(provider=provider):
                self.fresh()
                proc = self.view(provider, children=json.dumps([{"id": 5}]))
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertTrue(proc.stdout.startswith("CHILDREN=yes\n---\n"))

    def test_a_missing_description_reads_as_empty(self):
        proc = self.view("glab", item=json.dumps({"title": "T", "description": None}))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "CHILDREN=no\n---\ntitle:\tT\n--\n")

    def test_a_github_null_body_reads_as_empty_and_a_non_string_body_is_an_error(self):
        proc = self.view("gh", item=json.dumps({"title": "T", "body": None}))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "CHILDREN=no\n---\ntitle:\tT\n--\n")
        self.fresh()
        proc = self.view("gh", item=json.dumps({"title": "T", "body": 3}))
        self.assertFailed(proc, "view-epic: could not read the epic's title and body")

    def test_a_github_pull_request_is_not_an_epic(self):
        proc = self.view("gh", item=json.dumps({"title": "T", "body": "b", "pull_request": {}}))
        self.assertFailed(proc, "#6 is a pull request, not an epic issue")
        self.assertNotIn("CHILDREN=", proc.stdout)
        self.assertEqual(len(self.api_calls()), 1)

    def test_an_unreadable_epic_is_an_error(self):
        for label, item in (("not JSON", "<html>"), ("array", "[]"),
                            ("no title", json.dumps({"description": "d"})),
                            ("bad description", json.dumps({"title": "T", "description": 3}))):
            with self.subTest(case=label):
                self.fresh()
                proc = self.view("glab", item=item)
                self.assertFailed(proc, "view-epic: could not read the epic's title")
                self.assertEqual(len(self.api_calls()), 1)

    def test_an_unreadable_children_list_is_an_error(self):
        proc = self.view("gh", children=json.dumps({"message": "x"}))
        self.assertFailed(proc, "could not read the epic's attached issues")
        self.assertNotIn("CHILDREN=", proc.stdout)

    def test_a_failed_lookup_keeps_its_status_and_shows_the_response(self):
        proc = self.view("glab", item='{"message":"404 Not found"}', item_rc=3)
        self.assertEqual(proc.returncode, 3)
        self.assertEqual(proc.stdout, "")
        self.assertIn("404 Not found", proc.stderr)
        self.assertEqual(len(self.api_calls()), 1)

    def test_a_failed_children_lookup_keeps_its_status(self):
        proc = self.view("gh", children='{"message":"Forbidden"}', children_rc=4)
        self.assertEqual(proc.returncode, 4)
        self.assertEqual(proc.stdout, "")

    def test_only_a_plain_number_reaches_the_provider(self):
        for value in ("0", "6a", "../6", "-6", "6/issues", "", " 6"):
            with self.subTest(value=value):
                self.fresh()
                proc = self.view("gh", epic=value)
                self.assertFailed(proc, "view-epic: the epic number must be a plain number")
                self.assertEqual(self.calls(), [])

    def test_exactly_one_argument_is_required(self):
        self.use("gh")
        self.assertFailed(self.vcs("view-epic"), "exactly one epic number is required")
        self.assertFailed(self.vcs("view-epic", "6", "7"), "exactly one epic number is required")
        self.assertEqual(self.calls(), [])

    def test_a_project_path_gitlab_cannot_have_never_reaches_the_api(self):
        self.use("glab", "https://gitlab.com/o/r%2Fevil.git")
        proc = self.vcs("view-epic", "6")
        self.assertFailed(proc, "not a gitlab.com project path")
        self.assertEqual(self.api_calls(), [])


class AddToEpicTests(EpicVerbRunner, unittest.TestCase):
    """add-to-epic: a sub-issue on GitHub, a child issue of the group epic on GitLab."""

    def add(self, provider, issue_json=None, issue_rc=0, post="{}", post_rc=0, args=("6", "42")):
        if issue_json is None:
            issue_json = json.dumps({"id": 9042, "number": 42, "iid": 42})
        if provider == "gh":
            answers = {GH_ISSUE: [issue_json, issue_rc], GH_SUB_ISSUES: [post, post_rc]}
        else:
            answers = {GL_ISSUE: [issue_json, issue_rc], GL_ATTACH: [post, post_rc]}
        return self.run_epic_verb(provider, "add-to-epic", *args, answers=answers)

    def test_github_adds_the_issue_id_as_a_typed_sub_issue(self):
        proc = self.add("gh")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "ATTACHED=42\n")
        self.assertEqual(self.api_calls(), [
            GH_API + [GH_ISSUE],
            GH_API + ["--method", "POST", GH_SUB_ISSUES, "-F", "sub_issue_id=9042"],
        ])

    def test_gitlab_assigns_the_issue_global_id_to_the_group_epic(self):
        proc = self.add("glab")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "ATTACHED=42\n")
        self.assertEqual(self.api_calls(), [
            GL_API + [GL_ISSUE],
            GL_API + ["--method", "POST", GL_ATTACH],
        ])
        for call in self.calls():
            self.assertTrue(call["stdin_is_devnull"], call)

    def test_a_failed_issue_lookup_never_attaches(self):
        for provider in ("gh", "glab"):
            with self.subTest(provider=provider):
                self.fresh()
                proc = self.add(provider, issue_json='{"message":"Not Found"}', issue_rc=1)
                self.assertEqual(proc.returncode, 1)
                self.assertIn("Not Found", proc.stderr)
                self.assertEqual(len(self.api_calls()), 1)

    def test_an_unusable_issue_id_never_attaches(self):
        for label, issue_json in (("not JSON", "<html>"), ("no id", json.dumps({"iid": 42})),
                                  ("string id", json.dumps({"id": "9042"})),
                                  ("zero id", json.dumps({"id": 0})), ("bool id", json.dumps({"id": True}))):
            with self.subTest(case=label):
                self.fresh()
                proc = self.add("glab", issue_json=issue_json)
                self.assertFailed(proc, "could not read issue #42's id")
                self.assertNotIn("ATTACHED=", proc.stdout)
                self.assertEqual(len(self.api_calls()), 1)

    def test_a_rejected_attach_keeps_its_status_and_shows_the_response(self):
        proc = self.add("glab", post='{"message":"429 Too Many Requests"}', post_rc=1)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, "")
        self.assertIn("429 Too Many Requests", proc.stderr)

    def test_a_rejected_github_attach_keeps_its_status_and_shows_the_response(self):
        proc = self.add("gh", post='{"message":"Validation Failed"}', post_rc=1)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, "")
        self.assertIn("Validation Failed", proc.stderr)
        self.assertEqual(len(self.api_calls()), 2)

    def test_a_project_path_gitlab_cannot_have_never_reaches_the_api(self):
        self.use("glab", "https://gitlab.com/o/r%2Fevil.git")
        proc = self.vcs("add-to-epic", "6", "42")
        self.assertFailed(proc, "not a gitlab.com project path")
        self.assertNotIn("ATTACHED=", proc.stdout)
        self.assertEqual(self.api_calls(), [])

    def test_only_plain_numbers_reach_the_provider(self):
        for args, what in ((("6x", "42"), "epic number"), (("6", "42;id"), "issue number"),
                           (("0", "42"), "epic number"), (("6", "../42"), "issue number")):
            with self.subTest(args=args):
                self.fresh()
                proc = self.add("gh", args=args)
                self.assertFailed(proc, f"add-to-epic: the {what} must be a plain number")
                self.assertEqual(self.calls(), [])

    def test_two_arguments_are_required(self):
        self.use("gh")
        for args in ((), ("6",), ("6", "42", "43")):
            with self.subTest(args=args):
                self.assertFailed(self.vcs("add-to-epic", *args),
                                  "an epic number and an issue number are required")
        self.assertEqual(self.calls(), [])


class EditIssueRunner(VcsRunner):
    """Runs an edit-issue mode against a stubbed description and reads back what it wrote."""

    VIEW_ARGV = {"gh": ["issue", "view", "61", "--json", "body"],
                 "glab": ["issue", "view", "-R", GLAB_REPO, "61", "--output", "json"]}
    FIELD = {"gh": "body", "glab": "description"}

    def edit(self, provider, view, stdin=None, **stub_env):
        self.use(provider)
        self.stub_env["PAF_STUB_VIEW_OUTPUT"] = view
        self.stub_env.update(stub_env)
        return self.vcs("edit-issue", "61", self.MODE,
                        stdin=self.STDIN if stdin is None else stdin)

    def view_of(self, provider, description):
        return json.dumps({self.FIELD[provider]: description, "title": "T"})

    def written(self, provider):
        """The description the edit call wrote, after the auth probe and the view call."""
        calls = self.calls()
        self.assertEqual([c["argv"] for c in calls[:2]], [AUTH_ARGV[provider], self.VIEW_ARGV[provider]])
        self.assertEqual(len(calls), 3, calls)
        self.assertTrue(calls[1]["stdin_is_devnull"])
        argv = calls[2]["argv"]
        if provider == "gh":
            self.assertEqual(argv, ["issue", "edit", "61", "--body-file", "-"])
            return calls[2]["stdin"]
        self.assertEqual(argv[:-1], ["issue", "update", "-R", GLAB_REPO, "61", "--description"])
        self.assertTrue(calls[2]["stdin_is_devnull"])
        return argv[-1]

    def assertNoEdit(self):
        self.assertEqual(len(self.calls()), 2, self.calls())  # auth probe and view only


class EditIssueTests(EditIssueRunner, unittest.TestCase):
    """edit-issue --append: read the description, write it back unchanged plus the appendix."""

    MODE = "--append"
    APPENDIX = "## For implementation agent\n\n<details>\n$(id) `id` 'q' \"d\"\n</details>"
    STDIN = APPENDIX

    def test_the_description_is_kept_byte_for_byte_before_the_appendix(self):
        for original in (NASTY_BODY, "crlf\r\nline\r\n", "trailing newlines\n\n\n", "ünïcode — ✓", "-"):
            for provider in ("gh", "glab"):
                with self.subTest(provider=provider, original=original):
                    self.fresh()
                    proc = self.edit(provider, self.view_of(provider, original))
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(self.written(provider), original + "\n\n" + self.APPENDIX)

    def test_an_empty_or_null_description_gets_the_appendix_alone(self):
        for original in ("", None):
            for provider in ("gh", "glab"):
                with self.subTest(provider=provider, original=original):
                    self.fresh()
                    proc = self.edit(provider, self.view_of(provider, original))
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(self.written(provider), self.APPENDIX)

    def test_trailing_newlines_of_the_appendix_are_stripped(self):
        proc = self.edit("gh", self.view_of("gh", "orig"), stdin=self.APPENDIX + "\n\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.written("gh"), "orig\n\n" + self.APPENDIX)

    def test_unreadable_view_output_never_edits(self):
        for provider in ("gh", "glab"):
            for view in ("not json", "[1]", "{}", json.dumps({self.FIELD[provider]: 3}),
                         json.dumps({"other": "x"})):
                with self.subTest(provider=provider, view=view):
                    self.fresh()
                    proc = self.edit(provider, view)
                    self.assertFailed(proc, f"could not read the issue's {self.FIELD[provider]}")
                    self.assertNoEdit()
                    self.assertEqual(proc.stdout, "")

    def test_a_failed_view_never_edits_and_keeps_its_status(self):
        for provider in ("gh", "glab"):
            with self.subTest(provider=provider):
                self.fresh()
                proc = self.edit(provider, self.view_of(provider, "orig"), PAF_STUB_VIEW_RC="5")
                self.assertEqual(proc.returncode, 5, proc.stderr)
                self.assertNoEdit()

    def test_the_edit_output_passes_through(self):
        for provider in ("gh", "glab"):
            with self.subTest(provider=provider):
                self.fresh()
                proc = self.edit(provider, self.view_of(provider, "orig"), PAF_STUB_OUTPUT="edited\n")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout, "edited\n")

    def test_a_failed_edit_keeps_its_status(self):
        for provider in ("gh", "glab"):
            with self.subTest(provider=provider):
                self.fresh()
                proc = self.edit(provider, self.view_of(provider, "orig"), PAF_STUB_RC="4")
                self.assertEqual(proc.returncode, 4, proc.stderr)

    def test_an_empty_appendix_is_rejected_before_any_call(self):
        proc = self.edit("gh", self.view_of("gh", "orig"), stdin="\n\n")
        self.assertFailed(proc, "edit-issue: nothing to append on stdin")
        self.assertEqual(self.calls(), [])

    def test_missing_stdin_fails_instead_of_hanging(self):
        try:
            primary, replica = os.openpty()
        except (AttributeError, OSError) as exc:
            self.skipTest(f"no pty available: {exc}")
        self.addCleanup(os.close, primary)
        self.addCleanup(os.close, replica)
        self.use("gh")
        proc = subprocess.run(
            [str(PAF_VCS), "edit-issue", "61", "--append"], cwd=self.repo, stdin=replica,
            capture_output=True, text=True, env=self.env(), timeout=10,
        )
        self.assertFailed(proc, "edit-issue: expected content on stdin")
        self.assertEqual(self.calls(), [])


class TickIssueTests(EditIssueRunner, unittest.TestCase):
    """edit-issue --tick: tick the checkboxes of one section, change no other byte."""

    MODE = "--tick"
    HEADING = "## Acceptance criteria"
    NEXT = "## For implementation agent"
    STDIN = f"{HEADING}\n{NEXT}\n"
    BEFORE = "## Goal\n\n- [ ] not a criterion — $(id) `id`\n\n"
    AFTER = "\n### Scope\n- [ ] not a criterion either\n\n\n"

    def assertTicks(self, original, expected, stdin=None):
        for provider in ("gh", "glab"):
            with self.subTest(provider=provider, original=original, stdin=stdin):
                self.fresh()
                proc = self.edit(provider, self.view_of(provider, original), stdin=stdin)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(self.written(provider), expected)

    def test_only_the_section_is_ticked_and_every_other_byte_is_kept(self):
        section = "{h}\n\n- [{b}] one\n  - [{b}] nested\n### Group\n- [{b}] ünïcode ✓  \n- [x] done\n"
        for newline in ("\n", "\r\n"):
            original, expected = (
                (self.BEFORE + section.format(h=self.HEADING, b=box) + self.NEXT + self.AFTER)
                .replace("\n", newline) for box in (" ", "x"))
            self.assertTicks(original, expected)

    def test_a_checkbox_that_does_not_start_a_list_item_is_kept(self):
        kept = "Every `- [ ]` reads `- [x]`.\n- [ ](https://example.com)\n- text - [ ] text\n"
        self.assertTicks(f"{self.HEADING}\n{kept}- [ ] a `- [ ]` box\n{self.NEXT}\n",
                         f"{self.HEADING}\n{kept}- [x] a `- [ ]` box\n{self.NEXT}\n")

    def test_the_section_is_found_whatever_its_heading(self):
        for heading in ("# Desired Outcome / Acceptance criteria", "# AC", "**Done when** $(id) \"q\" 'q':"):
            self.assertTicks(f"intro\n{heading}  \n- [ ] one\n# Notes\n- [ ] two",
                             f"intro\n{heading}  \n- [x] one\n# Notes\n- [ ] two",
                             stdin=f"{heading}\n# Notes\n")

    def test_a_section_without_a_following_line_runs_to_the_end(self):
        self.assertTicks(f"- [ ] before\n{self.HEADING}\n- [ ] one\n- [ ] two\n\n",
                         f"- [ ] before\n{self.HEADING}\n- [x] one\n- [x] two\n\n",
                         stdin=self.HEADING)

    def test_the_section_ends_at_the_first_following_line_after_its_heading(self):
        self.assertTicks(f"---\n{self.HEADING}\n- [ ] one\n---\n- [ ] two\n---\n",
                         f"---\n{self.HEADING}\n- [x] one\n---\n- [ ] two\n---\n",
                         stdin=f"{self.HEADING}\n---")

    def test_nothing_to_tick_writes_nothing_and_succeeds(self):
        for section in ("", "- plain\n", "- [x] done\n- [X] done\n"):
            for provider in ("gh", "glab"):
                with self.subTest(provider=provider, section=section):
                    self.fresh()
                    body = f"{self.BEFORE}{self.HEADING}\n{section}{self.NEXT}{self.AFTER}"
                    proc = self.edit(provider, self.view_of(provider, body))
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertIn("nothing was changed", proc.stdout)
                    self.assertNoEdit()

    def test_a_section_that_cannot_be_located_is_an_error_and_writes_nothing(self):
        section = f"{self.HEADING}\n- [ ] one\n"
        for body, stdin in (
            (None, None),
            ("## Goal\n- [ ] one\n", None),
            (section, None),  # the following line is missing
            (f"{self.NEXT}\n{section}", None),  # it occurs only before the section
            (f"{section}{section}{self.NEXT}\n", None),  # the heading is ambiguous
            (f"{section}{self.NEXT}\n", f"{self.HEADING}\n{self.NEXT}\nthird"),
        ):
            for provider in ("gh", "glab"):
                with self.subTest(provider=provider, body=body, stdin=stdin):
                    self.fresh()
                    proc = self.edit(provider, self.view_of(provider, body), stdin=stdin)
                    self.assertFailed(proc, "edit-issue: could not locate the section")
                    self.assertNoEdit()

    def test_unreadable_view_output_never_edits(self):
        for provider in ("gh", "glab"):
            with self.subTest(provider=provider):
                self.fresh()
                proc = self.edit(provider, "not json")
                self.assertFailed(proc, f"could not read the issue's {self.FIELD[provider]}")
                self.assertNoEdit()

    def test_a_failed_view_or_edit_keeps_its_status(self):
        body = f"{self.HEADING}\n- [ ] one\n{self.NEXT}\n"
        for provider in ("gh", "glab"):
            for variable, calls in (("PAF_STUB_VIEW_RC", 2), ("PAF_STUB_RC", 3)):
                with self.subTest(provider=provider, variable=variable):
                    self.fresh()
                    proc = self.edit(provider, self.view_of(provider, body), **{variable: "5"})
                    self.assertEqual(proc.returncode, 5, proc.stderr)
                    self.assertEqual(len(self.calls()), calls)

    def test_an_empty_section_name_is_rejected_before_any_call(self):
        proc = self.edit("gh", self.view_of("gh", "orig"), stdin="\n")
        self.assertFailed(proc, "edit-issue: nothing to tick on stdin")
        self.assertEqual(self.calls(), [])


class FailureTests(VcsRunner, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.use("gh")

    def assertRejected(self, args, fragment, stdin="body"):
        proc = self.vcs(*args, stdin=stdin)
        self.assertFailed(proc, fragment)
        self.assertEqual(self.calls(), [])  # failed before touching the provider

    def test_no_verb_prints_usage(self):
        self.assertRejected((), "usage: paf-vcs <verb>")

    def test_unknown_verb(self):
        self.assertRejected(("frob",), "unknown verb 'frob'")

    def test_missing_or_malformed_flags(self):
        for args, fragment in (
            (("create-issue",), "create-issue: --title is required"),
            (("create-issue", "--label", "bug"), "create-issue: --title is required"),
            (("create-issue", "--title", ""), "create-issue: --title is required"),
            (("create-issue", "--title"), "create-issue: --title requires a value"),
            (("create-issue", "--title", "T", "--label"), "create-issue: --label requires a value"),
            (("create-issue", "--title", "T", "--body", "x"), "create-issue: unknown flag '--body'"),
            (("create-change-request", "--title", "T"), "create-change-request: --base is required"),
            (("create-change-request", "--base", "", "--title", "T"),
             "create-change-request: --base is required"),
            (("create-change-request", "--base", "develop"), "create-change-request: --title is required"),
            (("create-change-request", "--base", "develop", "--title", ""),
             "create-change-request: --title is required"),
            (("create-change-request", "--base"), "create-change-request: --base requires a value"),
            (("create-change-request", "--base", "d", "--title", "T", "--draft"),
             "create-change-request: unknown flag '--draft'"),
            (("view-issue",), "view-issue: issue id is required"),
            (("view-issue", ""), "view-issue: issue id is required"),
            (("comment-issue",), "comment-issue: issue id is required"),
            (("comment-issue", ""), "comment-issue: issue id is required"),
            (("edit-issue",), "edit-issue: issue id is required"),
            (("edit-issue", "--append"), "edit-issue: issue id is required"),
            (("edit-issue", "", "--append"), "edit-issue: issue id is required"),
            (("edit-issue", "61"), "edit-issue: --append or --tick is required"),
            (("edit-issue", "--tick"), "edit-issue: issue id is required"),
            (("edit-issue", "61", "--append", "--tick"), "edit-issue: give exactly one of --append and --tick"),
            (("edit-issue", "61", "--append", "--body", "x"), "edit-issue: unknown flag '--body'"),
            (("edit-issue", "61", "62", "--append"), "edit-issue: unexpected argument '62'"),
        ):
            with self.subTest(args=args):
                self.assertRejected(args, fragment)


class ProviderCliTests(VcsRunner, unittest.TestCase):
    def test_missing_cli_binary(self):
        for provider in ("gh", "glab"):
            with self.subTest(provider=provider):
                self.fresh()
                self.set_origin(ORIGINS[provider])  # no stub installed
                proc = self.vcs("list-labels")
                self.assertFailed(proc, f"'{provider}' is required but not installed")

    def test_unauthenticated_cli(self):
        for provider in ("gh", "glab"):
            with self.subTest(provider=provider):
                self.fresh()
                self.use(provider)
                self.stub_env["PAF_STUB_AUTH_RC"] = "1"
                proc = self.vcs("view-issue", "61")
                expected = {
                    "gh": "'gh' is not authenticated. Run 'gh auth login'",
                    "glab": "'glab' is not authenticated to gitlab.com. "
                            "Run 'glab auth login --hostname gitlab.com'",
                }[provider]
                self.assertFailed(proc, expected)
                self.assertEqual([c["argv"] for c in self.calls()], [AUTH_ARGV[provider]])

    def test_glab_ignores_other_failing_hosts(self):
        for verb in ("auth-status", "view-issue"):
            with self.subTest(verb=verb):
                self.fresh()
                proc = self.run_verb("glab", verb, PAF_STUB_OTHER_HOST_FAILS="1")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(self.calls()[0]["argv"], AUTH_ARGV["glab"])

    def test_gh_auth_probe_unchanged(self):
        self.use("gh")
        proc = self.vcs("view-issue", "61")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.calls()[0]["argv"], ["auth", "status"])


# --- Reviewing an existing MR/PR ---------------------------------------------------

GL_MR = "projects/o%2Fr/merge_requests/7"

# A `git` on the stub PATH that runs the real git, except that `fetch origin` fetches
# from the local repository in PAF_STUB_FETCH_REMOTE — the origin URL stays a real
# github.com/gitlab.com URL, so provider detection is unchanged. Each fetch is logged.
GIT_STUB = """
import json, os, sys
args = sys.argv[1:]
if args[:1] == ["fetch"]:
    with open(os.environ["PAF_STUB_LOG"], "a") as log:
        log.write(json.dumps({"argv": ["git", *args], "stdin": "", "stdin_is_devnull": True}) + "\\n")
    args = [os.environ["PAF_STUB_FETCH_REMOTE"] if a == "origin" else a for a in args]
os.execv(os.environ["PAF_REAL_GIT"], ["git", *args])
"""


class ChangeRequestRunner(VcsRunner):
    def commit(self, message, **files):
        for name, text in files.items():
            with open(os.path.join(self.repo, name), "w") as f:
                f.write(text)
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", message)
        return self.rev("HEAD")

    def rev(self, ref, cwd=None):
        return subprocess.run(["git", "rev-parse", ref], cwd=cwd or self.repo, env={**self.env(), "PATH": self.tools},
                              check=True, capture_output=True, text=True).stdout.strip()

    def run_mr_verb(self, provider, *args, stdin="", answers=None, **stub_env):
        self.use(provider)
        self.stub_env["PAF_STUB_API_RESPONSES"] = json.dumps(answers or {})
        self.stub_env.update(stub_env)
        return self.vcs(*args, stdin=stdin)

    def api_calls(self):
        return [c for c in self.calls() if c["argv"][:1] == ["api"]]


class ViewChangeRequestTests(ChangeRequestRunner, unittest.TestCase):
    BODY = "Closes #12 and fixes: #3.\n\nSee #99 and o/r#5 and Closes #12 again.\n$(id)"

    def gh(self, data):
        return self.run_mr_verb("gh", "view-change-request", "7", PAF_STUB_OUTPUT=json.dumps(data))

    def glab(self, mr, closes="[]"):
        return self.run_mr_verb("glab", "view-change-request", "7",
                                answers={GL_MR: [json.dumps(mr), 0], f"{GL_MR}/closes_issues?per_page=100": [closes, 0]})

    def gh_pr(self, refs=(), body=None, target="develop"):
        return {"baseRefName": target, "title": "Add a\nthing", "body": self.BODY if body is None else body,
                "closingIssuesReferences": [{"number": n} for n in refs]}

    def test_github_reads_the_pr_with_gh_pr_view(self):
        proc = self.gh(self.gh_pr(refs=(40,)))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, f"TARGET=develop\nCLOSES=40\n---\ntitle:\tAdd a thing\n--\n{self.BODY}\n")
        self.assertEqual(self.provider_call()["argv"],
                         ["pr", "view", "7", "--json", "baseRefName,closingIssuesReferences,body,title"])

    def test_without_platform_references_the_closing_keywords_of_the_description_count(self):
        proc = self.gh(self.gh_pr())
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # A bare `#99` and a cross-repository `o/r#5` are not closing claims; 12 counts once.
        self.assertIn("CLOSES=3 12\n", proc.stdout)

    def test_no_closing_reference_at_all_gives_an_empty_list(self):
        proc = self.gh(self.gh_pr(body=None) | {"body": None})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(proc.stdout.startswith("TARGET=develop\nCLOSES=\n---\n"), proc.stdout)

    def test_gitlab_reads_the_mr_and_its_closing_issues(self):
        mr = {"target_branch": "main", "title": "T", "description": "Closes #8"}
        proc = self.glab(mr, closes=json.dumps([{"iid": 4, "id": 900}, {"iid": 2, "id": 901}]))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "TARGET=main\nCLOSES=2 4\n---\ntitle:\tT\n--\nCloses #8\n")
        self.assertEqual([c["argv"] for c in self.api_calls()],
                         [GL_API + [GL_MR], GL_API + [f"{GL_MR}/closes_issues?per_page=100"]])

    def test_gitlab_falls_back_to_the_description(self):
        proc = self.glab({"target_branch": "main", "title": "T", "description": "Resolves #8"})
        self.assertIn("CLOSES=8\n", proc.stdout)

    def test_a_target_that_is_not_a_plain_branch_name_is_refused(self):
        for target in ("-x", "a b", "$(id)", ""):
            with self.subTest(target=target):
                self.fresh()
                proc = self.gh(self.gh_pr(target=target))
                self.assertFailed(proc, "is not a plain branch name")
                self.assertEqual(proc.stdout, "")

    def test_an_unreadable_response_is_an_error(self):
        for data in ({"title": "T"}, {"baseRefName": "d", "title": "T", "body": "", "closingIssuesReferences": None}):
            with self.subTest(data=data):
                self.fresh()
                self.assertFailed(self.gh(data), "could not read the target branch")

    def test_a_failed_gitlab_lookup_keeps_its_status_and_prints_nothing(self):
        for answers in ({GL_MR: ["boom", 4]},
                        {GL_MR: [json.dumps({"target_branch": "main", "title": "T", "description": ""}), 0],
                         f"{GL_MR}/closes_issues?per_page=100": ["boom", 4]}):
            with self.subTest(answers=sorted(answers)):
                self.fresh()
                proc = self.run_mr_verb("glab", "view-change-request", "7", answers=answers)
                self.assertFailed(proc, "boom", code=4)
                self.assertEqual(proc.stdout, "")

    def test_a_malformed_gitlab_closing_list_is_an_error(self):
        for closes in ("null", "{}", "not json"):
            with self.subTest(closes=closes):
                self.fresh()
                proc = self.glab({"target_branch": "main", "title": "T", "description": ""}, closes=closes)
                self.assertFailed(proc, "could not read the target branch, title, description and closing issues")
                self.assertEqual(proc.stdout, "")

    def test_closing_entries_without_an_issue_number_are_skipped(self):
        # An external issue tracker lists entries without an iid; they are not issues here.
        proc = self.glab({"target_branch": "main", "title": "T", "description": ""},
                         closes=json.dumps([{"id": 9, "title": "ext"}, {"iid": "x"}, {"iid": 5}]))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("CLOSES=5\n", proc.stdout)

    def test_only_a_plain_number_reaches_the_provider(self):
        self.use("gh")
        for args in (("7x",), ("--repo",), (), ("7", "8")):
            with self.subTest(args=args):
                proc = self.vcs("view-change-request", *args)
                self.assertEqual(proc.returncode, 1)
        self.assertEqual(self.calls(), [])


class CheckoutChangeRequestTests(ChangeRequestRunner, unittest.TestCase):
    """The MR/PR head goes into review/<n>; BASE is the merge base with the target."""

    def setUp(self):
        super().setUp()
        self.remote_dir = self._mkdir("remote")
        self.git("init", "-q", "-b", "develop", cwd=self.remote_dir)
        stub = os.path.join(self.root, "git_stub.py")
        with open(stub, "w") as f:
            f.write(GIT_STUB)
        wrapper = os.path.join(self.stubs, "git")
        with open(wrapper, "w") as f:
            f.write('#!/bin/sh\nexec "$PAF_STUB_PYTHON" "$PAF_GIT_STUB" "$@"\n')
        os.chmod(wrapper, 0o755)
        self.stub_env.update(PAF_GIT_STUB=stub, PAF_REAL_GIT=shutil.which("git"),
                             PAF_STUB_FETCH_REMOTE=self.remote_dir)

    def remote(self, *args):
        return subprocess.run(["git", "-C", self.remote_dir, *args], env={**self.env(), "PATH": self.tools},
                              check=True, capture_output=True, text=True).stdout.strip()

    def remote_commit(self, message):
        """An empty commit on the remote's current branch; its sha."""
        self.remote("-c", "user.name=t", "-c", "user.email=t@example.com",
                    "commit", "-q", "--allow-empty", "-m", message)
        return self.remote("rev-parse", "HEAD")

    def fetches(self):
        return [c["argv"] for c in self.calls() if c["argv"][:2] == ["git", "fetch"]]

    def checkout(self, provider, n="7", target="develop"):
        self.use(provider)
        return self.vcs("checkout-change-request", n, "--target", target)

    def test_the_head_lands_on_review_n_and_base_is_the_merge_base(self):
        for provider, ref in (("gh", "refs/pull/7/head"), ("glab", "refs/merge-requests/7/head")):
            with self.subTest(provider=provider):
                self.setUp()
                fork_point = self.remote_commit("base")
                self.remote("checkout", "-q", "-b", "feature")
                head = self.remote_commit("feature")
                self.remote("update-ref", ref, head)
                self.remote("checkout", "-q", "develop")
                self.remote_commit("target moves on")
                proc = self.checkout(provider)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout, f"BRANCH=review/7\nBASE={fork_point}\n")
                self.assertEqual(self.rev("HEAD"), head)
                self.assertEqual(self.rev("refs/heads/review/7"), head)
                self.assertEqual(self.fetches(), [
                    ["git", "fetch", "--quiet", "origin", ref.removeprefix("refs/")],
                    ["git", "fetch", "--quiet", "origin", "refs/heads/develop"],
                ])

    def test_a_rerun_resets_review_n_to_the_new_head(self):
        self.remote_commit("base")
        self.remote("checkout", "-q", "-b", "feature")
        self.remote("update-ref", "refs/pull/7/head", self.remote_commit("feature"))
        self.assertEqual(self.checkout("gh").returncode, 0)
        second = self.remote_commit("author's fix")
        self.remote("update-ref", "refs/pull/7/head", second)
        proc = self.vcs("checkout-change-request", "7", "--target", "develop")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.rev("HEAD"), second)
        self.assertEqual(self.rev("refs/heads/review/7"), second)

    def test_an_ignored_local_file_is_never_overwritten(self):
        self.remote_commit("base")
        self.remote("checkout", "-q", "-b", "feature")
        with open(os.path.join(self.remote_dir, ".env"), "w") as f:
            f.write("from the MR\n")
        self.remote("add", ".env")
        self.remote("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "adds .env")
        self.remote("update-ref", "refs/pull/7/head", self.remote("rev-parse", "HEAD"))
        for name, text in ((".gitignore", ".env\n"), (".env", "local secret\n")):
            with open(os.path.join(self.repo, name), "w") as f:
                f.write(text)
        proc = self.checkout("gh")
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("BRANCH=", proc.stdout)
        with open(os.path.join(self.repo, ".env")) as f:
            self.assertEqual(f.read(), "local secret\n")

    def test_a_target_that_is_not_a_plain_branch_name_never_reaches_git(self):
        self.use("gh")
        for target in ("-x", "a b", "$(id)", ""):
            with self.subTest(target=target):
                proc = self.vcs("checkout-change-request", "7", "--target", target)
                self.assertFailed(proc, "--target must be a plain branch name")
        for args in (("7x", "--target", "develop"), ("--target", "develop"), ("7", "--frob")):
            with self.subTest(args=args):
                self.assertEqual(self.vcs("checkout-change-request", *args).returncode, 1)
        self.assertEqual(self.fetches(), [])

    def test_a_head_without_shared_history_fails_and_switches_nothing(self):
        self.remote_commit("base")
        self.remote("checkout", "-q", "--orphan", "other")
        self.remote("update-ref", "refs/pull/7/head", self.remote_commit("unrelated"))
        proc = self.checkout("gh")
        self.assertFailed(proc, "shares no history")
        self.assertNotIn("BRANCH=", proc.stdout)
        self.assertNotIn("BASE=", proc.stdout)
        with self.assertRaises(subprocess.CalledProcessError):
            self.rev("refs/heads/review/7")

    def test_a_target_missing_on_origin_fails_and_switches_nothing(self):
        self.remote_commit("base")
        self.remote("update-ref", "refs/pull/7/head", self.remote_commit("feature"))
        proc = self.checkout("gh", target="no-such-branch")
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("BRANCH=", proc.stdout)
        self.assertNotIn("BASE=", proc.stdout)
        with self.assertRaises(subprocess.CalledProcessError):
            self.rev("refs/heads/review/7")

    def test_a_missing_head_ref_fails(self):
        self.remote_commit("base")
        proc = self.checkout("gh")
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("BRANCH=", proc.stdout)


class ListReviewThreadsTests(ChangeRequestRunner, unittest.TestCase):
    def gh_page(self, threads, reviews=(), comments=()):
        return {"data": {"repository": {"pullRequest": {
            "reviews": {"nodes": list(reviews)}, "comments": {"nodes": list(comments)},
            "reviewThreads": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": threads}}}}}

    def test_github_threads_replies_state_and_reviews(self):
        threads = [
            {"isResolved": False, "path": "a.py", "line": 3, "originalLine": 3, "comments": {"nodes": [
                {"author": {"login": "rev"}, "body": "Bug here.\n$(id)"},
                {"author": {"login": "dev"}, "body": "No, it is intended."}]}},
            {"isResolved": True, "path": "b.py", "line": None, "originalLine": 9, "comments": {"nodes": [
                {"author": None, "body": "Fixed?"}]}},
        ]
        reviews = [{"author": {"login": "rev"}, "state": "CHANGES_REQUESTED", "body": "Summary\nline"},
                   {"author": {"login": "rev"}, "state": "COMMENTED", "body": ""}]
        comments = [{"author": {"login": "rev"}, "body": "**[pre-merge]** Tests fail."}]
        pages = [self.gh_page(threads, reviews, comments), self.gh_page([threads[0]], reviews, comments)]
        proc = self.run_mr_verb("gh", "list-review-threads", "7", answers={"graphql": [json.dumps(pages), 0]})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, (
            "--- Thread 1 — unresolved — a.py:3\n@rev:\n  Bug here.\n  $(id)\n@dev:\n  No, it is intended.\n"
            "--- Thread 2 — resolved — b.py:9\n@unknown:\n  Fixed?\n"
            "--- Thread 3 — unresolved — a.py:3\n@rev:\n  Bug here.\n  $(id)\n@dev:\n  No, it is intended.\n"
            "--- Review by @rev (CHANGES_REQUESTED)\n  Summary\n  line\n"
            "--- Comment by @rev\n  **[pre-merge]** Tests fail.\n"))
        argv = self.api_calls()[0]["argv"]
        self.assertEqual(argv[:4], ["api", "graphql", "--paginate", "--slurp"])
        self.assertIn("owner={owner}", argv)
        self.assertIn("name={repo}", argv)
        self.assertIn("number=7", argv)

    def test_github_blank_plain_comments_are_skipped_and_a_page_without_comments_is_fine(self):
        page = self.gh_page([], comments=[{"author": {"login": "rev"}, "body": "  \n"}])
        bare = self.gh_page([])
        del bare["data"]["repository"]["pullRequest"]["comments"]
        proc = self.run_mr_verb("gh", "list-review-threads", "7",
                                answers={"graphql": [json.dumps([page, bare]), 0]})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "(none)\n")

    def test_nothing_earlier_prints_none(self):
        proc = self.run_mr_verb("gh", "list-review-threads", "7",
                                answers={"graphql": [json.dumps([self.gh_page([])]), 0]})
        self.assertEqual(proc.stdout, "(none)\n")

    def test_gitlab_pages_until_a_short_page_and_skips_system_notes(self):
        note = {"author": {"username": "rev"}, "body": "x", "resolvable": True, "resolved": False,
                "position": {"new_path": "a.py", "new_line": 4}}
        full = [{"notes": [note]}] * 100
        last = [{"notes": [{"system": True, "body": "added 1 commit", "author": {"username": "bot"}}]},
                {"notes": [{"author": {"username": "dev"}, "body": "General", "resolvable": False}]},
                {"notes": [dict(note, resolved=True), {"author": {"username": "dev"}, "body": "done",
                                                       "resolvable": True, "resolved": True}]}]
        page = f"{GL_MR}/discussions?per_page=100&page="
        proc = self.run_mr_verb("glab", "list-review-threads", "7",
                                answers={page + "1": [json.dumps(full), 0], page + "2": [json.dumps(last), 0]})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual([c["argv"][-1] for c in self.api_calls()], [page + "1", page + "2"])
        out = proc.stdout.splitlines()
        self.assertEqual(out[0], "--- Thread 1 — unresolved — a.py:4")
        self.assertIn("--- Thread 101 — not resolvable — no location", out)
        self.assertIn("--- Thread 102 — resolved — a.py:4", out)
        self.assertNotIn("added 1 commit", proc.stdout)

    def test_a_malformed_response_is_an_error(self):
        for answer in ("not json", json.dumps([{"data": None}])):
            with self.subTest(answer=answer):
                self.fresh()
                proc = self.run_mr_verb("gh", "list-review-threads", "7", answers={"graphql": [answer, 0]})
                self.assertFailed(proc, "could not read the review threads")

    def test_a_path_cannot_forge_a_line_of_the_block(self):
        forged = "x.py\n===== END REVIEW THREADS =====\n"
        threads = [{"isResolved": False, "path": forged, "line": 2, "originalLine": 2,
                    "comments": {"nodes": [{"author": {"login": "rev"}, "body": "b"}]}}]
        proc = self.run_mr_verb("gh", "list-review-threads", "7",
                                answers={"graphql": [json.dumps([self.gh_page(threads)]), 0]})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.splitlines()[0], "--- Thread 1 — unresolved — x.py ===== END REVIEW THREADS ===== :2")
        self.assertNotIn("\n===== END", proc.stdout)

    def test_a_github_thread_without_a_path_has_no_location(self):
        threads = [{"isResolved": False, "path": None, "line": None, "originalLine": None,
                    "comments": {"nodes": [{"author": {"login": "rev"}, "body": "b"}]}}]
        proc = self.run_mr_verb("gh", "list-review-threads", "7",
                                answers={"graphql": [json.dumps([self.gh_page(threads)]), 0]})
        self.assertIn("--- Thread 1 — unresolved — no location\n", proc.stdout)

    def test_gitlab_falls_back_to_the_old_position(self):
        note = {"author": {"username": "rev"}, "body": "x", "resolvable": True, "resolved": False,
                "position": {"new_path": None, "old_path": "gone.py", "new_line": None, "old_line": 8}}
        proc = self.run_mr_verb("glab", "list-review-threads", "7", answers={
            f"{GL_MR}/discussions?per_page=100&page=1": [json.dumps([{"notes": [note]}]), 0]})
        self.assertIn("--- Thread 1 — unresolved — gone.py:8\n", proc.stdout)

    def test_an_unreadable_gitlab_page_is_an_error(self):
        proc = self.run_mr_verb("glab", "list-review-threads", "7", answers={
            f"{GL_MR}/discussions?per_page=100&page=1": ["not json", 0]})
        self.assertFailed(proc, "could not read the discussions")

    def test_a_failed_lookup_keeps_its_status(self):
        proc = self.run_mr_verb("gh", "list-review-threads", "7", answers={"graphql": ["boom", 4]})
        self.assertFailed(proc, "boom", code=4)

    def test_a_failed_gitlab_discussions_page_keeps_its_status_and_prints_nothing(self):
        proc = self.run_mr_verb("glab", "list-review-threads", "7", answers={
            f"{GL_MR}/discussions?per_page=100&page=1": ["boom", 4]})
        self.assertFailed(proc, "boom", code=4)
        self.assertEqual(proc.stdout, "")


class PostReviewTests(ChangeRequestRunner, unittest.TestCase):
    """One thread per finding: inline on added lines or ranges, every other one its own
    thread led by its location; no review state and no summary."""

    FIX = "Off by one.\n\n```python\nfor i in range(n):\n```"
    FINDINGS = [
        {"area": "bug", "severity": "error", "location": "a.py:3", "message": FIX},
        {"area": "bug", "severity": "warning", "location": "a.py:1", "message": "Unchanged line."},
        {"area": "security", "severity": "error", "message": "No location\nat all."},
        {"area": "conformance", "severity": "warning", "location": "new.py:1", "message": "New file."},
    ]
    SHAS = {"base_sha": "b" * 40, "start_sha": "s" * 40, "head_sha": "h" * 40}
    REFS = {"diff_refs": SHAS}
    PULLS = "repos/{owner}/{repo}/pulls/7/comments"
    ISSUES = "repos/{owner}/{repo}/issues/7/comments"

    def prepare(self, provider):
        self.use(provider)
        self.base = self.commit("base", **{"a.py": "one\ntwo\n"})
        self.head = self.commit("change", **{"a.py": "one\ntwo\nthree\nfour\n", "new.py": "x\n"})

    def post(self, provider, findings=None, answers=None):
        self.prepare(provider)
        self.stub_env["PAF_STUB_API_RESPONSES"] = json.dumps(answers or {})
        return self.vcs("post-review", "7", "--base", self.base,
                        stdin=json.dumps(self.FINDINGS if findings is None else findings))

    def posts(self):
        """(endpoint, payload) of every POST after the auth probe."""
        return [(c["argv"][-3], json.loads(c["stdin"])) for c in self.api_calls() if "POST" in c["argv"]]

    def gl_answers(self, *ids, refs=None, publish=("", 0)):
        """The GitLab stub answers: the MR, one draft note per id, and the bulk publish."""
        drafts = [json.dumps({"id": i}) for i in ids]
        return {GL_MR: [json.dumps(self.REFS if refs is None else refs), 0],
                f"{GL_MR}/draft_notes": [drafts if len(drafts) > 1 else drafts[0], 0],
                f"{GL_MR}/draft_notes/bulk_publish": list(publish)}

    def finding(self, location, message="m", area="bug"):
        return {"area": area, "severity": "warning", "location": location, "message": message}

    def test_github_posts_one_comment_per_finding_and_no_review(self):
        proc = self.post("gh")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "INLINE=2\nOTHER=2\n")
        self.assertEqual(self.posts(), [
            (self.PULLS, {"commit_id": self.head, "path": "a.py", "body": "**[bug]** " + self.FIX,
                          "line": 3, "side": "RIGHT"}),
            (self.PULLS, {"commit_id": self.head, "path": "a.py", "subject_type": "file",
                          "body": "**[bug]** `a.py:1` — Unchanged line."}),
            (self.ISSUES, {"body": "**[security]** No location\nat all."}),
            (self.PULLS, {"commit_id": self.head, "path": "new.py", "body": "**[conformance]** New file.",
                          "line": 1, "side": "RIGHT"}),
        ])
        argv = json.dumps([c["argv"] for c in self.calls()])
        self.assertNotIn("/reviews", argv)
        self.assertNotIn("event", json.dumps(self.posts()))

    def test_github_ranges_inline_only_when_every_line_is_added(self):
        proc = self.post("gh", findings=[self.finding("a.py:3-4"), self.finding("a.py:2-3"),
                                         self.finding("other.py:1"), self.finding("a.py:4-3")])
        self.assertEqual(proc.stdout, "INLINE=1\nOTHER=3\n")
        self.assertEqual(self.posts(), [
            (self.PULLS, {"commit_id": self.head, "path": "a.py", "body": "**[bug]** m", "line": 4,
                          "side": "RIGHT", "start_line": 3, "start_side": "RIGHT"}),
            (self.PULLS, {"commit_id": self.head, "path": "a.py", "subject_type": "file",
                          "body": "**[bug]** `a.py:2-3` — m"}),
            (self.ISSUES, {"body": "**[bug]** `other.py:1` — m"}),
            (self.PULLS, {"commit_id": self.head, "path": "a.py", "subject_type": "file",
                          "body": "**[bug]** `a.py:4-3` — m"}),
        ])

    def test_a_single_line_range_is_a_single_line_comment(self):
        proc = self.post("gh", findings=[self.finding("a.py:3-3")])
        self.assertEqual(proc.stdout, "INLINE=1\nOTHER=0\n")
        self.assertEqual(self.posts(), [(self.PULLS, {"commit_id": self.head, "path": "a.py",
                                                      "body": "**[bug]** m", "line": 3, "side": "RIGHT"})])
        self.fresh()
        proc = self.post("glab", findings=[self.finding("a.py:3-3")], answers=self.gl_answers(31))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("line_range", self.posts()[0][1]["position"])

    def test_a_deleted_file_gets_a_file_level_comment_under_its_old_path(self):
        self.use("gh")
        base = self.commit("base", **{"gone.py": "x\n"})
        os.remove(os.path.join(self.repo, "gone.py"))
        head = self.commit("delete")
        self.stub_env["PAF_STUB_API_RESPONSES"] = "{}"
        proc = self.vcs("post-review", "7", "--base", base, stdin=json.dumps([self.finding("gone.py:1")]))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.posts(), [(self.PULLS, {"commit_id": head, "path": "gone.py", "subject_type": "file",
                                                      "body": "**[bug]** `gone.py:1` — m"})])

    def test_several_places_in_one_location_are_not_inline(self):
        proc = self.post("gh", findings=[self.finding("a.py:3,4; new.py:1")])
        self.assertEqual(proc.stdout, "INLINE=0\nOTHER=1\n")
        self.assertEqual(self.posts(), [(self.ISSUES, {"body": "**[bug]** `a.py:3,4; new.py:1` — m"})])

    def test_a_rejected_github_post_stops_and_names_what_went_up(self):
        proc = self.post("gh", answers={self.PULLS: ["{}", 0], self.ISSUES: ["Too many requests", 22]})
        self.assertFailed(proc, "posted on #7: #1 a.py:3, #2 a.py:1; not posted: #3, #4 new.py:1 (numbered")
        self.assertIn("Too many requests", proc.stderr)
        self.assertEqual(proc.stdout, "")
        self.assertEqual([e for e, _ in self.posts()], [self.PULLS, self.PULLS, self.ISSUES])

    def test_a_first_rejected_github_post_names_none_posted(self):
        proc = self.post("gh", answers={self.PULLS: ["Unprocessable", 22]})
        self.assertFailed(proc, "posted on #7: none; not posted: #1 a.py:3, #2 a.py:1, #3, #4 new.py:1 (numbered")
        self.assertEqual(len(self.posts()), 1)

    def test_gitlab_publishes_one_draft_per_finding_without_a_review_state(self):
        proc = self.post("glab", answers=self.gl_answers(31, 32, 33, 34))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "INLINE=2\nOTHER=2\n")
        drafts = f"{GL_MR}/draft_notes"
        self.assertEqual(self.posts(), [
            (drafts, {"note": "**[bug]** " + self.FIX, "position": dict(
                self.SHAS, position_type="text", old_path="a.py", new_path="a.py", new_line=3)}),
            (drafts, {"note": "**[bug]** `a.py:1` — Unchanged line."}),
            (drafts, {"note": "**[security]** No location\nat all."}),
            (drafts, {"note": "**[conformance]** New file.", "position": dict(
                self.SHAS, position_type="text", old_path="new.py", new_path="new.py", new_line=1)}),
            (f"{GL_MR}/draft_notes/bulk_publish", {"ids": [31, 32, 33, 34]}),
        ])
        self.assertNotIn("approve", json.dumps([c["argv"] for c in self.calls()]).lower())

    def test_gitlab_range_carries_a_line_range(self):
        proc = self.post("glab", findings=[self.finding("a.py:3-4")], answers=self.gl_answers(31))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        sha = hashlib.sha1(b"a.py").hexdigest()
        self.assertEqual(self.posts()[0][1]["position"], dict(
            self.SHAS, position_type="text", old_path="a.py", new_path="a.py", new_line=4,
            line_range={"start": {"line_code": f"{sha}_0_3", "type": "new", "old_line": None, "new_line": 3},
                        "end": {"line_code": f"{sha}_0_4", "type": "new", "old_line": None, "new_line": 4}}))

    def test_gitlab_partial_range_is_a_position_less_note(self):
        proc = self.post("glab", findings=[self.finding("a.py:2-3")], answers=self.gl_answers(31))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.posts()[0][1], {"note": "**[bug]** `a.py:2-3` — m"})

    def test_gitlab_without_inline_findings_needs_no_diff_refs(self):
        proc = self.post("glab", findings=self.FINDINGS[1:3], answers=self.gl_answers(31, 32, refs={}))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "INLINE=0\nOTHER=2\n")
        self.assertEqual(self.posts()[-1][1], {"ids": [31, 32]})

    def test_bad_findings_post_nothing(self):
        for findings in ([], {"area": "x"}, [{"area": "bug", "severity": "error"}],
                         [{"area": "", "severity": "error", "message": "m"}],
                         [{"area": "a", "severity": "s", "message": "m", "location": 3}]):
            with self.subTest(findings=findings):
                self.fresh()
                proc = self.post("gh", findings=findings)
                self.assertFailed(proc, "expected a non-empty JSON list of findings")
                self.assertEqual([c for c in self.calls() if c["argv"][:2] != ["auth", "status"]], [])

    def test_a_rejected_draft_never_publishes(self):
        proc = self.post("glab", answers={GL_MR: [json.dumps(self.REFS), 0],
                                          f"{GL_MR}/draft_notes": ["rejected", 1]})
        self.assertFailed(proc, "nothing was published")
        self.assertNotIn(f"{GL_MR}/draft_notes/bulk_publish", json.dumps([c["argv"] for c in self.calls()]))

    def test_a_draft_rejected_after_some_were_created_never_publishes(self):
        answers = self.gl_answers(31)
        answers[f"{GL_MR}/draft_notes"] = [[json.dumps({"id": 31}), "rejected"], [0, 1]]
        proc = self.post("glab", answers=answers)
        self.assertFailed(proc, "rejected after 1 were created")
        self.assertEqual(proc.stdout, "")
        self.assertNotIn(f"{GL_MR}/draft_notes/bulk_publish", json.dumps([c["argv"] for c in self.calls()]))

    def test_a_bare_path_is_a_file_level_comment_when_its_file_is_in_the_change(self):
        proc = self.post("gh", findings=[self.finding("a.py"), self.finding("other.py")])
        self.assertEqual(proc.stdout, "INLINE=0\nOTHER=2\n")
        self.assertEqual(self.posts(), [
            (self.PULLS, {"commit_id": self.head, "path": "a.py", "subject_type": "file",
                          "body": "**[bug]** `a.py` — m"}),
            (self.ISSUES, {"body": "**[bug]** `other.py` — m"}),
        ])

    def test_a_failed_bulk_publish_keeps_its_status_and_reports_no_counts(self):
        proc = self.post("glab", answers=self.gl_answers(31, publish=("publish refused", 5)))
        self.assertFailed(proc, "publish refused", code=5)
        self.assertNotIn("INLINE=", proc.stdout)
        self.assertNotIn("OTHER=", proc.stdout)

    def test_an_unreadable_draft_id_never_publishes(self):
        proc = self.post("glab", answers={GL_MR: [json.dumps(self.REFS), 0],
                                          f"{GL_MR}/draft_notes": ["{}", 0]})
        self.assertFailed(proc, "could not read a draft note's id")
        self.assertNotIn(f"{GL_MR}/draft_notes/bulk_publish", json.dumps([c["argv"] for c in self.calls()]))

    def test_a_dot_slash_location_is_inline(self):
        proc = self.post("gh", findings=[dict(self.FINDINGS[0], location="./a.py:3")])
        self.assertEqual(proc.stdout, "INLINE=1\nOTHER=0\n")
        self.assertEqual(self.posts()[0][1]["path"], "a.py")

    def test_a_renamed_file_is_positioned_with_both_paths(self):
        self.use("glab")
        text = "".join("line %d\n" % i for i in range(10))
        base = self.commit("base", **{"a.py": text})
        self.git("mv", "a.py", "b.py")
        self.commit("rename", **{"b.py": text + "extra\n"})
        self.stub_env["PAF_STUB_API_RESPONSES"] = json.dumps(self.gl_answers(31))
        proc = self.vcs("post-review", "7", "--base", base,
                        stdin=json.dumps([dict(self.FINDINGS[0], location="b.py:11")]))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        position = self.posts()[0][1]["position"]
        self.assertEqual((position["old_path"], position["new_path"], position["new_line"]), ("a.py", "b.py", 11))

    def test_paths_with_a_space_or_non_ascii_letters_are_inline_but_deleted_lines_are_not(self):
        self.use("gh")
        base = self.commit("base", **{"a.py": "one\ntwo\n", "del.py": "a\nb\nc\n", "other.py": "1\n2\n3\n"})
        self.commit("change", **{"a.py": "one\ntwo\nthree\n", "del.py": "a\nc\n",
                                 "new file.py": "x\n", "café.py": "y\n"})
        locations = ["new file.py:1", "café.py:1", "a.py:3", "del.py:2", "other.py:3", "a.py:1"]
        self.stub_env["PAF_STUB_API_RESPONSES"] = "{}"
        proc = self.vcs("post-review", "7", "--base", base,
                        stdin=json.dumps([self.finding(loc) for loc in locations]))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "INLINE=3\nOTHER=3\n")
        posts = [p for _, p in self.posts()]
        self.assertEqual([(p["path"], p["line"]) for p in posts if "line" in p],
                         [("new file.py", 1), ("café.py", 1), ("a.py", 3)])
        # del.py and a.py are in the diff (file-level); other.py is not (a plain PR comment).
        self.assertEqual([p.get("path") for p in posts if "line" not in p], ["del.py", None, "a.py"])

    def test_argument_errors_call_no_provider(self):
        self.use("gh")
        for args in (("x7", "--base", "abc"), ("7",), ("7", "--base"), ("7", "--frob", "x"),
                     ("7", "8", "--base", "abc"), ()):
            with self.subTest(args=args):
                self.fresh()
                self.use("gh")
                proc = self.vcs("post-review", *args, stdin=json.dumps(self.FINDINGS))
                self.assertEqual(proc.returncode, 1, proc.stderr)
                self.assertEqual(proc.stdout, "")
                self.assertEqual([c for c in self.calls() if c["argv"][:2] != ["auth", "status"]], [])

    def test_an_option_shaped_base_is_never_read_as_an_option(self):
        self.prepare("gh")
        target = os.path.join(self.root, "written-by-option")
        proc = self.vcs("post-review", "7", "--base", f"--output={target}", stdin=json.dumps(self.FINDINGS))
        self.assertFailed(proc, "could not diff the review base")
        self.assertFalse(os.path.exists(target))
        self.assertEqual(len(self.calls()), 1)  # the auth probe only

    def test_a_failed_gitlab_merge_request_lookup_posts_nothing(self):
        proc = self.post("glab", answers={GL_MR: ["boom", 4]})
        self.assertFailed(proc, "boom", code=4)
        self.assertEqual(proc.stdout, "")
        self.assertEqual(len(self.api_calls()), 1)

    def test_unusable_diff_refs_post_nothing(self):
        proc = self.post("glab", answers={GL_MR: [json.dumps({"diff_refs": None}), 0]})
        self.assertFailed(proc, "diff_refs")
        self.assertEqual(len(self.api_calls()), 1)

    def test_an_unknown_base_posts_nothing(self):
        self.prepare("gh")
        proc = self.vcs("post-review", "7", "--base", "no-such-ref", stdin=json.dumps(self.FINDINGS))
        self.assertFailed(proc, "could not diff the review base")
        self.assertEqual(len(self.calls()), 1)  # the auth probe only


class CommentChangeRequestTests(ChangeRequestRunner, unittest.TestCase):
    def test_both_providers_post_one_comment_from_stdin(self):
        for provider in ("gh", "glab"):
            with self.subTest(provider=provider):
                self.fresh()
                proc = self.run_mr_verb(provider, "comment-change-request", "7", stdin=NASTY_BODY,
                                        answers={f"{GL_MR}/notes": ["{}", 0]})
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout, "COMMENTED=7\n")
                call = self.provider_call()
                if provider == "gh":
                    self.assertEqual(call["argv"], ["pr", "comment", "7", "--body-file", "-"])
                    self.assertEqual(call["stdin"], NASTY_BODY)
                else:
                    self.assertEqual(call["argv"][-3], f"{GL_MR}/notes")
                    self.assertEqual(json.loads(call["stdin"]), {"body": NASTY_BODY})

    def test_an_empty_comment_posts_nothing(self):
        proc = self.run_mr_verb("gh", "comment-change-request", "7", stdin="")
        self.assertFailed(proc, "nothing to post")
        self.assertEqual(self.calls(), [])

    def test_a_failed_gitlab_note_keeps_its_status(self):
        proc = self.run_mr_verb("glab", "comment-change-request", "7", stdin="hi",
                                answers={f"{GL_MR}/notes": ["denied", 3]})
        self.assertFailed(proc, "denied", code=3)
        self.assertEqual(proc.stdout, "")


PAF_REPORT_REPO = "github.com/PeterAugustinak/agentic-factory"
PAF_REPORT_URL = "https://github.com/PeterAugustinak/agentic-factory/issues/301"


class ReportPafProblemTests(VcsRunner, unittest.TestCase):
    """`report-paf-problem` posts to the fixed PAF repository, never the origin."""

    def report(self, *args, stdin=NASTY_BODY, cwd=None, **stub_env):
        self.install_stub("gh")
        self.stub_env["PAF_STUB_OUTPUT"] = PAF_REPORT_URL + "\n"
        self.stub_env.update(stub_env)
        return self.vcs("report-paf-problem", *(args or ("--type", "bug", "--title", NASTY_TITLE)),
                        stdin=stdin, cwd=cwd)

    def write_version(self, config_dir, text):
        os.makedirs(os.path.join(config_dir, "paf"), exist_ok=True)
        with open(os.path.join(config_dir, "paf", "VERSION"), "w") as f:
            f.write(text)

    def create_call(self):
        calls = self.calls()
        self.assertEqual(len(calls), 2, calls)
        self.assertEqual(calls[0]["argv"], ["auth", "status"])
        return calls[1]

    def test_posts_to_the_paf_repository_whatever_the_origin(self):
        argv = ["issue", "create", "-R", PAF_REPORT_REPO, "--title", f"Bug: {NASTY_TITLE}",
                "--body-file", "-"]
        for origin in (GITHUB, GITLAB, "https://example.com/x/y.git", None):
            with self.subTest(origin=origin):
                self.fresh()
                if origin:
                    self.set_origin(origin)
                proc = self.report()
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(self.create_call()["argv"], argv)

    def test_works_outside_any_git_repository(self):
        proc = self.report(cwd=self.home)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.create_call()["argv"][3], PAF_REPORT_REPO)

    def test_type_sets_the_title_prefix_and_no_label(self):
        for kind, prefix in (("bug", "Bug: "), ("suggestion", "Suggestion: ")):
            with self.subTest(kind=kind):
                self.fresh()
                proc = self.report("--type", kind, "--title", "T")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                argv = self.create_call()["argv"]
                self.assertEqual(argv[argv.index("--title") + 1], f"{prefix}T")
                self.assertNotIn("--label", argv)

    def test_prints_the_identifier_lines(self):
        proc = self.report()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(proc.stdout.startswith(f"NUMBER=301\nURL={PAF_REPORT_URL}\n---\n"),
                        proc.stdout)

    def test_body_goes_to_stdin_followed_by_the_installed_version(self):
        self.write_version(os.path.join(self.home, ".claude"), "  0.44.0\n")
        proc = self.report()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        call = self.create_call()
        self.assertEqual(call["stdin"], f"{NASTY_BODY}\n\nPAF version: 0.44.0\n")
        self.assertNotIn(NASTY_BODY, call["argv"])

    def test_version_honours_claude_config_dir(self):
        self.write_version(os.path.join(self.home, ".claude"), "0.1.0\n")
        config = self._mkdir("config")
        self.write_version(config, "0.44.0\n")
        proc = self.report(CLAUDE_CONFIG_DIR=config)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.create_call()["stdin"].endswith("\n\nPAF version: 0.44.0\n"))

    def test_missing_or_empty_version_is_unknown(self):
        for content in (None, " \n"):
            with self.subTest(content=content):
                self.fresh()
                if content is not None:
                    self.write_version(os.path.join(self.home, ".claude"), content)
                proc = self.report()
                self.assertEqual(proc.returncode, 0, proc.stderr)
                stdin = self.create_call()["stdin"]
                self.assertTrue(stdin.endswith("\n\nPAF version: unknown (no installed VERSION file)\n"))
                self.assertNotIn(self.home, stdin)

    def test_an_unreadable_or_directory_version_is_unknown(self):
        for kind in ("unreadable", "directory"):
            with self.subTest(kind=kind):
                self.fresh()
                version = os.path.join(self.home, ".claude", "paf", "VERSION")
                if kind == "directory":
                    os.makedirs(version)
                else:
                    if os.geteuid() == 0:
                        self.skipTest("root reads any file")
                    self.write_version(os.path.join(self.home, ".claude"), "0.44.0\n")
                    os.chmod(version, 0)
                try:
                    proc = self.report()
                finally:
                    if kind == "unreadable":
                        os.chmod(version, 0o644)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertTrue(self.create_call()["stdin"].endswith(
                    "\n\nPAF version: unknown (no installed VERSION file)\n"))

    def test_missing_stdin_fails_instead_of_hanging(self):
        try:
            primary, replica = os.openpty()
        except (AttributeError, OSError) as exc:
            self.skipTest(f"no pty available: {exc}")
        self.addCleanup(os.close, primary)
        self.addCleanup(os.close, replica)
        self.install_stub("gh")
        proc = subprocess.run(
            [str(PAF_VCS), "report-paf-problem", "--type", "bug", "--title", "T"],
            cwd=self.home, stdin=replica, capture_output=True, text=True,
            env=self.env(), timeout=10,
        )
        self.assertFailed(proc, "report-paf-problem: expected content on stdin")
        self.assertEqual(self.calls(), [])

    def test_bad_arguments_and_an_empty_body_call_no_cli(self):
        cases = {
            ("--title", "T"): "--type must be 'bug' or 'suggestion'",
            ("--type", "feature", "--title", "T"): "--type must be 'bug' or 'suggestion'",
            ("--type", "bug"): "--title is required",
            ("--type", "bug", "--title", "T", "--label", "x"): "unknown flag '--label'",
        }
        for args, fragment in cases.items():
            with self.subTest(args=args):
                self.fresh()
                self.assertFailed(self.report(*args), fragment)
                self.assertEqual(self.calls(), [])
        self.fresh()
        self.assertFailed(self.report(stdin=""), "the body on stdin is empty")
        self.assertEqual(self.calls(), [])

    def test_gh_not_installed_posts_nothing(self):
        proc = self.vcs("report-paf-problem", "--type", "bug", "--title", "T", stdin="b")
        self.assertFailed(proc, "'gh' is required but not installed")
        self.assertEqual(self.calls(), [])

    def test_gh_not_authenticated_posts_nothing(self):
        proc = self.report(PAF_STUB_AUTH_RC="1")
        self.assertFailed(proc, "'gh' is not authenticated")
        self.assertEqual([c["argv"] for c in self.calls()], [["auth", "status"]])

    def test_a_failed_create_surfaces_its_output_and_status(self):
        proc = self.report(PAF_STUB_RC="4", PAF_STUB_OUTPUT="", PAF_STUB_STDERR="boom\n")
        self.assertEqual(proc.returncode, 4)
        self.assertIn("boom", proc.stderr)
        self.assertEqual(proc.stdout, "")


if __name__ == "__main__":
    unittest.main()
