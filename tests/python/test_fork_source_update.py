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
    monkeypatch.setenv("UNSLOTH_STUDIO_HOME", str(tmp_path / "studio"))
    monkeypatch.delenv("UNSLOTH_NO_TORCH", raising=False)
    monkeypatch.delenv("UNSLOTH_TORCH_UPGRADE", raising=False)
    monkeypatch.delenv("UNSLOTH_LOCAL_LLAMA_CPP_DIR", raising=False)
    monkeypatch.delenv("UNSLOTH_STUDIO_STAGE_ROOT", raising=False)
    monkeypatch.delenv("UNSLOTH_HOME", raising=False)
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
    assert builds[0][-3:] == ["--local", "--no-torch", "--skip-autostart"]
    assert builds[1][-2:] == ["--local", "--skip-autostart"]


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
        "-NoProfile", "-ExecutionPolicy", "RemoteSigned",
        "-File", str(work / "install.ps1"), "--local",
        "--with-llama-cpp-dir", "L:\\models\\llama.cpp", "--skip-autostart",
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

@pytest.mark.parametrize("manifest,marker,explicit,expected", [
    ('{"no_torch":true}', False, {}, True),
    ('{"no_torch":false}', True, {}, False),
    ('{}', True, {}, True),
    ('broken', True, {}, True),
    ('{"no_torch":true}', False, {"UNSLOTH_NO_TORCH":"0"}, False),
    ('{"no_torch":true}', False, {"UNSLOTH_TORCH_UPGRADE":"1"}, False),
    ('{"no_torch":false}', False, {"UNSLOTH_NO_TORCH":"1"}, False), # installer reads env
])
def test_existing_install_mode_is_preserved_in_actual_invocation(
    checkout, monkeypatch, manifest, marker, explicit, expected
):
    import os

    _, work, _, latest = checkout
    home = Path(os.environ["UNSLOTH_STUDIO_HOME"])
    venv = home / "unsloth_studio"
    venv.mkdir(parents=True)
    (venv / "unsloth_install_manifest.json").write_text(manifest)
    if marker:
        (venv / ".unsloth-no-torch").touch()
    for key, value in explicit.items():
        monkeypatch.setenv(key, value)
    real = subprocess.run
    builds = []

    def run(argv, **kwargs):
        if argv[0] == "git":
            return real(argv, **kwargs)
        builds.append(argv)
        assert all(os.environ[k] == v for k, v in explicit.items())
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(subprocess, "run", run)
    updater.update(work)
    assert ("--no-torch" in builds[0]) is expected
    assert "--skip-autostart" in builds[0]


def test_install_home_priorities_resolve_against_installer_checkout(tmp_path):
    root = tmp_path / "checkout"
    root.mkdir()
    assert updater._install_home(root, {
        "UNSLOTH_STUDIO_HOME": "isolated",
        "STUDIO_HOME": "other", "UNSLOTH_HOME": "third",
    }) == root / "isolated"
    assert updater._install_home(root, {"STUDIO_HOME": "custom"}) == root / "custom"
    assert updater._install_home(root, {"UNSLOTH_HOME": "custom"}) == root / "custom" / "studio"
    assert updater._install_home(root, {"HOME": str(tmp_path)}) == tmp_path / ".unsloth" / "studio"

def test_readme_primary_install_and_examples_never_select_official_studio():
    readme = (ROOT / "README.md").read_text()
    primary = readme.split("## ⚡ Get started", 1)[1].split("#### Community:", 1)[0]
    assert "git clone --branch main https://github.com/NovNovikov/unsloth.git" in primary
    assert "py -3 .\\update_fork.py" in primary
    assert "python3 ./update_fork.py" in primary
    assert "install.ps1 --local" in primary
    assert "install.sh --local" in primary
    assert "https://unsloth.ai/install.ps1" not in readme
    assert "https://unsloth.ai/install.sh" not in readme
    assert "unslothai/unsloth/releases/latest/download/" not in readme
    assert "install.ps1 --local --no-torch" in readme
    assert "install.sh --local --no-torch" in readme


def test_native_updater_plugin_is_not_exposed_in_the_source_variant():
    import json

    native = ROOT / "studio" / "src-tauri"
    capability = json.loads((native / "capabilities" / "default.json").read_text())
    assert not any(isinstance(p, str) and p.startswith("updater:") for p in capability["permissions"])
    assert "tauri_plugin_updater::Builder" not in (native / "src" / "main.rs").read_text()
    helper = (native / "src" / "debian_update.rs").read_text().split("pub(crate) fn run_installer()", 1)[1]
    assert helper.index("require_packaged_update_channel()?") < helper.index("read_package(")

