# Connector catalog, models, MCP and external agents

## Files and terminology

```text
connectors/
  agents/catalog.yaml       Agent choices presented to the router
  models/*.json             Model or hosted-agent gateway aliases
  mcp_servers/*.json        MCP gateway server aliases
  rest_servers/*.json       Inactive REST connector definitions
```

`ConnectorCatalog` loads these files and validates the complete snapshot. JSON
record IDs must match filename stems. IDs use lowercase letters, numbers,
underscores and hyphens, up to 64 characters. Agent IDs and connection IDs are
different fields. Gateway aliases must be unique within their collection,
case-insensitively. Records reject unknown fields.

```sh
python - <<'PY'
from app.orchestration.catalog import ConnectorCatalog
from app.settings import ROOT
catalog = ConnectorCatalog(ROOT)
for collection, records in catalog.snapshot.items():
    print(collection, sorted(records))
PY
```

This validates files without calling a provider. Use the admin to edit a running
app: it validates first, writes atomically, and replaces the in-memory snapshot.
If you edit files manually, restart the app; its cached snapshot is not a live
filesystem watcher. Prefer one application worker for consistent local state.

## Model example

`connectors/models/local-chat.json` refers to an existing gateway alias:

```json
{
  "id": "local-chat",
  "name": "Local Ollama chat via LiteLLM",
  "enabled": true,
  "registration": "existing",
  "alias": "local-chat"
}
```

An agent in `catalog.yaml` points to that connection ID:

```yaml
- id: local-assistant
  name: Local Assistant
  protocol: chat_completions
  enabled: true
  description: General questions and conversation.
  capabilities: [general, conversation]
  connection: local-chat
  mock_reply: Local assistant fixture reply.
```

Enabling this connector does not pull a model or register the gateway alias.
The alias must already be in LiteLLM and permitted for the inference key.

```sh
python docs/scripts/dev_check.py models
python docs/scripts/dev_check.py model --record local-chat --message 'Say hello.'
python docs/scripts/dev_check.py llm --message 'Say hello.'
```

The first lists visible aliases. The second directly tests the connector's
ordinary Chat Completions path. The third tests the configured routing alias
through MAF. Different aliases can succeed or fail independently.

## Existing versus managed registration

`existing` means the gateway administrator already configured the model/MCP
server. The app references it and does not automatically create or delete it.

`managed` means AgentOrc can synchronize it using LiteLLM's management API and
`LITELLM_MANAGEMENT_KEY`. A managed model needs a URL and `upstream_model`; a
managed MCP server needs a URL. Authenticated managed MCP also needs an allowed
credential environment-variable reference. No literal secret belongs in JSON.

The local state `pending`, `registered`, or `sync_failed` and gateway resource
ID are stored in SQLite's `registrations` table. This is synchronization state,
not a periodic connectivity monitor. Restoring a stale SQLite backup can restore
stale registration state; validate the remote resource afterward.

Managed lifecycle:

1. Set live mode and ensure the management key is authorized.
2. Save the connection disabled with `registration: managed`.
3. Use Sync with LiteLLM and confirm registration succeeded.
4. Grant the inference key the required resource permissions in LiteLLM.
5. Enable the connection, then link and enable the agent.
6. Before changing gateway settings, disable dependent agents and the connection.
7. Before deregistering, unlink dependent agents and keep the connection disabled.
8. Deregister first, then remove the local record.

The admin never grants gateway team/key permissions automatically. A management
write succeeding is not proof that the inference key can call the resource.
Organization gateways must support/enable database-backed model management.

## Admin API commands

Browse `/admin` or `/docs`. For shell examples, use your actual local username;
curl prompts for the password. The JSON filename here is a local payload you
prepare, not a file included in the repository.

```sh
curl -fsS -u admin http://127.0.0.1:8000/api/admin/config
curl -fsS -u admin -X PUT \
  http://127.0.0.1:8000/api/admin/config/models/MODEL_RECORD_ID \
  -H 'Content-Type: application/json' --data-binary @YOUR_MODEL_PAYLOAD.json
curl -fsS -u admin -X POST \
  http://127.0.0.1:8000/api/admin/config/models/MODEL_RECORD_ID/sync \
  -H 'Content-Type: application/json' -d '{}'
```

