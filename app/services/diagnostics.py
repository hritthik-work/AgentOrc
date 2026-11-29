"""Real dependency probes: never substitute mock responses."""
import asyncio
import os
from time import perf_counter

import httpx
from jsonschema import validate


async def probe(operation):
    start = perf_counter()
    try:
        async with asyncio.timeout(90):
            data = await operation()
        return {"status": "ok", "duration_ms": int((perf_counter() - start) * 1000), "data": data}
    except Exception as error:
        # Provider errors can contain credentials and request payloads.
        return {"status": "error", "error_type": type(error).__name__,
                "duration_ms": int((perf_counter() - start) * 1000)}


async def http_check(url, *, headers=None, auth=None):
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.get(url, headers=headers, auth=auth)
        response.raise_for_status()
        return {"http_status": response.status_code}


async def dependencies(state):
    gateway = state.gateway
    host = os.getenv("LANGFUSE_BASE_URL", "").rstrip("/")
    checks = {
        "litellm": lambda: http_check(f"{gateway.root}/health/liveliness"),
        "ollama": lambda: http_check(os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434") + "/api/tags"),
        "librechat": lambda: http_check(os.getenv("LIBRECHAT_BASE_URL", "http://127.0.0.1:3080") + "/"),
    }
    if host:
        checks["langfuse"] = lambda: http_check(host + "/api/public/health")
    results = dict(zip(checks, await asyncio.gather(*(probe(op) for op in checks.values()))))
    results.setdefault("langfuse", {"status": "unconfigured"})
    results["telemetry"] = {"status": "configured" if state.orchestrator.export_configured else "unconfigured"}
    return results


async def list_tools(state, connection):
    tools = []
    async with state.gateway.mcp(connection) as session:
        cursor = None
        for _ in range(20):
            page = await session.list_tools(cursor=cursor)
            tools.extend(tool.model_dump(mode="json") for tool in page.tools)
            if not page.nextCursor:
                return {"tools": tools, "complete": True}
            cursor = page.nextCursor
    return {"tools": tools, "complete": False}


async def invoke_tool(state, connection, name, arguments):
    async with state.gateway.mcp(connection) as session:
        cursor = None
        for _ in range(20):
            page = await session.list_tools(cursor=cursor)
            tool = next((tool for tool in page.tools if tool.name == name), None)
            if tool:
                validate(arguments, tool.inputSchema)
                result = await session.call_tool(name, arguments)
                if result.isError:
                    raise ValueError("MCP tool reported failure")
                return result.model_dump(mode="json")
            if not page.nextCursor:
                break
            cursor = page.nextCursor
        raise ValueError("Tool not advertised by the selected server")
