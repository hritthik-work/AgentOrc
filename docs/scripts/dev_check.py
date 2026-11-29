"""Developer checks. Run with the project's Python 3.13 environment."""
import argparse
import asyncio
import json
import os
import sqlite3
import sys
import time
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]


def settings():
    values = dict(dotenv_values(ROOT / ".env"))
    values.update(os.environ)
    return values


def required(values, name):
    value = values.get(name)
    if not value:
        raise ValueError(f"Missing {name}; run setup or configure .env")
    return value


def sqlite_check(values):
    path = ROOT / values.get("AGENTORC_DB", "db/history.sqlite3")
    if not path.is_file():
        raise ValueError("Database not found; start the application first")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
        counts = {table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                  for table in ("users", "threads", "steps", "feedback", "registrations")}
    return {"status": "ok" if integrity == "ok" else "error", "path": str(path), "integrity": integrity, "counts": counts}


async def direct_maf(args):
    # Deliberately bypasses LiteLLM to isolate framework/telemetry from gateway faults.
    sys.path.insert(0, str(ROOT))
    from dataclasses import replace
    from opentelemetry import trace
    from app.settings import Settings
    from app.orchestration.gateway import Gateway
    from app.services.telemetry import configure, flush

    original = Settings.load()
    configured = configure()
    base = settings().get("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    gateway = Gateway(replace(original, gateway=base + "/v1", routing_model=args.model, api_key="ollama"))
    with trace.get_tracer("agentorc.diagnostics").start_as_current_span("maf.ollama.telemetry.verification") as span:
        trace_id = f"{span.get_span_context().trace_id:032x}"
        async with asyncio.timeout(args.timeout):
            reply = await gateway.complete("routing", "Answer in one short sentence.", args.message)
    await asyncio.to_thread(flush)
    return {"reply": reply, "trace_id": trace_id, "route": "MAF -> Ollama (LiteLLM bypassed)",
            "trace_export": "configured" if configured else "unconfigured"}


async def trace_check(args, values):
    if not args.trace_id or len(args.trace_id) != 32 or any(c not in "0123456789abcdef" for c in args.trace_id.lower()):
        raise ValueError("Supply --trace-id with 32 hexadecimal characters")
    auth = (required(values, "LANGFUSE_PUBLIC_KEY"), required(values, "LANGFUSE_SECRET_KEY"))
    host = required(values, "LANGFUSE_BASE_URL").rstrip("/")
    now = datetime.now(UTC)
    params = {"traceId": args.trace_id, "fields": "core,basic", "limit": 100,
              "fromStartTime": (now - timedelta(hours=args.hours)).isoformat(),
              "toStartTime": (now + timedelta(minutes=5)).isoformat()}
    deadline = time.monotonic() + args.wait_seconds
    async with httpx.AsyncClient(timeout=min(args.timeout, 20), auth=auth) as client:
        while True:
            response = await client.get(host + "/api/public/v2/observations", params=params)
            response.raise_for_status()
            payload = response.json()
            rows = payload.get("data", [])
            if rows or time.monotonic() >= deadline:
                return {"status": "ok" if rows else "not_found", "trace_id": args.trace_id,
                        "observations": [{k: row.get(k) for k in ("id", "name", "type", "traceId", "projectId")}
                                         for row in rows],
                        "has_more": bool(payload.get("meta", {}).get("cursor"))}
            await asyncio.sleep(min(3, max(0, deadline - time.monotonic())))


async def app_check(args, values):
    prefix = "/api/diagnostics"
    paths = {"auth": "/auth", "services": "/services", "docker": "/docker", "models": "/models",
             "llm": "/llm", "orchestrator": "/orchestrator", "mcp": "/mcp", "langfuse": "/langfuse"}
    body = None
    if args.check in ("model", "mcp-tools", "mcp-invoke", "mcp-agent"):
        if not args.record:
            raise ValueError("This check needs --record with a connector ID")
        from urllib.parse import quote
        record = quote(args.record, safe="")
        path = {"model": f"/models/{record}", "mcp-tools": f"/mcp/{record}/tools",
                "mcp-invoke": f"/mcp/{record}/invoke", "mcp-agent": f"/mcp/{record}/agent"}[args.check]
    else:
        path = paths[args.check]
    if args.check in ("llm", "model", "orchestrator", "mcp-agent"):
        body = {"message": args.message}
    if args.check == "mcp-invoke":
        if not args.tool:
            raise ValueError("Explicit tool execution requires --tool")
        arguments = json.loads(args.arguments)
        if not isinstance(arguments, dict):
            raise ValueError("--arguments must be a JSON object")
        body = {"tool": args.tool, "arguments": arguments}
    auth = (required(values, "AGENTORC_USERNAME"), required(values, "AGENTORC_PASSWORD"))
    async with httpx.AsyncClient(timeout=args.timeout, auth=auth) as client:
        response = await client.request("POST" if body is not None else "GET",
                                        args.app_url.rstrip("/") + prefix + path, json=body)
        response.raise_for_status()
        return response.json()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("check", choices=["env", "sqlite", "auth", "services", "docker", "models", "llm",
                        "model", "orchestrator", "mcp", "mcp-tools", "mcp-invoke", "mcp-agent",
                        "langfuse", "langfuse-trace", "maf-direct"])
    parser.add_argument("--app-url", default="http://127.0.0.1:8000")
    parser.add_argument("--record")
    parser.add_argument("--tool")
    parser.add_argument("--arguments", default="{}")
    parser.add_argument("--message", default="Confirm this MAF telemetry test in one short sentence.")
    parser.add_argument("--model", default="qwen2.5:0.5b")
    parser.add_argument("--trace-id")
    parser.add_argument("--timeout", type=float, default=100)
    parser.add_argument("--wait-seconds", type=float, default=30)
    parser.add_argument("--hours", type=float, default=24)
    args = parser.parse_args()
    if args.timeout <= 0 or args.wait_seconds < 0 or args.hours <= 0:
        parser.error("Timeout/hours must be positive; wait-seconds cannot be negative")
    values = settings()
    try:
        if args.check == "env":
            names = ("AGENTORC_MODE", "AGENTORC_DB", "AGENTORC_USERNAME", "LITELLM_ROUTING_MODEL", "LITELLM_SYNTHESIS_MODEL")
            result = {name: values.get(name, "<unset>") for name in names}
            for name in ("AGENTORC_PASSWORD", "CHAINLIT_AUTH_SECRET", "LITELLM_API_KEY", "LITELLM_VIRTUAL_KEY",
                         "LITELLM_MANAGEMENT_KEY", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
                result[name] = "set" if values.get(name) else "unset"
        elif args.check == "sqlite":
            result = sqlite_check(values)
        elif args.check == "maf-direct":
            result = asyncio.run(direct_maf(args))
        elif args.check == "langfuse-trace":
            result = asyncio.run(trace_check(args, values))
        else:
            result = asyncio.run(app_check(args, values))
        print(json.dumps(result, indent=2))
        return 1 if isinstance(result, dict) and result.get("status") in ("error", "misconfigured", "not_found") else 0
    except httpx.HTTPStatusError as error:
        print(json.dumps({"error_type": type(error).__name__, "http_status": error.response.status_code}))
        return 1
    except Exception as error:
        # Do not print upstream exception messages: these can contain credentials.
        print(json.dumps({"error_type": type(error).__name__, "hint": "Check flags, service health and the matching developer guide"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
