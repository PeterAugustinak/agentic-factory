"""Shared test helpers.

PAF's deterministic scripts live at paths that are not importable names —
`hooks/PreToolUse-agent-guard.py` and `skills/paf-shared/paf-report-cost.py` both
contain hyphens, and neither directory is a package. They are loaded by file path
instead, which is also the honest thing to test: the tests exercise the exact file
the installer ships. `skills/paf-shared/paf-vcs` is a Bash script, and
`skills/paf-shared/paf-fingerprint.py`, `skills/paf-shared/paf-review-input.py` and
`skills/paf-shared/paf-snapshot.py` are defined by what git reports in a real
repository, so their tests run the shipped file as a subprocess rather than
loading it. `skills/paf-shared/paf-headless.py` starts and signals processes, so
its tests run it as a subprocess too, against a stub `claude` on `PATH`.
`skills/paf-shared/paf_state.py` has an importable name, and is loaded by path only
because its folder is not a package.
"""

import contextlib
import importlib.util
import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

AGENT_GUARD = REPO_ROOT / "hooks" / "PreToolUse-agent-guard.py"
REPORT_COST = REPO_ROOT / "skills" / "paf-shared" / "paf-report-cost.py"
PAF_VCS = REPO_ROOT / "skills" / "paf-shared" / "paf-vcs"
FINGERPRINT = REPO_ROOT / "skills" / "paf-shared" / "paf-fingerprint.py"
REVIEW_INPUT = REPO_ROOT / "skills" / "paf-shared" / "paf-review-input.py"
SNAPSHOT = REPO_ROOT / "skills" / "paf-shared" / "paf-snapshot.py"
READINESS = REPO_ROOT / "skills" / "paf-shared" / "paf-readiness.py"
STATE = REPO_ROOT / "skills" / "paf-shared" / "paf_state.py"
HEADLESS = REPO_ROOT / "skills" / "paf-shared" / "paf-headless.py"
INSTALL = REPO_ROOT / "scripts" / "install.sh"
UNINSTALL = REPO_ROOT / "scripts" / "uninstall.sh"


@contextlib.contextmanager
def chdir(folder):
    """`contextlib.chdir`, which Python has only from 3.11 on."""
    previous = os.getcwd()
    os.chdir(folder)
    try:
        yield
    finally:
        os.chdir(previous)


def load_module(path, name):
    """Import a Python file by path under an arbitrary module name.

    Both targets guard their entry point with `if __name__ == "__main__"`, so
    importing them runs only module-level definitions — no side effects.
    """
    spec = importlib.util.spec_from_file_location(name, str(path))
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
