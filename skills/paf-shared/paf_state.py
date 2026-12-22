"""The key of PAF's per-feature state, shared by the paf-shared helpers.

A feature's state — cost ledger, run markers, hand-off fingerprint, hand-off
snapshot, review and convention input files — is keyed by the repository that all
its git worktrees share, so a run in any worktree sees, and can remove, what a run
in another one wrote.

The shared folder comes from the common git directory: its parent when it is named
`.git` (the main checkout's top-level folder), otherwise the directory itself (a
bare repository, a submodule).

This is the state key only. A helper that reads the working tree must keep running
git and reading files in the worktree it was started in.
"""

import hashlib
import os
import subprocess


class StateKeyError(Exception):
    """git cannot name the shared repository (not a repository, git missing or
    too old)."""


def shared_root() -> str:
    """The absolute folder that identifies the repository, the same from every
    worktree and subdirectory of it."""
    args = ["rev-parse", "--path-format=absolute", "--git-common-dir"]
    try:
        proc = subprocess.run(["git", *args], capture_output=True)
    except OSError as exc:
        raise StateKeyError(f"cannot run git: {exc}") from exc
    if proc.returncode != 0:
        stderr = proc.stderr.decode(errors="replace").strip()
        raise StateKeyError(f"`git {' '.join(args)}` failed: {stderr}")
    common_dir = os.fsdecode(proc.stdout.strip())
    # A git that does not know `--path-format` echoes it and still exits 0; that text
    # would be one key for every repository.
    if not os.path.isabs(common_dir):
        raise StateKeyError(f"`git {' '.join(args)}` gave no absolute path: {common_dir!r}")
    parent, name = os.path.split(common_dir)
    return parent if name == ".git" else common_dir


def state_key() -> str:
    """The shared repository as a folder name."""
    # A hash, not a path-to-dashes slug: distinct repositories must never share state.
    return hashlib.sha256(os.fsencode(shared_root())).hexdigest()[:16]
