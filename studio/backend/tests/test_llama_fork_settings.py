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
    assert not settings.fork_status("server")["update_available"]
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
