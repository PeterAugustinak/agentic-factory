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
PROVIDER_VERB_ARGS = {**SIMPLE_ARGS, **EPIC_ARGS}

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
        for verb in (*STDIN_VERBS, "create-epic"):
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


class EditIssueTests(VcsRunner, unittest.TestCase):
    """edit-issue --append: read the description, write it back unchanged plus the appendix."""

    VIEW_ARGV = {"gh": ["issue", "view", "61", "--json", "body"],
                 "glab": ["issue", "view", "-R", GLAB_REPO, "61", "--output", "json"]}
    FIELD = {"gh": "body", "glab": "description"}
    APPENDIX = "## For implementation agent\n\n<details>\n$(id) `id` 'q' \"d\"\n</details>"

    def edit(self, provider, view, stdin=None, **stub_env):
        self.use(provider)
        self.stub_env["PAF_STUB_VIEW_OUTPUT"] = view
        self.stub_env.update(stub_env)
        return self.vcs("edit-issue", "61", "--append",
                        stdin=self.APPENDIX if stdin is None else stdin)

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
                    self.assertEqual(len(self.calls()), 2)  # auth probe and view, no edit
                    self.assertEqual(proc.stdout, "")

    def test_a_failed_view_never_edits_and_keeps_its_status(self):
        for provider in ("gh", "glab"):
            with self.subTest(provider=provider):
                self.fresh()
                proc = self.edit(provider, self.view_of(provider, "orig"), PAF_STUB_VIEW_RC="5")
                self.assertEqual(proc.returncode, 5, proc.stderr)
                self.assertEqual(len(self.calls()), 2)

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
            (("edit-issue", "61"), "edit-issue: --append is required"),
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


if __name__ == "__main__":
    unittest.main()