@pytest.mark.parametrize("linked", [False, True])
def test_existing_engine_is_kept_in_the_real_installer_recipe(checkout, monkeypatch, linked):
    import os

    _, work, _, latest = checkout
    managed = Path(os.environ["UNSLOTH_STUDIO_HOME"]) / "llama.cpp"
    if linked:
        target = work.parent / "custom engine"
        managed.parent.mkdir(parents=True)
        managed.symlink_to(target, target_is_directory=True)
    else:
        target = managed
    target.mkdir(parents=True)
    exe = target / "llama-server"
    exe.write_text("test")
    exe.chmod(0o755)
    real = subprocess.run
    builds = []

    def run(argv, **kwargs):
        if argv[0] == "git":
            return real(argv, **kwargs)
        builds.append(argv)
        assert kwargs["cwd"] == work
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(subprocess, "run", run)
    updater.update(work)
    i = builds[0].index("--with-llama-cpp-dir")
    assert builds[0][i + 1] == str(managed)
    assert Path(builds[0][i + 1]).samefile(target)
    assert exe.read_text() == "test"
    if linked:
        assert managed.is_symlink()


def test_broken_engine_link_does_not_update_or_install(checkout):
    import os

    _, work, initial, _ = checkout
    managed = Path(os.environ["UNSLOTH_STUDIO_HOME"]) / "llama.cpp"
    managed.parent.mkdir(parents=True)
    managed.symlink_to(work.parent / "missing", target_is_directory=True)
    with pytest.raises(updater.UpdateRefused, match="link"):
        updater.update(work)
    assert managed.is_symlink()
    assert git(work, "rev-parse", "HEAD") == initial

@pytest.mark.parametrize("arg", ["--tauri", "--shortcuts-only", "--TAURI", "--SHORTCUTS-ONLY"])
def test_source_update_cannot_skip_rebuild(checkout, arg):
    _, work, initial, _ = checkout
    with pytest.raises(updater.UpdateRefused, match="rebuild"):
        updater.update(work, [arg])
    assert git(work, "rev-parse", "HEAD") == initial

@pytest.mark.parametrize("linked_leaf", [False, True])
def test_parent_junction_and_leaf_alias_keep_managed_lexical_path(checkout, monkeypatch, linked_leaf):
    import os
    from types import SimpleNamespace

    _, work, _, _ = checkout
    monkeypatch.setattr(updater, "sys", SimpleNamespace(platform="win32"))
    real_home = work.parent / "physical studio"
    real_home.mkdir()
    alias_home = work.parent / "studio junction"
    alias_home.symlink_to(real_home, target_is_directory=True)
    monkeypatch.setenv("UNSLOTH_STUDIO_HOME", str(alias_home))
    if linked_leaf:
        target = work.parent / "engine"
        target.mkdir()
        (real_home / "llama.cpp").symlink_to(target, target_is_directory=True)
    else:
        target = real_home / "llama.cpp"
        target.mkdir()
    (target / "llama-server.exe").write_text("engine")
    managed = updater._existing_llama_build(work, os.environ)
    assert managed == alias_home / "llama.cpp"
    assert managed.samefile(target)


def test_setup_uses_real_identity_before_any_remove_and_fails_closed():
    code = (ROOT / "studio" / "setup.ps1").read_text()
    local_engine = code.split("$LocalLlamaCppSrc = $env:UNSLOTH_LOCAL_LLAMA_CPP_DIR", 1)[1]
    guard = local_engine.index("os.path.samefile(sys.argv[1], sys.argv[2])")
    failure = local_engine.index("Cannot distinguish the selected llama.cpp directory")
    replacement = local_engine.index("Remove-Item -Recurse -Force -LiteralPath $LlamaCppDir")
    assert guard < failure < replacement
    shell = (ROOT / "studio" / "setup.sh").read_text()
    assert '[ "$_RESOLVED_LOCAL" -ef "$LLAMA_CPP_DIR" ]' in shell

@pytest.mark.parametrize("arg", ["--PACKAGE", "--Package=other"])
def test_case_insensitive_package_override_refused(checkout, arg):
    _, work, initial, _ = checkout
    with pytest.raises(updater.UpdateRefused, match="another package"):
        updater.update(work, [arg])
    assert git(work, "rev-parse", "HEAD") == initial


def test_identity_probe_used_by_windows_setup_distinguishes_alias_from_other(tmp_path):
    import re
    import sys

    code = (ROOT / "studio" / "setup.ps1").read_text()
    probe = re.search(r"-I -c '(import os, sys; print\(int\(os\.path\.samefile[^']+)' \$ResolvedLocal \$LlamaCppDir", code)
    assert probe is not None
    assert '"' not in probe.group(1)  # PS 5.1 native-command quote handling
    assert '$_identityResult -notin @("0", "1")' in code
    assert '$LocalIsCanonical = ($_identityResult -eq "1")' in code
    physical = tmp_path / "physical"
    physical.mkdir()
    engine = physical / "llama.cpp"
    engine.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(physical, target_is_directory=True)
    for left, right, expected in (
        (engine, alias / "llama.cpp", "1"),
        (engine, engine, "1"),
        (engine, other, "0"),
    ):
        result = subprocess.run(
            [sys.executable, "-I", "-c", probe.group(1), str(left), str(right)],
            check=True, text=True, capture_output=True,
        )
        assert result.stdout.strip() == expected
    result = subprocess.run(
        [sys.executable, "-I", "-c", probe.group(1), str(engine), str(tmp_path / "missing")],
        check=False, text=True, capture_output=True,
    )
    assert result.returncode != 0
