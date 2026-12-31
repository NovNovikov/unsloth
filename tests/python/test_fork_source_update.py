import importlib.util
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("fork_updater", ROOT / "update_fork.py")
updater = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(updater)


def git(root, *args):
    return subprocess.check_output(
        ["git", "-C", str(root), *args], text=True, stderr=subprocess.PIPE
    ).strip()


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    remote = tmp_path / "remote"
    remote.mkdir()
    git(remote, "init", "-b", "main")
    git(remote, "config", "user.name", "test")
    git(remote, "config", "user.email", "test@example.invalid")
    (remote / "tracked").write_text("first")
    git(remote, "add", "tracked")
    git(remote, "commit", "-m", "first")
    work = tmp_path / "checkout with spaces"
    git(tmp_path, "clone", str(remote), str(work))
    git(work, "config", "user.name", "test")
    git(work, "config", "user.email", "test@example.invalid")
    initial = git(work, "rev-parse", "HEAD")
    (remote / "tracked").write_text("second")
    git(remote, "commit", "-am", "second")
    latest = git(remote, "rev-parse", "HEAD")
    monkeypatch.setattr(updater, "FORK_URL", str(remote))
    monkeypatch.setattr(updater, "FORK_REMOTES", {str(remote)})
    return remote, work, initial, latest


def test_fast_forward_rebuilds_pinned_commit_then_retries_same_revision(checkout, monkeypatch):
    remote, work, initial, latest = checkout
    real = subprocess.run
    builds = []

    def run(argv, **kwargs):
        if argv[0] == "git":
            return real(argv, **kwargs)
        builds.append(argv)
        assert kwargs["cwd"] == work and kwargs["check"]
        assert git(work, "rev-parse", "HEAD") == latest
        assert (work / "tracked").read_text() == "second"
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(subprocess, "run", run)
    updater.update(work, ["--no-torch"])
    updater.update(work)
    assert len(builds) == 2
    assert builds[0][-2:] == ["--local", "--no-torch"]
    assert builds[1][-1] == "--local"


@pytest.mark.parametrize("reason", ["dirty", "untracked", "wrong_origin", "branch", "ahead"])
def test_clean_check_refuses_before_mutation_or_installer(checkout, reason, monkeypatch):
    remote, work, initial, latest = checkout
    if reason == "dirty":
        (work / "tracked").write_text("mine")
    elif reason == "untracked":
        (work / "mine").write_text("mine")
    elif reason == "wrong_origin":
        git(work, "remote", "set-url", "origin", "https://example.invalid/another")
    elif reason == "branch":
        git(work, "checkout", "-b", "mine")
    else:
        (work / "tracked").write_text("mine")
        git(work, "commit", "-am", "mine")
    before = git(work, "rev-parse", "HEAD")
    real = subprocess.run

    def run(argv, **kwargs):
        if argv[0] == "git":
            return real(argv, **kwargs)
        pytest.fail("installer must not run")

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(updater.UpdateRefused):
        updater.update(work)
    assert git(work, "rev-parse", "HEAD") == before
    if reason in {"dirty", "ahead"}:
        assert (work / "tracked").read_text() == "mine"


def test_failed_build_propagates_and_can_retry_without_reset(checkout, monkeypatch):
    remote, work, initial, latest = checkout
    real = subprocess.run

    def run(argv, **kwargs):
        if argv[0] == "git":
            return real(argv, **kwargs)
        raise subprocess.CalledProcessError(17, argv)

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(subprocess.CalledProcessError) as error:
        updater.update(work)
    assert error.value.returncode == 17
    assert git(work, "rev-parse", "HEAD") == latest
    assert git(work, "status", "--porcelain") == ""


def test_user_cannot_choose_another_package(checkout):
    _, work, initial, _ = checkout
    with pytest.raises(updater.UpdateRefused):
        updater.update(work, ["--package", "other"])
    assert git(work, "rev-parse", "HEAD") == initial


def test_windows_update_uses_local_powershell_installer(checkout, monkeypatch):
    from types import SimpleNamespace

    _, work, _, latest = checkout
    monkeypatch.setattr(updater, "sys", SimpleNamespace(platform="win32"))
    real = subprocess.run
    builds = []

    def run(argv, **kwargs):
        if argv[0] == "git":
            return real(argv, **kwargs)
        builds.append(argv)
        assert kwargs["cwd"] == work and kwargs["check"]
        assert git(work, "rev-parse", "HEAD") == latest
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(subprocess, "run", run)
    updater.update(work, ["--with-llama-cpp-dir", "L:\\models\\llama.cpp"])
    assert builds[0][1:] == [
        "-NoProfile", "-File", str(work / "install.ps1"), "--local",
        "--with-llama-cpp-dir", "L:\\models\\llama.cpp",
    ]


def test_native_source_only_guards_before_update_or_repair_side_effects():
    # The native commands are Windows-specific in production. Verify source-level
    # ordering as well; frontend tests exercise the explicit manual_source mode.
    native = ROOT / "studio" / "src-tauri" / "src"
    code = (native / "commands.rs").read_text()
    for command in ("start_install", "start_managed_repair", "start_backend_update"):
        body = code.split("pub async fn " + command + "(", 1)[1]
        assert body.split(") -> Result<(), String> {", 1)[1].lstrip().startswith(
            "crate::desktop_update_policy::require_packaged_update_channel()?;"
        )
    code = (native / "desktop_updater.rs").read_text()
    assert code.split("async fn check_desktop_update(", 1)[1].index("SOURCE_ONLY") < code.split(
        "async fn check_desktop_update(", 1
    )[1].index("updater_builder()")
    for command in ("download_desktop_update", "install_desktop_update"):
        body = code.split("async fn " + command + "(", 1)[1]
        assert body.split(") -> Result<(), String> {", 1)[1].lstrip().startswith(
            "crate::desktop_update_policy::require_packaged_update_channel()?;"
        )


def test_shell_source_installer_refuses_nonlocal_before_setup():
    result = subprocess.run(
        ["bash", str(ROOT / "install.sh")], cwd=ROOT, text=True, capture_output=True
    )
    assert result.returncode == 2
    assert "source-only" in result.stdout
