# AgentOrc

Developer documentation: [guide index](docs/README.md), including the
[MAF/Langfuse debugging runbook](docs/maf_langfuse_debug.md),
[orchestrator](docs/orch_agent.md), and [authentication](docs/auth.md).

## Service startup and real diagnostics

Use the Python 3.13 environment for all commands below. Start infrastructure and
then run the application in another terminal:

```sh
source .venv-chat/bin/activate
python -m app.services.setup
python -m app.services.lifecycle up all
python -m app.services.lifecycle serve
```

Use `status`, `logs`, or `stop` in place of `up`; optionally select `litellm`,
`langfuse`, or `librechat`. `stop` retains database volumes. Ollama runs on the host
and must already be started. All services use `infra/compose.yaml` and the root
`.env`; see `infra/README.md` for a new-PC setup. MAF and authentication are application services,
not separate Docker servers.

For real requests set `AGENTORC_MODE=live`, `LITELLM_ROUTING_MODEL=phi4-mini`,
and `LITELLM_SYNTHESIS_MODEL=phi4-mini` in `.env`, with a working inference key,
then restart the application. The routing model must support JSON Schema output;
the MCP agent test additionally requires model tool-call support. The enabled
`local-assistant` uses the `local-chat` gateway alias. Enterprise fixtures remain
disabled until their upstream aliases and tools are configured and verified.

Open `/docs` and authorize with the same local username and password as chat.
The following diagnostic endpoints make real calls even if chat is in mock mode
(the full orchestrator test instead rejects mock mode):

| Method and path under `/api/diagnostics` | Checks |
| --- | --- |
| `GET /auth` | Authenticated identity and roles |
| `GET /services` | LiteLLM, Ollama, LibreChat, Langfuse connectivity, eligible agents |
| `GET /docker` | Container states and LiteLLM PostgreSQL query |
| `GET /langfuse` | Project API credentials (not proof of trace delivery) |
| `GET /models` | Models visible to the inference key |
| `POST /llm` | MAF model call using routing alias |
| `POST /models/{id}` | Configured model connector call |
| `POST /orchestrator` | Live routing, invocation and synthesis |
| `GET /mcp` | Configured MCP connectors (not discovery of unconfigured gateway servers) |
| `GET /mcp/{id}/tools` | Initialize server session and discover advertised tools |
| `POST /mcp/{id}/invoke` | Validate arguments and invoke a specified tool |
| `POST /mcp/{id}/agent` | MAF opens MCP, gives tools to model and runs its tool-call loop |

Prompt bodies are `{"message":"your request"}`. Explicit invocation bodies are
`{"tool":"advertised_name","arguments":{}}`. Tool tests execute real tools;
choose a read operation when checking connectivity. The MAF test reports
`tool_calls` so a text-only model answer is not mistaken for a successful tool call.
Probe failures return `status=error` and a sanitized exception type; chat returns
its normal orchestration status. Langfuse availability is independent of routing.

AgentOrc is a local proof of concept for enterprise agent orchestration. Microsoft Agent Framework chooses one eligible agent from a YAML registry and synthesizes its result. Live model and agent requests use LiteLLM. Chainlit provides chat and history, FastAPI exposes the same orchestration flow, and Langfuse receives OpenTelemetry traces when configured.

The local dependency stacks are documented in [`infra/README.md`](infra/README.md). LibreChat and Langfuse are intentionally kept as Docker-managed dependencies rather than embedded in the AgentOrc application.

## Start in mock mode

From the project root, use Python 3.13.

```sh
python3.13 -m venv .venv-chat
source .venv-chat/bin/activate
python -m pip install -r requirements.txt
python -m app.services.setup
```

Setup generates the local credentials in `.env` and defaults to `AGENTORC_MODE=mock` and `AGENTORC_USERNAME=admin`. Use the generated `AGENTORC_PASSWORD` to sign in. Keep `CHAINLIT_AUTH_SECRET` stable across restarts to preserve sign-in cookies. The account has both chat and admin access. SQLite automatically creates `db/history.sqlite3` and its tables; existing legacy history is copied there once, with the original retained. Database files and `.env` are ignored by Git.

