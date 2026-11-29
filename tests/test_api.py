import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


class ApiTests(unittest.TestCase):
    def setUp(self):
        from unittest.mock import AsyncMock
        self.startup = patch("main.report", AsyncMock(return_value={}))
        self.startup.start()
        self.addCleanup(self.startup.stop)

    def test_mock_chat_and_admin_auth(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {
            "CHAINLIT_AUTH_SECRET": "test-secret-for-local-test-only-32",
            "AGENTORC_PASSWORD": "test-password",
            "AGENTORC_USERNAME": "test-user",
            "AGENTORC_DB": str(Path(temp) / "history.sqlite3"),
            "AGENTORC_MODE": "mock",
        }):
            from main import app
            from app.services import auth
            from app.runtime import runtime

            runtime.cache_clear()
            self.addCleanup(runtime.cache_clear)
            with TestClient(app) as client:
                # Fixture agents are explicitly enabled in memory; deployments may disable them.
                for record_id in ("mai-hr-agent", "sinequa-enterprise-search"):
                    record = runtime().registry.snapshot["agents"][record_id]
                    runtime().registry.snapshot["agents"][record_id] = record.model_copy(update={"enabled": True})
                self.assertEqual(client.get("/health").status_code, 200)
                self.assertEqual(client.get("/admin").status_code, 401)
                self.assertEqual(client.get("/api/admin/config", auth=("test-user", "wrong")).status_code, 401)
                self.assertEqual(client.post("/api/chat", json={"message": "HR"}).status_code, 401)
                creds = ("test-user", "test-password")
                with patch.object(auth.identity_provider, "authenticate", return_value=auth.Identity(
                        "test-user", frozenset({"chat"}))):
                    self.assertEqual(client.get("/api/admin/config", auth=creds).status_code, 403)
                self.assertEqual(client.get("/admin", auth=creds).status_code, 200)
                self.assertEqual(client.get("/api/admin/config", auth=creds).status_code, 200)
                for prompt, protocol in (("HR leave", "chat_completions"), ("Search document", "mcp")):
                    response = client.post("/api/chat", auth=creds, json={"message": prompt})
                    self.assertEqual(response.status_code, 200)
                    result = response.json()
                    self.assertEqual((result["mode"], result["status"], result["protocol"]), ("mock", "ok", protocol))
                    self.assertRegex(result["trace_id"], r"^[a-f0-9]{32}$")
                self.assertEqual(client.get("/chat/").status_code, 200)
                self.assertEqual(client.post("/chat/login", data={
                    "username": creds[0], "password": creds[1],
                }).status_code, 200)

    def test_admin_edits_and_managed_registration_lifecycle(self):
        import shutil
        from unittest.mock import AsyncMock

        from app.orchestration.catalog import Registry
        from app.runtime import runtime
        from app.settings import ROOT

        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {
            "CHAINLIT_AUTH_SECRET": "test-secret-for-local-test-only-32",
            "AGENTORC_PASSWORD": "test-password",
            "AGENTORC_USERNAME": "test-user",
            "AGENTORC_DB": str(Path(temp) / "history.sqlite3"),
            "AGENTORC_MODE": "live",
        }):
            from main import app
            root = Path(temp)
            for folder in ("connectors",):
                shutil.copytree(ROOT / folder, root / folder)
            runtime.cache_clear()
            self.addCleanup(runtime.cache_clear)
            state = runtime()
            state.registry = Registry(root)
            state.gateway.register = AsyncMock(return_value="gateway-id")
            state.gateway.deregister = AsyncMock()
            with TestClient(app) as client:
                client.auth = ("test-user", "test-password")
                record = {"id": "managed-model", "name": "Managed model", "alias": "example",
                          "registration": "managed", "url": "https://example.org/v1",
                          "upstream_model": "agent_123", "enabled": True}
                path = "/api/admin/config/models/managed-model"
                self.assertEqual(client.put(path, json=record).status_code, 409)
                record["enabled"] = False
                self.assertEqual(client.put(path, json=record).status_code, 200)
                self.assertTrue((root / "connectors" / "models" / "managed-model.json").is_file())
                self.assertEqual(client.post(path + "/sync", json={}).json()["resource_id"], "gateway-id")
                record["enabled"] = True
                self.assertEqual(client.put(path, json=record).status_code, 200)
                self.assertEqual(client.delete(path).status_code, 409)
                record["enabled"] = False
                self.assertEqual(client.put(path, json=record).status_code, 200)
                self.assertEqual(client.post(path + "/deregister", json={}).status_code, 200)
                self.assertEqual(client.delete(path).status_code, 204)
                self.assertFalse((root / "connectors" / "models" / "managed-model.json").exists())
