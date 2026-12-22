"""Local settings for the NovNovikov llama.cpp fork."""

import os
import re
import subprocess

from utils.paths.storage_roots import cache_root

REPO = "https://github.com/NovNovikov/llama.cpp.git"
BRANCH = "unsloth/llama-b13171"


def cache_arguments(binary, argv):
    # This switch belongs to a model's existing Extra Arguments, never a global setting.
    if "--slot-save-auto" not in argv:
        return []
    # Do not break an alternate server that lacks the fork's flags.
    result = subprocess.run([str(binary), "--help"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode or "--slot-save-auto" not in result.stdout:
        raise RuntimeError("The selected llama-server does not support the disk prompt cache")
    directory = cache_root() / "llama-fork-disk-cache"
    directory.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    args = ["--slot-save-path", str(directory)]
    if not any(arg == "--slot-save-max-mb" or arg.startswith("--slot-save-max-mb=") for arg in argv):
        args += ["--slot-save-max-mb", "4096"]
    return args


def fork_status(binary):
    result = subprocess.run([str(binary), "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    match = re.search(r"commit\s+([0-9a-f]{7,40})", result.stdout + result.stderr, re.I)
    if result.returncode or not match:
        raise RuntimeError("Cannot determine the compiled llama-server commit")
    remote = subprocess.run(["git", "ls-remote", REPO, "refs/heads/" + BRANCH], capture_output=True, text=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    match_remote = re.match(r"^([0-9a-f]{40})\s", remote.stdout, re.I)
    if remote.returncode or not match_remote:
        raise RuntimeError("Cannot check the GitHub branch")
    installed, latest = match.group(1).lower(), match_remote.group(1).lower()
    return {"installed": installed, "latest": latest[:len(installed)], "update_available": not latest.startswith(installed), "url": "https://github.com/NovNovikov/llama.cpp/tree/" + BRANCH}
