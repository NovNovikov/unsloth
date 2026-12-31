"""Local settings for the NovNovikov llama.cpp fork."""

import os
import re
import subprocess
import sys

import structlog

from utils.native_path_leases import child_env_without_native_path_secret
from utils.paths.storage_roots import cache_root

REPO = "https://github.com/NovNovikov/llama.cpp.git"
BRANCH = "unsloth/llama-b13171"
DISABLED_FLAG = "--no-slot-save-auto"
DISK_CACHE_FLAGS = frozenset(
    {
        "--slot-save-auto",
        "--slot-save-path",
        "--slot-save-max-mb",
        "--slot-save-incremental",
        "--slot-save-idle-seconds",
    }
)
_SWITCHES = frozenset({DISABLED_FLAG, "--slot-save-auto", "--slot-save-incremental"})
_VALUES = frozenset({"--slot-save-max-mb", "--slot-save-idle-seconds"})
_AUTO_ENV_FLAGS = frozenset(
    {
        "LLAMA_ARG_SLOT_SAVE_AUTO",
        "LLAMA_ARG_SLOT_SAVE_INCREMENTAL",
        "LLAMA_ARG_SLOT_SAVE_IDLE_SECONDS",
    }
)
logger = structlog.get_logger(__name__)


def supports_disk_cache(caps):
    return bool(
        caps.get("help_probe_ok", True)
        and DISK_CACHE_FLAGS <= (caps.get("flags") or {}).keys()
    )


def _without_flags(argv, switches, values):
    result = []
    i = 0
    while i < len(argv):
        token = argv[i]
        flag, eq, _ = token.partition("=")
        if flag in switches:
            i += 1
        elif flag in values:
            i += 1
            if not eq and i < len(argv) and not argv[i].startswith("--"):
                i += 1
        else:
            result.append(token)
            i += 1
    return result


def _flag_present(argv, *flags):
    return any(token.split("=", 1)[0] in flags for token in argv)


def cache_launch(argv, env, caps):
    """Apply the disk cache policy to one actual spawn, not to the retry recipe."""
    supported = supports_disk_cache(caps)
    enabled = (
        supported
        and DISABLED_FLAG not in argv
        and not _flag_present(argv, "--cache-disk", "-cdisk")
        and not env.get("LLAMA_ARG_CACHE_DISK", "").strip()
    )
    if enabled:
        directory = cache_root() / "llama-fork-disk-cache"
        # Upstream protects Windows llama-server builds without Unicode slot paths.
        if sys.platform == "win32" and not str(directory).isascii():
            logger.warning(
                "Skipping the fork disk cache: non-ASCII Windows path",
                path=str(directory),
            )
            enabled = False
        else:
            try:
                directory.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                logger.warning("Could not create the fork disk cache", error=str(exc))
                enabled = False
    if not enabled:
        # UI fields stored on a model must not make it unloadable on the stock binary.
        # Preserve its native manual slot-save path or an explicit competing cache.
        return (
            _without_flags(argv, _SWITCHES, _VALUES),
            {k: v for k, v in env.items() if k.upper() not in _AUTO_ENV_FLAGS},
            False,
        )
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    command = _without_flags(argv, {DISABLED_FLAG}, {"--slot-save-path"})
    command += ["--slot-save-path", str(directory)]
    if "--slot-save-auto" not in command:
        command.append("--slot-save-auto")
    if not _flag_present(command, "--slot-save-max-mb"):
        command += ["--slot-save-max-mb", "10000"]
    if "--slot-save-incremental" not in command:
        command.append("--slot-save-incremental")
    if not _flag_present(command, "--slot-save-idle-seconds"):
        command += ["--slot-save-idle-seconds", "15"]
    return command, env, True


def fork_status(binary):
    env = child_env_without_native_path_secret()
    no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    result = subprocess.run(
        [str(binary), "--version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
        creationflags=no_window,
        env=env,
    )
    output = "\n".join((result.stdout or "", result.stderr or ""))
    match = re.search(
        r"version:[^\r\n]*\bcommit\s+([0-9a-f]{7,40})\b", output, re.I
    ) or re.search(
        r"version:\s*\d+\s*\(([0-9a-f]{7,40})\)",
        output,
        re.I,
    )
    if result.returncode or not match:
        raise RuntimeError("Cannot determine the compiled llama-server commit")
    remote = subprocess.run(
        ["git", "ls-remote", REPO, "refs/heads/" + BRANCH],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
        creationflags=no_window,
        env=env,
    )
    match_remote = re.fullmatch(
        r"([0-9a-f]{40})\s+" + re.escape("refs/heads/" + BRANCH),
        remote.stdout.strip(),
        re.I,
    )
    if remote.returncode or not match_remote:
        raise RuntimeError("Cannot check the GitHub branch")
    installed, latest = match.group(1).lower(), match_remote.group(1).lower()
    return {
        "installed": installed,
        "latest": latest[: len(installed)],
        "update_available": not latest.startswith(installed),
        "url": "https://github.com/NovNovikov/llama.cpp/tree/" + BRANCH,
    }