Replace uppercase placeholders. PUT replaces/validates the full record, not an
arbitrary partial patch. Record ID must match the URL. Sync/deregister endpoints
expect a JSON body, even though it is currently just `{}`. Writes and sync are
mutations; do not use them merely to inspect whether a resource exists.

Common statuses: 422 for a malformed record; 404 for an unknown record; 409 for
invalid state/order or dependency conflicts; 502 for a gateway management failure.

## MCP discovery before invocation

All MCP runtime sessions go through LiteLLM's `/mcp` endpoint, not directly to
the upstream server URL stored on a managed record. The gateway client sends
`x-litellm-api-key: Bearer …` and `x-mcp-servers: <alias>`. It opens a Streamable
HTTP session and calls `initialize()` before discovery or invocation.

```sh
python docs/scripts/dev_check.py mcp
python docs/scripts/dev_check.py mcp-tools --record mcp_server_1
```

`mcp` lists configured local records, not every remote server known to LiteLLM.
`mcp-tools` performs actual session initialization and tool discovery. It follows
pagination up to twenty pages and reports whether the listing is complete.
An enabled connector can be tested even when no agent points to it. A disabled
connector returns 409 from the diagnostics endpoint.

Use the exact discovered tool name, including any gateway/server prefix. Do not
assume the sample `search` name is the name your gateway advertises. Inspect its
`inputSchema` before building arguments.

## Explicit tool invocation versus MAF's tool loop

This executes a specific advertised tool with explicit arguments:

```sh
python docs/scripts/dev_check.py mcp-invoke \
  --record mcp_server_1 --tool REPLACE_WITH_ADVERTISED_NAME \
  --arguments '{"query":"onboarding"}'
```

The tool name and `query` field are examples. Use the actual schema. This check
validates JSON arguments and calls the MCP SDK; it does not ask the model to
choose the tool. It can perform upstream actions, so use a known read-only tool
when testing connectivity. A tool's `isError` response is treated as a failure.

This is the distinct MAF model-driven test:

```sh
python docs/scripts/dev_check.py mcp-agent \
  --record mcp_server_1 --message 'Use the search tool to find the onboarding guide.'
```

It constructs `MCPStreamableHTTPTool`, loads tools, attaches them to a MAF Agent,
and runs a model capable of tool calls. The response includes `tool_calls`,
`tool_results`, and `tool_invoked`. A model can return text without calling a
tool. `tool_invoked` is based on emitted function-result messages and is not a
universal guarantee that an upstream side effect succeeded; inspect results.
This diagnostic exposes the selected server's available tools to the model;
it is not restricted to the normal orchestrator agent's single `tool` field.

Finally, test `/orchestrator` in live mode to exercise eligibility, routing,
configured tool selection, MAF argument generation, validation, SDK invocation
and synthesis together. Success in one diagnostic is not success of every path.

## LibreChat and future protocols

A hosted LibreChat agent can be represented as a managed model using an API
base URL ending `/api/agents/v1` and its real upstream agent ID. The gateway's
model registration uses an OpenAI-compatible provider route. Ensure the provider
credential referenced by `AGENTORC_UPSTREAM_*` is available inside the LiteLLM
process; the bundled Compose does not automatically forward arbitrary host vars.

For managed MCP, credential values are resolved by the AgentOrc process and sent
to authorized gateway management for storage. That differs from managed-model
environment references, which the gateway process resolves.

`responses` and `rest` are not enabled runtime handlers. REST records currently
require `enabled: false`. Foundry and Dataiku records are placeholders; catalog
presence does not implement their protocols. Implement a handler, validation,
auth and tests before enabling another protocol.

## Debug order and tests

Check local record validation → gateway visibility/permissions → discovery →
schema-valid explicit invocation → MAF tool loop → full live orchestration.
This order shows which layer failed without repeatedly changing every setting.

```sh
LANGFUSE_BASE_URL= python -m unittest discover -s tests -p 'test_orchestration.py' -v
LANGFUSE_BASE_URL= python -m unittest discover -s tests -p 'test_api.py' -v
```

MCP tests use a fake session to prove configured-tool dispatch and argument
validation. Enterprise tool success was not established by the MAF/Langfuse
incident's final model-only trace.