```sh
python -m uvicorn main:app --host 127.0.0.1 --reload
```

- Sign in and try “How much annual leave can I carry forward?” or “Search for the onboarding document.” Chainlit shows the selected agent, protocol, trace ID, timings, and available sources. [Open chat](http://127.0.0.1:8000/chat/)
- Manage agents and connections using the same local credentials. [Open admin](http://127.0.0.1:8000/admin)
- Explore authenticated REST calls. [Open API docs](http://127.0.0.1:8000/docs)

Mock mode selects agents by fixture keywords and returns simulated replies. It works without Ollama, Docker, or external credentials. Chainlit stores user-owned threads and framework conversation sessions in SQLite. REST calls are stateless.

## Run against LiteLLM

To run the local gateway on macOS, open Docker Desktop and Ollama. Confirm the models are available, or pull them first.

```sh
ollama list
ollama pull qwen2.5:0.5b
ollama pull phi4-mini
```

If Docker is absent from your shell’s PATH, run `export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"`.

Set `LITELLM_API_KEY` and `LITELLM_DB_PASSWORD` in `.env` before starting Compose. For a fresh setup, generate a key from `openssl rand -hex 32` with an `sk-` prefix and a database password from `openssl rand -hex 24`. Reuse credentials for an existing PostgreSQL volume.

```sh
docker compose --env-file .env -f infra/litellm/compose.yaml up -d
docker compose --env-file .env -f infra/litellm/compose.yaml ps
curl -fsS http://127.0.0.1:4000/health/liveliness
```

LiteLLM runs on `127.0.0.1:4000`, with PostgreSQL behind it. It reaches Ollama through `host.docker.internal:11434`. Its bundled aliases are `local-chat` for `qwen2.5:0.5b` and `phi4-mini` for `phi4-mini:latest`. These models alone do not supply the enterprise HR or search integrations.

For enterprise verification, set the following variables and restart AgentOrc.

| Setting | Value |
| --- | --- |
| `AGENTORC_MODE` | `live` |
| `LITELLM_BASE_URL` | Gateway API root, including `/v1` |
| `LITELLM_VIRTUAL_KEY` | Inference key with access to the routing and synthesis aliases, external model aliases, and MCP servers |
| `LITELLM_ROUTING_MODEL` | Alias for a model that supports Chat Completions JSON Schema structured outputs. Falls back to `LITELLM_MODEL` |
| `LITELLM_SYNTHESIS_MODEL` | Optional synthesis alias. Defaults to the routing model |
| `LITELLM_MANAGEMENT_KEY` | Separate authorized key for admin registration and deregistration |

The inference client uses `LITELLM_API_KEY` when no virtual key is set. Verify that the configured runtime key has access to newly registered resources. The admin never grants LiteLLM team or key permissions automatically.

### Manage connections

- **Existing LiteLLM resource.** Add a model or MCP record with registration set to `existing` and provide its gateway alias. Enable the connection, then link it to an agent and enable the agent. The agent’s MCP tool value must match the exact advertised name from the gateway’s server-scoped tool listing, including any prefix. [LiteLLM MCP configuration](https://docs.litellm.ai/docs/mcp_config_reference)
- **Managed LibreChat model.** Save the record disabled with registration set to `managed`, a gateway alias, the LibreChat Agents API base URL ending in `/api/agents/v1`, and the upstream agent ID. If an upstream key is required, enter the name of an `AGENTORC_UPSTREAM_*` environment variable available to the LiteLLM process. The bundled Compose file enables database-backed model storage. An organizational gateway must enable it for management API writes. [LiteLLM model management](https://docs.litellm.ai/docs/proxy/model_management)
- **Managed MCP server.** Save the record disabled with registration set to `managed`, its alias, and its Streamable HTTP endpoint. If it requires bearer-token or API-key authentication, reference an `AGENTORC_UPSTREAM_*` variable available to AgentOrc. AgentOrc sends that value to LiteLLM’s management API for storage. Grant the inference key access to the resulting MCP server in LiteLLM.
- For a managed record, use **Sync with LiteLLM** before enabling it. To change gateway settings, disable dependent agents and the connection, edit it, and sync again. To remove a managed resource from LiteLLM, unlink dependent agents, disable the connection, and use **Deregister from LiteLLM**, then remove the local record.
- **REST servers** can be created, edited, and removed as inactive records. Dataiku and Foundry are disabled starter entries.

The admin writes YAML or JSON files to the project directory. Run one application worker for this local PoC. Use the admin or restart after editing registry files directly. Local sync status and gateway resource IDs are stored in SQLite.

## Langfuse

Set `LANGFUSE_BASE_URL`, `LANGFUSE_PUBLIC_KEY`, and `LANGFUSE_SECRET_KEY` in `.env`, then restart. Send a chat and look up the trace ID from the response in your Langfuse project. AgentOrc records routing, validation, invocation, and synthesis timings. Prompts, responses, tool payloads, and credentials are excluded from application trace capture. LiteLLM receives W3C trace headers and must be configured for compatible telemetry if you want its spans in the same trace. Without Langfuse settings, the response shows export is unconfigured. [Langfuse and Microsoft Agent Framework](https://langfuse.com/integrations/frameworks/microsoft-agent-framework)

## REST and health checks

From a second terminal, use the local account. Curl prompts for the password.

```sh
curl -fsS http://127.0.0.1:8000/health
curl -fsS -u admin http://127.0.0.1:8000/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"How much annual leave can I carry forward?"}'
```

The JSON result includes `reply`, `status`, `mode`, `intent`, `agent_id`, `protocol`, `sources`, `duration_ms`, `steps`, and `trace_id`. A missing live gateway configuration returns HTTP 503. A failed orchestration step returns HTTP 502. Clarification and unavailable-agent outcomes return HTTP 200 with an explicit status.

To check the local gateway directly, run an authenticated request from the project root.

```sh
(
  . ./.env
  curl -fsS "$LITELLM_BASE_URL/chat/completions" \
    -H "Authorization: Bearer ${LITELLM_VIRTUAL_KEY:-$LITELLM_API_KEY}" \
    -H 'Content-Type: application/json' \
    -d '{"model":"local-chat","messages":[{"role":"user","content":"Say hello."}],"max_tokens":32}'
)
```

## Troubleshoot and stop

- Inspect gateway startup or database errors with `docker compose --env-file .env -f infra/litellm/compose.yaml logs --tail=100 litellm postgres`.
- If LiteLLM cannot reach Ollama, confirm `ollama list` works on the Mac and check the endpoint in `infra/litellm/config.yaml`.
- If an alias fails in live mode, check the inference key’s access, alias spelling, and registry status. For MCP, check the discovered tool name and schema. Live errors stay visible and do not fall back to mock answers.
- Stop FastAPI with Ctrl+C. Stop the local gateway and PostgreSQL using `docker compose --env-file .env -f infra/litellm/compose.yaml down`. The PostgreSQL volume and SQLite chat history are retained.

## Project layout

| Location | Responsibility |
| --- | --- |
| `main.py`, `app/api/` | FastAPI entry point, chat API and admin |
| `app/orchestration/` | Registry validation, master agent, protocol handlers, and model routing |
| `app/auth.py`, `app/persistence/`, `app/telemetry.py` | Account abstraction, SQLite history, and OpenTelemetry |
| `frontend/` | Chainlit authentication, chat, and resume callbacks |
| `connectors/agents/catalog.yaml` | Agent routing catalog |
| `connectors/models/`, `connectors/mcp_servers/`, `connectors/rest_servers/` | External connector definitions |
| `app/orchestration/catalog.py` | Connector schemas, validation and persistence |
| `app/services/` | Auth, telemetry, diagnostics and service lifecycle |
| `infra/` | LiteLLM, LibreChat and Langfuse infrastructure |

Run the automated checks with `python -m unittest discover -s tests -v`.
