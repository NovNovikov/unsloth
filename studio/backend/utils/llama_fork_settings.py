"""Local settings for the NovNovikov llama.cpp fork."""

import os
import re
import subprocess
import sys

import structlog

from core.inference.llama_server_args import _flag_name
from utils.native_path_leases import child_env_without_native_path_secret
from utils.paths.storage_roots import cache_root

REPO = "https://github.com/NovNovikov/llama.cpp.git"
BRANCH = "unsloth/llama-b13171"
DISABLED_FLAG = "--no-slot-save-auto"
_LIMIT_ENV = "LLAMA_ARG_SLOT_SAVE_MAX_MB"
_IDLE_ENV = "LLAMA_ARG_SLOT_SAVE_IDLE_SECONDS"
_DEFAULT_LIMIT_MIB = 10000
_DEFAULT_IDLE_S = 15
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
        and DISK_CACHE_FLAGS <= {_flag_name(flag) for flag in caps.get("flags") or {}}
    )


def _without_flags(argv, switches, values):
    result = []
    i = 0
    while i < len(argv):
        token = argv[i]
        flag = _flag_name(token)
        if flag in switches:
            i += 1
        elif flag in values:
            i += 1
            if "=" not in token and i < len(argv) and _flag_name(argv[i]) is None:
                i += 1
        else:
            result.append(token)
            i += 1
    return result


def _flag_present(argv, *flags):
    return any(_flag_name(token) in flags for token in argv)


def _env_override(env, name):
    if sys.platform == "win32":
        value = next((v for k, v in env.items() if k.upper() == name), "")
    else:
        value = env.get(name, "")
    return value.strip()


def competing_disk_cache(argv, env):
    return _flag_present(argv, "--cache-disk", "-cdisk") or bool(
        _env_override(env, "LLAMA_ARG_CACHE_DISK")
    )


def _int_override(env, name, minimum):
    raw = _env_override(env, name)
    if not re.fullmatch(r"[+-]?\d{1,10}", raw):
        return None
    value = int(raw)
    return value if minimum <= value <= 2147483647 else None


def disk_cache_catalog(env):
    # Never publish a cache path or arbitrary environment text.
    return {
        "fork_disk_cache_competing_env": competing_disk_cache((), env),
        "fork_disk_cache_env_max_mib": _int_override(env, _LIMIT_ENV, 0),
        "fork_disk_cache_env_idle_s": _int_override(env, _IDLE_ENV, -1),
    }


def cache_launch(argv, env, caps):
    """Apply the disk cache policy to one actual spawn, not to the retry recipe."""
    supported = supports_disk_cache(caps)
    enabled = (
        supported
        and not _flag_present(argv, DISABLED_FLAG)
        and not competing_disk_cache(argv, env)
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
    if not _flag_present(command, "--slot-save-auto"):
        command.append("--slot-save-auto")
    if not _flag_present(command, "--slot-save-max-mb") and not _env_override(
        env, _LIMIT_ENV
    ):
        command += ["--slot-save-max-mb", str(_DEFAULT_LIMIT_MIB)]
    if not _flag_present(command, "--slot-save-incremental"):
        command.append("--slot-save-incremental")
    if not _flag_present(command, "--slot-save-idle-seconds") and not _env_override(
        env, _IDLE_ENV
    ):
        command += ["--slot-save-idle-seconds", str(_DEFAULT_IDLE_S)]
    return command, env, True


def installed_fork_commit(binary):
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
    return match.group(1).lower()


def fork_status(installed):
    env = child_env_without_native_path_secret()
    no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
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
    latest = match_remote.group(1).lower()
    return {
        "installed": installed,
        "latest": latest[: len(installed)],
        "update_available": not latest.startswith(installed),
        "url": "https://github.com/NovNovikov/llama.cpp/tree/" + BRANCH,
    }
