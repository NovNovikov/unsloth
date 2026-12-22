import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from utils import llama_fork_settings as settings


class ForkSettingsTest(unittest.TestCase):
    def test_per_model_server_arguments(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.object(settings, "cache_root", return_value=root / "cache"):
                self.assertEqual(settings.cache_arguments("unused", []), [])
                server = root / "llama-server.exe"
                with patch.object(settings.subprocess, "run") as run:
                    run.return_value.returncode = 0
                    run.return_value.stdout = "--slot-save-auto"
                    args = settings.cache_arguments(server, ["--slot-save-auto"])
                    custom = settings.cache_arguments(server, ["--slot-save-auto", "--slot-save-max-mb", "2048"])
                self.assertEqual(args, ["--slot-save-path", str(root / "cache" / "llama-fork-disk-cache"), "--slot-save-max-mb", "10000", "--slot-save-incremental", "--slot-save-idle-seconds", "15"])
                self.assertEqual(custom, args[:2] + args[4:])
                self.assertTrue(Path(args[1]).is_dir())
                with patch.object(settings.subprocess, "run") as run:
                    run.return_value.returncode = 0
                    run.return_value.stdout = "ordinary server"
                    with self.assertRaises(RuntimeError):
                        settings.cache_arguments(server, ["--slot-save-auto"])

    def test_launcher_defaults_and_explicit_opt_out(self):
        args, enabled = settings.prepare_launch(["server", "--cache-ram", "8192"], True, False)
        self.assertTrue(enabled)
        self.assertEqual(args, ["server", "--cache-ram", "0", "--ctx-checkpoints", "3", "--no-cache-idle-slots", "--slot-save-auto"])
        args, enabled = settings.prepare_launch(["server", "--cache-ram", "512", "--no-slot-save-auto", "--slot-save-incremental", "--slot-save-idle-seconds", "15"], True, True)
        self.assertFalse(enabled)
        self.assertEqual(args, ["server", "--cache-ram", "512", "--ctx-checkpoints", "3", "--no-cache-idle-slots"])
        args, enabled = settings.prepare_launch(["server", "--cache-ram", "512", "--ctx-checkpoints", "7"], True, True, True)
        self.assertEqual(args, ["server", "--cache-ram", "512", "--ctx-checkpoints", "7", "--no-cache-idle-slots", "--slot-save-auto"])
        self.assertTrue(enabled)
        self.assertEqual(settings.prepare_launch(["server", "--no-slot-save-auto"], False, False), (["server"], False))

    def test_compares_compiled_commit_with_branch(self):
        with patch.object(settings.subprocess, "run") as run:
            run.side_effect = [
                unittest.mock.Mock(returncode=0, stdout="version: 1 (commit 4f9d318)", stderr=""),
                unittest.mock.Mock(returncode=0, stdout="4f9d31843e5c76396eed80d59c01b2d72da9fd70\trefs/heads/unsloth/llama-b13171\n"),
            ]
            self.assertFalse(settings.fork_status("server")["update_available"])
            self.assertEqual(run.call_args.args[0][2], settings.REPO)


if __name__ == "__main__":
    unittest.main()
