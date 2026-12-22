"""Tests for skills/paf-shared/paf_state.py.

Which folder identifies a repository is defined by what git reports, so every test
runs against real, throwaway git repositories, with git's global and system config
disabled so the developer's own config cannot leak in.
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.support import STATE, chdir, load_module

state = load_module(STATE, "paf_state_under_test")


class SharedRootTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        patcher = mock.patch.dict(os.environ, {
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
        })
        patcher.start()
        self.addCleanup(patcher.stop)
        self.repo = self.make_repo("repo")

    def git(self, *args, cwd=None):
        subprocess.run(["git", *args], cwd=cwd or self.repo, check=True, capture_output=True)

    def make_repo(self, name):
        repo = self.tmp / name
        repo.mkdir()
        self.git("init", "-q", "-b", "develop", cwd=repo)
        self.git("commit", "-q", "--allow-empty", "-m", "base", cwd=repo)
        return repo

    def root_from(self, folder):
        with chdir(folder):
            return state.shared_root()

    def test_main_checkout_is_its_top_level_folder(self):
        self.assertEqual(self.root_from(self.repo), str(self.repo))

    def test_subdirectory_gives_the_top_level_folder(self):
        (self.repo / "sub").mkdir()
        self.assertEqual(self.root_from(self.repo / "sub"), str(self.repo))

    def test_linked_worktree_gives_the_main_checkout(self):
        wt = self.tmp / "wt"
        self.git("worktree", "add", "-q", "-b", "x", str(wt))
        self.assertEqual(self.root_from(wt), str(self.repo))

    def test_worktree_of_a_bare_repository_gives_the_bare_folder(self):
        bare, wt = self.tmp / "bare.git", self.tmp / "wt"
        self.git("clone", "-q", "--bare", str(self.repo), str(bare))
        self.git("worktree", "add", "-q", str(wt), "develop", cwd=bare)
        self.assertEqual(self.root_from(wt), str(bare))
        self.assertEqual(self.root_from(bare), str(bare))

    def test_submodule_does_not_share_its_parents_key(self):
        self.make_repo("lib")
        self.git("-c", "protocol.file.allow=always", "submodule", "add", "-q",
                 str(self.tmp / "lib"), "lib")
        self.assertEqual(self.root_from(self.repo / "lib"),
                         str(self.repo / ".git" / "modules" / "lib"))

    def test_two_repositories_have_different_keys(self):
        other = self.make_repo("other")
        keys = []
        for repo in (self.repo, other):
            with chdir(repo):
                keys.append(state.state_key())
        self.assertNotEqual(*keys)

    def test_outside_a_repository_raises(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        with self.assertRaises(state.StateKeyError):
            self.root_from(plain)

    def test_git_without_path_format_raises(self):
        # Such a git echoes the option it does not know and still exits 0.
        fake = self.tmp / "git"
        fake.write_text("#!/bin/sh\nprintf '%s\\n' --path-format=absolute .git\n")
        fake.chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": str(self.tmp)}):
            with self.assertRaises(state.StateKeyError):
                self.root_from(self.repo)

    def test_missing_git_raises(self):
        with mock.patch.dict(os.environ, {"PATH": str(self.tmp)}):
            with self.assertRaises(state.StateKeyError):
                self.root_from(self.repo)


if __name__ == "__main__":
    unittest.main()
