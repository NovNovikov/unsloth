import subprocess
from unittest.mock import Mock

import pytest

from utils import llama_fork_settings as settings


def _caps():
    return {
        "found": True,
        "help_probe_ok": True,
        "flags": dict.fromkeys(settings.DISK_CACHE_FLAGS, "supported"),
        "supports_cache_ram": True,
        "supports_cache_idle_slots": True,
        "ctx_checkpoints_flag": "--ctx-checkpoints",
    }


def test_per_model_server_arguments(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "cache_root", lambda: tmp_path)
    argv = ["server", "--slot-save-path", "upstream manual cache", "--slot-save-auto"]
    args, _, enabled = settings.cache_launch(argv, {}, _caps())
    assert enabled
    path = tmp_path / "llama-fork-disk-cache"
    assert args == [
        "server",
        "--slot-save-auto",
        "--slot-save-path",
        str(path),
        "--slot-save-max-mb",
        "10000",
        "--slot-save-incremental",
        "--slot-save-idle-seconds",
        "15",
    ]
    assert path.is_dir()
    assert argv[2] == "upstream manual cache"

    custom, _, enabled = settings.cache_launch(
        argv + ["--slot-save-max-mb", "0", "--slot-save-idle-seconds", "-1"],
        {},
        _caps(),
    )
    assert enabled
    for flag, value in [
        ("--slot-save-max-mb", "0"),
        ("--slot-save-idle-seconds", "-1"),
    ]:
        assert custom.count(flag) == 1 and custom[custom.index(flag) + 1] == value


@pytest.mark.parametrize(
    "mode", ["opt-out", "stock", "competing", "windows_unicode", "unwritable"]
)
def test_only_applicable_cache_options_reach_child(monkeypatch, tmp_path, mode):
    root = tmp_path / ("не-ascii" if mode == "windows_unicode" else "cache")
    if mode == "unwritable":
        root.write_text("not a directory")
    monkeypatch.setattr(settings, "cache_root", lambda: root)
    if mode == "windows_unicode":
        # Don't change sys.platform process-wide (pathlib uses it internally).
        monkeypatch.setattr(settings, "sys", Mock(platform="win32"))
    args = [
        "server",
        "--slot-save-path",
        "upstream manual cache",
        "--slot-save-auto",
        "--slot-save-max-mb",
        "2048",
        "--slot-save-incremental",
        "--slot-save-idle-seconds",
        "15",
    ]
    if mode == "opt-out":
        args.append(settings.DISABLED_FLAG)
    if mode == "competing":
        args.extend(["--cache-disk", "other cache"])
    env = {
        "LLAMA_ARG_SLOT_SAVE_AUTO": "1",
        "LLAMA_ARG_SLOT_SAVE_IDLE_SECONDS": "15",
        "LLAMA_ARG_CACHE_RAM": "512",
    }
    child, child_env, enabled = settings.cache_launch(
        args, env, {} if mode == "stock" else _caps()
    )
    assert not enabled
    expected = ["server", "--slot-save-path", "upstream manual cache"]
    if mode == "competing":
        expected.extend(["--cache-disk", "other cache"])
    assert child == expected
    assert child_env == {"LLAMA_ARG_CACHE_RAM": "512"}
    assert env["LLAMA_ARG_SLOT_SAVE_AUTO"] == "1"


@pytest.mark.parametrize(
    "version", ["version: 1 (commit 4f9d318)", "version: 9981 (4f9d318)"]
)
def test_compares_compiled_commit_with_branch(monkeypatch, version):
    run = Mock(
        side_effect=[
            Mock(returncode=0, stdout="", stderr=version),
            Mock(
                returncode=0,
                stdout="4f9d31843e5c76396eed80d59c01b2d72da9fd70\trefs/heads/unsloth/llama-b13171\n",
            ),
        ]
    )
    monkeypatch.setattr(subprocess, "run", run)
    assert not settings.fork_status(settings.installed_fork_commit("server"))["update_available"]
    assert run.call_args.args[0][2] == settings.REPO


