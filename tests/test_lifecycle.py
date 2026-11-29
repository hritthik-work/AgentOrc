import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.services.lifecycle import main


class LifecycleTests(unittest.TestCase):
    def command(self, *arguments):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / ".env").touch()
            with patch("app.services.lifecycle.ROOT", root), \
                 patch("sys.argv", ["lifecycle", *arguments]), \
                 patch("app.services.lifecycle.subprocess.call", return_value=0) as call:
                self.assertEqual(main(), 0)
                return call.call_args.args[0]

    def test_langfuse_start_does_not_select_gateway_or_librechat(self):
        command = self.command("up", "langfuse")
        self.assertEqual(command[-2:], ["langfuse", "langfuse-worker"])
        self.assertNotIn("litellm", command)
        self.assertNotIn("librechat", command)

    def test_stop_releases_langfuse_dependencies(self):
        command = self.command("stop", "langfuse")
        self.assertIn("langfuse-worker", command)
        self.assertIn("clickhouse", command)
        self.assertIn("redis", command)
        self.assertNotIn("litellm-postgres", command)

    def test_legacy_gateway_uses_original_compose(self):
        command = self.command("restart", "legacy-litellm")
        self.assertTrue(command[command.index("-f") + 1].endswith("infra/litellm/compose.yaml"))
        self.assertEqual(command[-1], "restart")
