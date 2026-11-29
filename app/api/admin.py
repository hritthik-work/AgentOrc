import asyncio
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import ValidationError

from app.services.auth import admin_identity
from app.orchestration.gateway import GatewayError
from app.orchestration.catalog import SCHEMAS, Collection, Connection, RecordID
from app.runtime import runtime

router = APIRouter(dependencies=[Depends(admin_identity)])
config_lock = asyncio.Lock()


@router.get("/admin", include_in_schema=False)
async def admin_page():
    return FileResponse(Path(__file__).with_name("admin.html"))


@router.get("/api/admin/config")
async def config():
    app = runtime()
    registrations = app.history.registrations()
    return {
        "mode": app.gateway.settings.mode,
        "collections": {
            key: [{"record": item.model_dump(mode="json", exclude_none=True),
                   "sync": registrations.get((key, item.id))}
                  for item in records.values()]
            for key, records in app.registry.snapshot.items()
        },
        "schemas": {key: schema.model_json_schema() for key, schema in SCHEMAS.items()},
    }


@router.put("/api/admin/config/{collection}/{record_id}")
async def save(collection: Collection, record_id: RecordID, payload: dict):
    try:
        item = SCHEMAS[collection].model_validate(payload)
    except ValidationError as error:
        raise HTTPException(422, error.errors(include_input=False, include_context=False)) from None
    if item.id != record_id:
        raise HTTPException(422, "Record ID must match the URL")
    async with config_lock:
        app = runtime()
        existing = app.registry.snapshot[collection].get(record_id)
        registered = app.history.registrations().get((collection, record_id), {})
        if isinstance(item, Connection):
            if registered.get("resource_id") and item.registration != "managed":
                raise HTTPException(409, "Deregister the managed resource first")
            changed = existing is None or existing.model_dump(exclude={"enabled", "name"}) != item.model_dump(
                exclude={"enabled", "name"},
            )
            if item.registration == "managed" and item.enabled and (
                changed or registered.get("state") != "registered"
            ):
                raise HTTPException(409, "Save this connection disabled and sync it before enabling")
            if isinstance(existing, Connection) and existing.enabled and changed and existing.registration == "managed":
                raise HTTPException(409, "Disable this managed connection before changing it")
        try:
            app.registry.save(collection, record_id, item)
            if isinstance(item, Connection) and item.registration == "managed" and changed:
                app.history.set_registration(collection, record_id, registered.get("resource_id"), "pending")
        except ValueError as error:
            raise HTTPException(409, str(error)) from None
    return item


@router.delete("/api/admin/config/{collection}/{record_id}", status_code=204)
async def remove(collection: Collection, record_id: RecordID):
    async with config_lock:
        app = runtime()
        if record_id not in app.registry.snapshot[collection]:
            raise HTTPException(404, "Record not found")
        if app.history.registrations().get((collection, record_id), {}).get("resource_id"):
            raise HTTPException(409, "Deregister the managed resource first")
        try:
            app.registry.save(collection, record_id, None)
        except ValueError as error:
            raise HTTPException(409, str(error)) from None
        app.history.clear_registration(collection, record_id)


async def manage_resource(collection, record_id, *, remove_resource):
    async with config_lock:
        app = runtime()
        item = app.registry.snapshot[collection].get(record_id)
        if not isinstance(item, Connection) or item.registration != "managed":
            raise HTTPException(404, "Managed model or MCP server not found")
        if app.gateway.settings.mode != "live":
            raise HTTPException(409, "Gateway registration requires live mode")
        if item.enabled:
            raise HTTPException(409, "Disable the connection before gateway changes")
        current = app.history.registrations().get((collection, record_id), {})
        resource_id = current.get("resource_id")
        if remove_resource:
            if not resource_id:
                raise HTTPException(409, "No managed resource to deregister")
            protocol = "chat_completions" if collection == "models" else "mcp"
            if any(agent.protocol == protocol and agent.connection == record_id
                   for agent in app.registry.snapshot["agents"].values()):
                raise HTTPException(409, "Unlink dependent agents before deregistering")
        try:
            if remove_resource:
                await app.gateway.deregister(item, resource_id)
                app.history.clear_registration(collection, record_id)
                return {"state": "pending"}
            resource_id = str(await app.gateway.register(item, resource_id))
            app.history.set_registration(collection, record_id, resource_id, "registered")
            return {"state": "registered", "resource_id": resource_id}
        except Exception as error:
            app.history.set_registration(collection, record_id, resource_id, "sync_failed")
            detail = str(error) if isinstance(error, GatewayError) else "LiteLLM management request failed"
            raise HTTPException(502, detail) from None


@router.post("/api/admin/config/{collection}/{record_id}/sync")
async def sync(collection: Collection, record_id: RecordID, payload: dict):
    return await manage_resource(collection, record_id, remove_resource=False)


@router.post("/api/admin/config/{collection}/{record_id}/deregister")
async def deregister(collection: Collection, record_id: RecordID, payload: dict):
    return await manage_resource(collection, record_id, remove_resource=True)
