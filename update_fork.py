#!/usr/bin/env python3
"""Fast-forward this clean NovNovikov Studio checkout, then rebuild it locally."""

from pathlib import Path
import os
import re
import subprocess
import sys

FORK_URL = "https://github.com/NovNovikov/unsloth.git"
FORK_REMOTES = {
    FORK_URL,
    "https://github.com/NovNovikov/unsloth",
    "git@github.com:NovNovikov/unsloth.git",
    "git@github.com:NovNovikov/unsloth",
    "ssh://git@github.com/NovNovikov/unsloth.git",
    "ssh://git@github.com/NovNovikov/unsloth",
}


class UpdateRefused(RuntimeError):
    pass


def _git(root, *args):
    return subprocess.check_output(
        ["git", "-C", str(root), *args], text=True, encoding="utf-8"
    ).strip()


def _verify_checkout(root):
    # A nested folder, another repo or an inherited Git work-tree must never be
    # turned into the target of an update.
    if Path(_git(root, "rev-parse", "--show-toplevel")).resolve() != root.resolve():
        raise UpdateRefused("Run this updater from the fork's own source checkout.")
    origin = _git(root, "remote", "get-url", "--all", "origin").splitlines()
    if len(origin) != 1 or origin[0] not in FORK_REMOTES:
        raise UpdateRefused("origin is not NovNovikov/unsloth; nothing was changed.")
    if _git(root, "branch", "--show-current") != "main":
        raise UpdateRefused("Switch to main yourself; no branch was changed.")
    if _git(root, "status", "--porcelain", "--untracked-files=normal"):
        raise UpdateRefused("The checkout is dirty. Commit or save your work before updating.")
    # A merge/cherry-pick/rebase may be in progress even if the index is clean.
    for name in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply"):
        path = Path(_git(root, "rev-parse", "--git-path", name))
        if (root / path).exists():
            raise UpdateRefused("Finish the Git operation already in progress before updating.")


def update(root, installer_args=()):
    root = Path(root).resolve()
    # Do not let inherited repository overrides point git at an unrelated tree.
    if any(os.environ.get(key) for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")):
        raise UpdateRefused("Clear Git checkout override variables before updating.")
    if any(arg == "--package" or arg.startswith("--package=") for arg in installer_args):
        raise UpdateRefused("The fork updater cannot install another package.")
    _verify_checkout(root)
    previous = _git(root, "rev-parse", "HEAD")
    # Fetch the exact fork branch, independent of upstream tracking/pull settings.
    _git(root, "fetch", "--no-tags", FORK_URL, "refs/heads/main")
    target = _git(root, "rev-parse", "--verify", "FETCH_HEAD^{commit}")
    if not re.fullmatch(r"[0-9a-f]{40,64}", target):
        raise UpdateRefused("The fetched fork revision is not a commit.")
    _verify_checkout(root)
    if _git(root, "rev-parse", "HEAD") != previous:
        raise UpdateRefused("HEAD changed while fetching; retry after finishing your changes.")
    ancestor = subprocess.run(
        ["git", "-C", str(root), "merge-base", "--is-ancestor", previous, target],
        check=False,
    )
    if ancestor.returncode != 0:
        raise UpdateRefused("Local main is ahead of or diverged from fork main. No files replaced.")
    # merge --ff-only preserves local history and refuses conflicting changes.
    _git(root, "merge", "--ff-only", "--no-overwrite-ignore", target)
    if _git(root, "rev-parse", "HEAD") != target:
        raise UpdateRefused("The checkout did not reach the fetched revision.")
    _verify_checkout(root)

    # Rebuild even at the same commit, so retrying an interrupted install works.
    print(f"Studio source: {previous[:12]} -> {target[:12]}. Rebuilding locally.", flush=True)
    if sys.platform == "win32":
        system_root = os.environ.get("SystemRoot", r"C:\Windows")
        powershell = Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        argv = [str(powershell), "-NoProfile", "-File", str(root / "install.ps1"), "--local"]
    else:
        argv = ["bash", str(root / "install.sh"), "--local"]
    subprocess.run([*argv, *installer_args], cwd=root, check=True)
    print(f"Studio source {target} installed successfully.", flush=True)


if __name__ == "__main__":
    try:
        # Keep model/storage/engine selections and explicit installer options.
        update(Path(__file__).resolve().parent, sys.argv[1:])
    except (OSError, subprocess.SubprocessError, UpdateRefused) as exc:
        print(f"Studio update stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