def test_actual_load_model_launch_uses_fork_defaults_and_preserves_overrides(
    monkeypatch, tmp_path
):
    from test_llama_cpp_placement import _backend, _launch
    from core.inference.llama_server_args import last_flag_text

    monkeypatch.setattr(settings, "cache_root", lambda: tmp_path)
    for key in (
        "LLAMA_ARG_CACHE_RAM",
        "LLAMA_ARG_CACHE_DISK",
        "LLAMA_ARG_CTX_CHECKPOINTS",
        "LLAMA_ARG_CACHE_IDLE_SLOTS",
    ):
        monkeypatch.delenv(key, raising=False)
    backend, gguf = _backend(tmp_path, vulkan=False, memory=[(0, 20_000, 24_000)])
    monkeypatch.setattr(backend, "probe_server_capabilities", lambda *a, **k: _caps())
    launch = _launch(backend, gguf, n_ctx=4096)
    cmd = launch["cmd"]
    assert cmd == backend._launched_argv
    assert last_flag_text(cmd, {"--cache-ram", "-cram"}) == "0"
    assert last_flag_text(cmd, {"--ctx-checkpoints", "-ctxcp"}) == "3"
    assert last_flag_text(cmd, {"--slot-save-path"}) == str(
        tmp_path / "llama-fork-disk-cache"
    )
    assert "--slot-save-auto" in cmd and "--no-cache-idle-slots" in cmd
    assert backend._slot_save_dir is None

    override = _launch(
        backend,
        gguf,
        model_identifier="custom",
        n_ctx=4096,
        cache_ram=512,
        extra_args=[
            "--ctx-checkpoints",
            "7",
            "--no-slot-save-auto",
            "--slot-save-max-mb",
            "2048",
        ],
    )["cmd"]
    assert last_flag_text(override, {"--cache-ram", "-cram"}) == "512"
    assert last_flag_text(override, {"--ctx-checkpoints", "-ctxcp"}) == "7"
    assert not any(
        token in override
        for token in settings.DISK_CACHE_FLAGS | {settings.DISABLED_FLAG}
    )


