import os
from contextlib import asynccontextmanager
from urllib.parse import quote

import httpx
from agent_framework import Agent, MCPStreamableHTTPTool
from agent_framework.openai import OpenAIChatCompletionClient
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from opentelemetry.propagate import inject
from pydantic import BaseModel

from app.settings import Settings
from .catalog import MCPConnection, ModelConnection


class GatewayError(Exception):
    pass


class Gateway:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.root = settings.gateway.removesuffix("/v1")

    def headers(self, *, management=False, mcp=False):
        key = self.settings.management_key if management else self.settings.api_key
        if not key:
            raise GatewayError("LiteLLM credentials are missing")
        headers = {"x-litellm-api-key" if mcp else "Authorization": f"Bearer {key}"}
        inject(headers)
        return headers

    def model(self, role: str, connection: ModelConnection | None = None) -> str:
        if role == "routing":
            alias = self.settings.routing_model
        elif role == "synthesis":
            alias = self.settings.synthesis_model
        elif role == "subagent" and connection:
            alias = connection.alias
        else:
            raise GatewayError("Unknown model role")
        if not alias:
            raise GatewayError("LiteLLM model alias is missing")
        return alias

    async def complete(self, role: str, instructions: str, prompt: str, schema: type[BaseModel] | None = None):
        client = OpenAIChatCompletionClient(
            base_url=self.settings.gateway, api_key=self.settings.api_key,
            model=self.model(role), default_headers=self.headers(),
        )
        try:
            agent = Agent(client=client, instructions=instructions)
            response = await agent.run(prompt, options={"response_format": schema} if schema else {})
        finally:
            await client.close()
        value = response.value if schema else response.text.strip()
        if not value:
            raise GatewayError("The model returned no usable response")
        return value

    async def chat(self, connection: ModelConnection, messages: list[dict]) -> dict:
        async with httpx.AsyncClient(timeout=45) as client:
            response = await client.post(
                f"{self.settings.gateway}/chat/completions", headers=self.headers(),
                json={"model": self.model("subagent", connection), "messages": messages},
            )
            response.raise_for_status()
            return response.json()

    async def agent_with_mcp(self, connection: MCPConnection, prompt: str):
        headers = self.headers(mcp=True)
        headers["x-mcp-servers"] = connection.alias
        client = OpenAIChatCompletionClient(
            base_url=self.settings.gateway, api_key=self.settings.api_key,
            model=self.model("routing"), default_headers=self.headers(),
        )
        try:
            async with MCPStreamableHTTPTool(
                name=connection.id, url=f"{self.root}/mcp", static_headers=headers,
                load_prompts=False, request_timeout=35,
            ) as tools:
                agent = Agent(client=client, tools=[tools], instructions=
                              "Use the available MCP tools to answer the request. Report tool failures honestly.")
                response = await agent.run(prompt)
                calls = [content for message in response.messages for content in message.contents
                         if content.type == "function_call"]
                results = [content for message in response.messages for content in message.contents
                           if content.type == "function_result"]
                return {"reply": response.text, "framework": "Microsoft Agent Framework",
                        "tool_calls": len(calls), "tool_results": len(results),
                        "tool_invoked": bool(results)}
        finally:
            await client.close()

    @asynccontextmanager
    async def mcp(self, connection: MCPConnection):
        headers = self.headers(mcp=True)
        headers["x-mcp-servers"] = connection.alias
        async with httpx.AsyncClient(headers=headers, timeout=35) as client:
            async with streamable_http_client(f"{self.root}/mcp", http_client=client) as (receive, send, _):
                async with ClientSession(receive, send) as session:
                    await session.initialize()
                    yield session

    async def manage(self, method, path, payload):
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.request(
                method, f"{self.root}{path}", json=payload, headers=self.headers(management=True),
            )
            if response.is_error:
                raise GatewayError(f"LiteLLM management request returned HTTP {response.status_code}")
            return response.json() if response.content else {}

    async def register(self, connection: ModelConnection | MCPConnection, resource_id: str | None):
        secret_name = connection.credential_env
        # Provider secrets are resolved by name in the gateway process for model aliases.
        if isinstance(connection, ModelConnection):
            payload = {
                "model_name": connection.alias,
                "litellm_params": {
                    "model": f"openai/{connection.upstream_model}",
                    "api_base": str(connection.url).rstrip("/"),
                },
            }
            if secret_name:
                payload["litellm_params"]["api_key"] = f"os.environ/{secret_name}"
            if resource_id:
                await self.manage("PATCH", f"/model/{quote(resource_id, safe='')}/update", payload)
                return resource_id
            data = await self.manage("POST", "/model/new", payload)
            return data["model_info"]["id"]

        payload = {"server_name": connection.alias, "alias": connection.alias,
                   "url": str(connection.url), "transport": "http", "auth_type": connection.auth_type}
        if connection.auth_type != "none":
            secret = os.getenv(secret_name or "")
            if not secret:
                raise GatewayError("The MCP credential environment variable is missing")
            payload["credentials"] = {"auth_value": secret}
        if resource_id:
            payload["server_id"] = resource_id
            await self.manage("PUT", "/v1/mcp/server", payload)
            return resource_id
        data = await self.manage("POST", "/v1/mcp/server", payload)
        return data["server_id"]

    async def deregister(self, connection: ModelConnection | MCPConnection, resource_id: str):
        if isinstance(connection, ModelConnection):
            await self.manage("POST", "/model/delete", {"id": resource_id})
        else:
            await self.manage("DELETE", f"/v1/mcp/server/{quote(resource_id, safe='')}", None)
