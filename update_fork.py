#!/usr/bin/env python3
"""Fast-forward this clean NovNovikov Studio checkout, then rebuild it locally."""

from pathlib import Path
import json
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


def _install_home(root, env):
    """Match the installers' root precedence, including cwd-relative paths."""
    for name in ("UNSLOTH_STUDIO_HOME", "STUDIO_HOME", "UNSLOTH_HOME"):
        value = env.get(name, "").strip()
        if value:
            path = Path(value).expanduser()
            if name == "UNSLOTH_HOME":
                path = path / "studio"
            return (root / path).resolve()
    # Windows install.ps1 follows USERPROFILE even when it was redirected.
    profile_key = "USERPROFILE" if sys.platform == "win32" else "HOME"
    profile = Path(env.get(profile_key) or Path.home())
    return (profile / ".unsloth" / "studio").resolve()


_TRUE_VALUES = {"1", "true", "yes", "on"}
_FALSE_VALUES = {"0", "false", "no", "off"}


def _recorded_no_torch(home):
    """Same manifest-first and marker-fallback policy as Studio's updater."""
    venv = home / "unsloth_studio"
    try:
        data = json.loads((venv / "unsloth_install_manifest.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        data = {}
    value = data.get("no_torch") if isinstance(data, dict) else None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in _TRUE_VALUES | _FALSE_VALUES:
            return normalized in _TRUE_VALUES
    return True if (venv / ".unsloth-no-torch").is_file() else None


def _managed_llama_path(root, env):
    """Match setup's master-root, custom Studio root and legacy layout."""
    master = env.get("UNSLOTH_HOME", "").strip()
    if master:
        return Path(os.path.abspath(root / Path(master).expanduser())) / "llama.cpp"
    # Preserve the installer spelling of a custom root. Resolve for identity
    # comparisons only: following a parent junction changes its path string.
    for name in ("UNSLOTH_STUDIO_HOME", "STUDIO_HOME"):
        value = env.get(name, "").strip()
        if value:
            home_lexical = Path(os.path.abspath(root / Path(value).expanduser()))
            break
    else:
        home_lexical = _install_home(root, env)
    home = home_lexical.resolve()
    profile_key = "USERPROFILE" if sys.platform == "win32" else "HOME"
    profile = Path(env.get(profile_key) or Path.home())
    legacy = (profile / ".unsloth" / "studio").resolve()
    if home == legacy:
        # A redirected studio junction is not the engine's directory.
        return Path(os.path.abspath(profile / ".unsloth")) / "llama.cpp"
    return home_lexical / "llama.cpp"


def _existing_llama_build(root, env):
    directory = _managed_llama_path(root, env)
    try:
        # strict follows junctions/symlinks and raises for a broken target.
        target = directory.resolve(strict=True)
    except FileNotFoundError:
        # A dangling engine link is not permission to install over it.
        if directory.is_symlink() or getattr(directory, "is_junction", lambda: False)():
            raise UpdateRefused("The existing llama.cpp link has no reachable target.")
        return None
    if sys.platform == "win32":
        binaries = ("llama-server.exe", "build/bin/llama-server.exe", "build/bin/Release/llama-server.exe")
        found = any((target / name).is_file() for name in binaries)
    else:
        binaries = ("llama-server", "build/bin/llama-server")
        found = any((target / name).is_file() and os.access(target / name, os.X_OK) for name in binaries)
    if found:
        # Keep the canonical managed location exactly as setup expects. The
        # platform installer also verifies directory identity before deletion.
        return directory
    if directory.is_symlink() or getattr(directory, "is_junction", lambda: False)():
        raise UpdateRefused("The selected local llama.cpp build has no llama-server executable.")
    return None


def _preserved_installer_args(root, installer_args, env):
    args = list(installer_args)
    # PowerShell switch labels are case-insensitive.
    arg_names = {arg.casefold() for arg in args} if sys.platform == "win32" else set(args)
    if "--skip-autostart" not in arg_names:
        args.append("--skip-autostart")
    # Explicit caller intent wins over the installed mode. The upstream
    # installers interpret both the --no-torch flag and UNSLOTH_NO_TORCH.
    no_torch_setting = env.get("UNSLOTH_NO_TORCH", "").strip().lower()
    full_upgrade = env.get("UNSLOTH_TORCH_UPGRADE", "").strip().lower() in _TRUE_VALUES
    if (
        "--no-torch" not in arg_names
        and no_torch_setting not in _TRUE_VALUES | _FALSE_VALUES
        and not full_upgrade
        and _recorded_no_torch(_install_home(root, env)) is True
    ):
        args.append("--no-torch")
    # Studio updates do not replace an existing engine. An explicit local engine
    # selection is authoritative; otherwise use the exact installed directory,
    # including a user junction or a copied/manual canonical build.
    if "--with-llama-cpp-dir" not in arg_names and not env.get("UNSLOTH_LOCAL_LLAMA_CPP_DIR", "").strip():
        existing = _existing_llama_build(root, env)
        if existing is not None:
            args.extend(["--with-llama-cpp-dir", str(existing)])
    return args


def update(root, installer_args=()):
    root = Path(root).resolve()
    # Do not let inherited repository overrides point git at an unrelated tree.
    if any(os.environ.get(key) for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")):
        raise UpdateRefused("Clear Git checkout override variables before updating.")
    arg_names = {arg.casefold() for arg in installer_args}
    if any(arg == "--package" or arg.startswith("--package=") for arg in arg_names):
        raise UpdateRefused("The fork updater cannot install another package.")
    if arg_names & {"--tauri", "--shortcuts-only"}:
        raise UpdateRefused("The fork updater must rebuild the full source Studio.")
    if os.environ.get("UNSLOTH_STUDIO_STAGE_ROOT", "").strip():
        raise UpdateRefused("Clear UNSLOTH_STUDIO_STAGE_ROOT before updating the source.")
    # Record the current installation mode before moving the source tree.
    installer_args = _preserved_installer_args(root, installer_args, os.environ)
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
        # RemoteSigned applies only to this PowerShell process. The initial
        # installer uses the same policy; a later terminal has no inherited
        # Process setting. Computer/user Group Policy still takes precedence.
        argv = [
            str(powershell), "-NoProfile", "-ExecutionPolicy", "RemoteSigned",
            "-File", str(root / "install.ps1"), "--local",
        ]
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
