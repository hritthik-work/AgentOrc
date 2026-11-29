import os
import asyncio
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from opentelemetry import trace

from app.services.auth import Identity, admin_identity
from app.services.diagnostics import dependencies, http_check, invoke_tool, list_tools, probe
from app.orchestration.service import Context
from app.runtime import runtime

router = APIRouter(prefix="/api/diagnostics", tags=["diagnostics"], dependencies=[Depends(admin_identity)])


@router.get("/docker")
async def docker():
    from app.services.startup import docker_inventory
    return await probe(docker_inventory)


class Prompt(BaseModel):
    message: str = Field(default="Say hello in one sentence.", min_length=1, max_length=16000)


class ToolCall(BaseModel):
    tool: str = Field(min_length=1)
    arguments: dict = Field(default_factory=dict)


def connection(collection, record_id):
    record = runtime().registry.snapshot[collection].get(record_id)
    if record is None:
        raise HTTPException(404, "Connector not found")
    if not record.enabled:
        raise HTTPException(409, "Enable the connector before testing it")
    return record


@router.get("/auth")
async def auth(identity: Annotated[Identity, Depends(admin_identity)]):
    return {"username": identity.username, "roles": sorted(identity.roles)}


@router.get("/services")
async def services():
    state = runtime()
    return {"mode": state.gateway.settings.mode, "services": await dependencies(state),
            "eligible_agents": list(state.orchestrator.eligible(state.registry.snapshot))}


@router.get("/models")
async def models():
    async def operation():
        gateway = runtime().gateway
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(gateway.settings.gateway + "/models", headers=gateway.headers())
            response.raise_for_status()
            return response.json()
    return await probe(operation)


@router.post("/llm")
async def llm(payload: Prompt):
    async def operation():
        state = runtime()
        with trace.get_tracer("agentorc.diagnostics").start_as_current_span("diagnostics.maf.model") as span:
            trace_id = f"{span.get_span_context().trace_id:032x}"
            reply = await state.gateway.complete("routing", "Answer the user briefly.", payload.message)
        from app.services.telemetry import flush
        await asyncio.to_thread(flush)
        return {"reply": reply, "framework": "Microsoft Agent Framework", "trace_id": trace_id,
                "trace_export": "configured" if state.orchestrator.export_configured else "unconfigured"}
    return await probe(operation)


@router.post("/models/{record_id}")
async def model(record_id: str, payload: Prompt):
    record = connection("models", record_id)
    return await probe(lambda: runtime().gateway.chat(record, [{"role": "user", "content": payload.message}]))


@router.post("/orchestrator")
async def orchestrator(payload: Prompt, identity: Annotated[Identity, Depends(admin_identity)]):
    if runtime().gateway.settings.mode != "live":
        raise HTTPException(409, "Set AGENTORC_MODE=live and restart to test real orchestration")
    return await runtime().orchestrator.execute(Context(identity, payload.message))


@router.get("/mcp")
async def mcp():
    return {"servers": [record.model_dump(mode="json", exclude_none=True)
                        for record in runtime().registry.snapshot["mcp_servers"].values()]}


@router.get("/mcp/{record_id}/tools")
async def tools(record_id: str):
    record = connection("mcp_servers", record_id)
    return await probe(lambda: list_tools(runtime(), record))


@router.post("/mcp/{record_id}/invoke")
async def invoke(record_id: str, payload: ToolCall):
    record = connection("mcp_servers", record_id)
    return await probe(lambda: invoke_tool(runtime(), record, payload.tool, payload.arguments))


@router.post("/mcp/{record_id}/agent")
async def mcp_agent(record_id: str, payload: Prompt):
    record = connection("mcp_servers", record_id)
    return await probe(lambda: runtime().gateway.agent_with_mcp(record, payload.message))


@router.get("/langfuse")
async def langfuse():
    host = os.getenv("LANGFUSE_BASE_URL", "").rstrip("/")
    public, secret = os.getenv("LANGFUSE_PUBLIC_KEY"), os.getenv("LANGFUSE_SECRET_KEY")
    if not (host and public and secret):
        return {"status": "unconfigured"}
    return await probe(lambda: http_check(host + "/api/public/projects", auth=(public, secret)))
