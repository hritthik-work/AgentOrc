import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        startup = patch("main.report", AsyncMock(return_value={}))
        startup.start()
        self.addCleanup(startup.stop)

    def test_auth_real_model_probe_and_mock_orchestration_guard(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {
            "AGENTORC_USERNAME": "tester", "AGENTORC_PASSWORD": "password",
            "AGENTORC_MODE": "mock", "AGENTORC_DB": str(Path(temp) / "history.db"),
            "CHAINLIT_AUTH_SECRET": "test-secret-which-is-long-enough-12345",
        }):
            from main import app
            from app.runtime import runtime
            runtime.cache_clear()
            self.addCleanup(runtime.cache_clear)
            with TestClient(app) as client:
                self.assertEqual(client.get("/api/diagnostics/mcp").status_code, 401)
                client.auth = ("tester", "password")
                self.assertEqual(client.get("/api/diagnostics/auth").json()["username"], "tester")
                self.assertEqual(client.post("/api/diagnostics/orchestrator", json={}).status_code, 409)
                with patch.object(runtime().gateway, "complete", AsyncMock(return_value="Hello")) as call:
                    result = client.post("/api/diagnostics/llm", json={}).json()
                    self.assertEqual(result["status"], "ok")
                    call.assert_awaited_once()
                with patch.object(runtime().gateway, "complete", AsyncMock(side_effect=ValueError("secret"))):
                    result = client.post("/api/diagnostics/llm", json={}).json()
                    self.assertEqual(result["status"], "error")
                    self.assertNotIn("secret", str(result))
