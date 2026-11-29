"""Offline helper tests: python -m unittest discover -s docs/scripts -v."""
import argparse
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

import dev_check


class HelperTests(unittest.IsolatedAsyncioTestCase):
    def test_missing_sqlite_is_not_created(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "missing.sqlite3"
            with self.assertRaises(ValueError):
                dev_check.sqlite_check({"AGENTORC_DB": str(path)})
            self.assertFalse(path.exists())

    async def test_model_check_sends_expected_authenticated_payload(self):
        def handle(request):
            self.assertEqual(request.method, "POST")
            self.assertEqual(request.url.path, "/api/diagnostics/models/local-chat")
            self.assertTrue(request.headers["authorization"].startswith("Basic "))
            self.assertEqual(json.loads(request.content), {"message": "hello"})
            return httpx.Response(200, json={"status": "ok", "data": {"reply": "hello"}})

        original = httpx.AsyncClient
        transport = httpx.MockTransport(handle)
        args = argparse.Namespace(check="model", record="local-chat", message="hello", timeout=5,
                                  app_url="http://test")
        with patch.object(dev_check.httpx, "AsyncClient", lambda **kwargs: original(transport=transport, **kwargs)):
            result = await dev_check.app_check(args, {"AGENTORC_USERNAME": "test", "AGENTORC_PASSWORD": "test"})
        self.assertEqual(result["status"], "ok")

    async def test_non_object_tool_arguments_are_rejected_before_network(self):
        args = argparse.Namespace(check="mcp-invoke", record="example", tool="search", arguments="[]")
        with self.assertRaises(ValueError):
            await dev_check.app_check(args, {})

    async def test_trace_check_uses_bounded_v2_lookup(self):
        trace_id = "a" * 32

        def handle(request):
            self.assertEqual(request.url.path, "/api/public/v2/observations")
            self.assertEqual(request.url.params["traceId"], trace_id)
            self.assertIn("fromStartTime", request.url.params)
            self.assertIn("toStartTime", request.url.params)
            return httpx.Response(200, json={"data": [], "meta": {"cursor": None}})

        original = httpx.AsyncClient
        transport = httpx.MockTransport(handle)
        args = argparse.Namespace(trace_id=trace_id, hours=1, wait_seconds=0, timeout=5)
        with patch.object(dev_check.httpx, "AsyncClient", lambda **kwargs: original(transport=transport, **kwargs)):
            result = await dev_check.trace_check(args, {"LANGFUSE_BASE_URL": "http://test",
                                                       "LANGFUSE_PUBLIC_KEY": "test", "LANGFUSE_SECRET_KEY": "test"})
        self.assertEqual(result["status"], "not_found")


if __name__ == "__main__":
    unittest.main()