def test_model_disk_settings_win_over_environment_before_defaults(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(settings, "cache_root", lambda: tmp_path)
    env = {
        "LLAMA_ARG_SLOT_SAVE_MAX_MB": "128",
        "LLAMA_ARG_SLOT_SAVE_IDLE_SECONDS": "-1",
    }
    child, child_env, enabled = settings.cache_launch(["server"], env, _caps())
    assert enabled
    assert "--slot-save-max-mb" not in child and "--slot-save-idle-seconds" not in child
    assert child_env == env
    assert settings.disk_cache_catalog(env) == {
        "fork_disk_cache_competing_env": False,
        "fork_disk_cache_env_max_mib": 128,
        "fork_disk_cache_env_idle_s": -1,
    }

    explicit = ["server", "--slot-save-max-mb", "2048", "--slot-save-idle-seconds", "0"]
    child, child_env, enabled = settings.cache_launch(explicit, env, _caps())
    assert enabled and child_env == env
    assert child[child.index("--slot-save-max-mb") + 1] == "2048"
    assert child[child.index("--slot-save-idle-seconds") + 1] == "0"


def test_other_disk_cache_from_environment_is_not_overridden(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "cache_root", lambda: tmp_path)
    env = {"LLAMA_ARG_CACHE_DISK": "other cache", "LLAMA_ARG_SLOT_SAVE_AUTO": "true"}
    assert settings.cache_launch(["server", "--slot-save-auto"], env, _caps()) == (
        ["server"],
        {"LLAMA_ARG_CACHE_DISK": "other cache"},
        False,
    )
    assert settings.disk_cache_catalog(env)["fork_disk_cache_competing_env"] is True
    assert "other cache" not in repr(settings.disk_cache_catalog(env))


@pytest.mark.parametrize(
    "opt_out", ["--no-slot-save-auto", "--no_slot_save_auto", "--cache_disk"]
)
def test_accepted_underscore_flags_follow_the_same_launch_policy(
    monkeypatch, tmp_path, opt_out
):
    from core.inference.llama_server_args import validate_extra_args

    monkeypatch.setattr(settings, "cache_root", lambda: tmp_path)
    custom = [
        "--slot_save_auto",
        "--slot_save_max_mb",
        "128",
        "--slot_save_idle_seconds",
        "-1",
        "--slot_save_incremental",
    ]
    validated = validate_extra_args(custom)
    child, _, enabled = settings.cache_launch(["server", *validated], {}, _caps())
    assert enabled
    assert child == [
        "server",
        *custom,
        "--slot-save-path",
        str(tmp_path / "llama-fork-disk-cache"),
    ]
    competing = opt_out == "--cache_disk"
    addition = [opt_out, "explicit cache"] if competing else [opt_out]
    child, _, enabled = settings.cache_launch(
        ["server", *validate_extra_args([*custom, *addition])], {}, _caps()
    )
    assert not enabled
    assert child == (["server", *addition] if competing else ["server"])
    with pytest.raises(ValueError, match="managed by Unsloth Studio"):
        validate_extra_args(["--slot_save_path", "not an override"])

@pytest.mark.parametrize("busy", ["running", "lock"])
def test_fork_check_rejects_active_updater_before_executable_access(monkeypatch, busy):
    import threading
    from fastapi import HTTPException
    from routes import settings as routes
    from utils import llama_cpp_update as updater

    monkeypatch.setattr(updater, "_job", {"state": "running" if busy == "running" else "idle"})
    lock = threading.Lock()
    if busy == "lock":
        lock.acquire()
    monkeypatch.setattr(updater, "_operation_lock", lock)
    find = Mock(side_effect=AssertionError("must not discover executable"))
    monkeypatch.setattr(updater, "_find_binary", find)
    assert routes.llama_fork_check_status("owner") == {"busy": True}
    with pytest.raises(HTTPException) as exc:
        routes.check_llama_fork("owner")
    assert exc.value.status_code == 409
    find.assert_not_called()


def test_fork_check_native_probe_excludes_updater_but_remote_lookup_does_not(monkeypatch):
    import threading
    from routes import settings as routes
    from utils import llama_cpp_update as updater

    monkeypatch.setattr(updater, "_job", {"state": "idle"})
    lock = threading.Lock()
    monkeypatch.setattr(updater, "_operation_lock", lock)

    def find():
        assert lock.locked()
        return "server.exe"

    def run(argv, **kwargs):
        if argv == ["server.exe", "--version"]:
            assert lock.locked()
            assert updater._claim_operation(None) is False
            return Mock(returncode=0, stdout="", stderr="version: 9981 (4f9d318)")
        assert argv[:2] == ["git", "ls-remote"]
        assert not lock.locked()
        assert updater._claim_operation(None) is True
        lock.release()
        return Mock(
            returncode=0,
            stdout="4f9d31843e5c76396eed80d59c01b2d72da9fd70\trefs/heads/unsloth/llama-b13171\n",
        )

    monkeypatch.setattr(updater, "_find_binary", find)
    monkeypatch.setattr(subprocess, "run", run)
    assert routes.check_llama_fork("owner")["update_available"] is False
    assert not lock.locked()


def test_failed_version_probe_releases_lock(monkeypatch):
    import threading
    from fastapi import HTTPException
    from routes import settings as routes
    from utils import llama_cpp_update as updater

    monkeypatch.setattr(updater, "_job", {"state": "idle"})
    lock = threading.Lock()
    monkeypatch.setattr(updater, "_operation_lock", lock)
    monkeypatch.setattr(updater, "_find_binary", lambda: "server.exe")
    monkeypatch.setattr(settings, "installed_fork_commit", Mock(side_effect=OSError("locked")))
    with pytest.raises(HTTPException) as exc:
        routes.check_llama_fork("owner")
    assert exc.value.status_code == 503
    assert not lock.locked()

@pytest.mark.parametrize("old_state", ["idle", "success", "error"])
def test_read_only_probe_contention_is_not_a_running_update(monkeypatch, old_state):
    import asyncio
    import threading
    from routes import llama
    from utils import llama_cpp_update as updater

    previous = updater._flow.new_job()
    previous.update(state=old_state)
    monkeypatch.setattr(updater, "_job", previous)
    monkeypatch.setattr(updater, "_operation_lock", threading.Lock())
    monkeypatch.setattr(updater, "_whisper_retry_owed", lambda: False)
    monkeypatch.setattr(updater, "update_checks_disabled", lambda: False)
    with updater.llama_binary_probe():
        result = asyncio.run(llama.llama_update("owner"))
        assert not result.started and result.reason == "operation_busy"
        assert result.job.state == old_state
    previous.update(state="running")
    result = asyncio.run(llama.llama_update("owner"))
    assert not result.started and result.reason == "already_running"
    assert result.job.state == "running"
