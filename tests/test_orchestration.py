import asyncio
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from app.services.auth import Identity
from app.orchestration.gateway import Gateway, GatewayError
from app.orchestration.catalog import Registry
from app.orchestration.service import Context, Decision, Orchestrator, references
from app.settings import ROOT, Settings


class OrchestrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        for name in ("connectors",):
            shutil.copytree(ROOT / name, root / name)
        self.registry = Registry(root)
        for record_id in ("mai-hr-agent", "sinequa-enterprise-search"):
            record = self.registry.snapshot["agents"][record_id]
            self.registry.save("agents", record_id, record.model_copy(update={"enabled": True}))
        self.identity = Identity("demo", frozenset({"chat"}))
        self.settings = Settings(root, root / "history.sqlite3", "mock", "http://127.0.0.1:4000/v1",
                                 "router", "synthesis", "test-inference", "test-management")
        self.app = Orchestrator(self.registry, Gateway(self.settings), False, dict)

    async def test_mock_paths_and_unknown_intent(self):
        for prompt, protocol in (("HR leave policy", "chat_completions"), ("Search for a document", "mcp")):
            result = await self.app.execute(Context(self.identity, prompt))
            self.assertEqual((result.mode, result.status, result.protocol), ("mock", "ok", protocol))
            self.assertIn("Simulated", result.reply)
        self.assertEqual((await self.app.execute(Context(self.identity, "hello"))).status, "clarify")

    def test_registry_validation_preserves_snapshot(self):
        snapshot = self.registry.snapshot
        with self.assertRaisesRegex(ValueError, "missing connection"):
            self.registry.save("models", "mai-hr-model", None)
        self.assertIs(self.registry.snapshot, snapshot)
        self.assertEqual(self.registry.load(), snapshot)

    async def test_disabled_and_unknown_agent_cannot_be_dispatched(self):
        entry = self.registry.snapshot["agents"]["mai-hr-agent"]
        self.registry.save("agents", entry.id, entry.model_copy(update={"enabled": False}))
        self.app.route = AsyncMock(return_value=Decision(
            intent="hr", action="invoke_agent", agent_id=entry.id, reason="test",
        ))
        handler = AsyncMock()
        self.app.handlers["chat_completions"] = handler
        result = await self.app.execute(Context(self.identity, "leave policy"))
        self.assertEqual(result.status, "unavailable")
        handler.assert_not_awaited()

    async def test_live_synthesis_preserves_citations_and_provider_failure(self):
        from dataclasses import replace
        gateway = Gateway(replace(self.settings, mode="live"))
        gateway.complete = AsyncMock(side_effect=[
            Decision(intent="hr", action="invoke_agent", agent_id="mai-hr-agent", reason="test"),
            "A synthesized answer",
        ])
        gateway.chat = AsyncMock(return_value={"choices": [{"message": {
            "content": "Evidence", "annotations": [{"url_citation": {"url": "https://example.org/ref"}}],
        }}]})
        app = Orchestrator(self.registry, gateway, False, dict)
        result = await app.execute(Context(self.identity, "HR"))
        self.assertEqual((result.mode, result.reply, result.sources),
                         ("live", "A synthesized answer", ["https://example.org/ref"]))
        gateway.complete.reset_mock(side_effect=True)
        gateway.complete.return_value = Decision(intent="hr", action="invoke_agent", agent_id="mai-hr-agent", reason="test")
        gateway.chat.side_effect = GatewayError("private gateway failure")
        result = await app.execute(Context(self.identity, "HR"))
        self.assertEqual((result.mode, result.status), ("live", "error"))
        self.assertNotIn("private", result.reply)

    def test_reference_validation(self):
        self.assertEqual(references(["javascript:alert(1)", "https://example.org", "https://example.org"]),
                         ["https://example.org"])

    async def test_mcp_calls_only_configured_tool_with_valid_arguments(self):
        from contextlib import asynccontextmanager
        from types import SimpleNamespace

        tool = SimpleNamespace(name="search", inputSchema={
            "type": "object", "properties": {"query": {"type": "string"}},
            "required": ["query"], "additionalProperties": False,
        })
        session = SimpleNamespace(
            list_tools=AsyncMock(return_value=SimpleNamespace(tools=[tool], nextCursor=None)),
            call_tool=AsyncMock(return_value=SimpleNamespace(
                isError=False, content=[SimpleNamespace(type="text", text="Evidence")],
                structuredContent={"sources": ["https://example.org/tool-ref"]},
            )),
        )

        @asynccontextmanager
        async def connect(connection):
            self.assertEqual(connection.alias, "sinequa")
            yield session

        from jsonschema import ValidationError
        from app.orchestration.service import ToolArguments
        self.app.gateway.mcp = connect
        agent = self.registry.snapshot["agents"]["sinequa-enterprise-search"]
        context = Context(self.identity, "Search for a document")

        self.app.gateway.complete = AsyncMock(return_value=ToolArguments(arguments_json='{"query": 42}'))
        with self.assertRaises(ValidationError):
            await self.app.invoke_mcp(agent, context, self.registry.snapshot)
        session.call_tool.assert_not_awaited()
        self.app.gateway.complete.return_value = ToolArguments(arguments_json='{"query": "onboarding"}')
        answer, citations = await self.app.invoke_mcp(agent, context, self.registry.snapshot)
        self.assertIn("Evidence", answer)
        self.assertEqual(citations, ["https://example.org/tool-ref"])
        session.call_tool.assert_awaited_once_with("search", {"query": "onboarding"})
