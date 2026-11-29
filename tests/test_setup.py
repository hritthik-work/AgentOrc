import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from dotenv import dotenv_values

from app.services.setup import initialize
from app.persistence.history import History, prepare_database


class SetupTests(unittest.TestCase):
    def test_new_install_setup_is_idempotent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            initialize(root)
            first = dotenv_values(root / ".env")
            self.assertEqual(first["AGENTORC_DB"], "db/history.sqlite3")
            self.assertTrue(first["AGENTORC_PASSWORD"])
            self.assertEqual(len(first["LANGFUSE_ENCRYPTION_KEY"]), 64)
            self.assertEqual(initialize(root), [])
            self.assertEqual(dotenv_values(root / ".env"), first)
            History(root / first["AGENTORC_DB"])
            self.assertTrue((root / "db/history.sqlite3").is_file())

    def test_migration_preserves_history_and_never_overwrites_target(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            legacy = root / ".agentorc/history.sqlite3"
            source = History(legacy)
            with source.connect() as db:
                db.execute("INSERT INTO users VALUES ('one', 'alice', 'today')")
            target = root / "db/history.sqlite3"
            prepare_database(target, legacy)
            history = History(target)
            with history.connect() as db:
                self.assertEqual(db.execute("SELECT identifier FROM users").fetchone()[0], "alice")
            self.assertTrue(legacy.is_file())
            with source.connect() as db:
                db.execute("INSERT INTO users VALUES ('two', 'bob', 'today')")
            prepare_database(target, legacy)
            with history.connect() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM users").fetchone()[0], 1)


class StartupTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_docker_does_not_stop_report(self):
        from types import SimpleNamespace
        from app.services.startup import report
        with tempfile.TemporaryDirectory() as temp:
            state = SimpleNamespace(
                history=History(Path(temp) / "db/history.sqlite3"),
                registry=SimpleNamespace(snapshot={"agents": {}}),
                gateway=SimpleNamespace(root="http://unused", settings=SimpleNamespace(mode="mock"), headers=lambda: {}),
                orchestrator=SimpleNamespace(eligible=lambda snapshot: {}),
            )
            with patch("app.services.startup.dependencies", AsyncMock(return_value={"ollama": {"status": "error"}})), \
                 patch("app.services.startup.docker_inventory", AsyncMock(side_effect=FileNotFoundError())), \
                 patch("app.services.startup.http_check", AsyncMock(side_effect=ConnectionError())):
                result = await report(state)
            self.assertEqual(result["docker"]["status"], "error")
            self.assertEqual(result["litellm_readiness"]["status"], "error")
