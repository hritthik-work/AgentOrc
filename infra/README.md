# Local infrastructure setup

Install Python 3.13, Docker Desktop with Compose v2, and Ollama. Start Docker
Desktop and Ollama, then run from the repository root:

```sh
python3.13 -m venv .venv-chat
source .venv-chat/bin/activate
python -m pip install -r requirements.txt
python -m app.services.setup
ollama pull qwen2.5:0.5b
ollama pull phi4-mini
docker compose --env-file .env -f infra/compose.yaml up -d --wait --wait-timeout 180
python -m app.services.lifecycle serve
```

Setup creates `.env`, generates missing secrets, upgrades the old default SQLite
path, and preserves existing credentials. It is safe to rerun. Credentials are
stored in `.env` and are not printed. Keep this file private and retain it when
moving persistent volumes. Never regenerate encryption keys or database
passwords for existing data.

The common Compose file starts LiteLLM/PostgreSQL, LibreChat/MongoDB, and Langfuse
web/worker with PostgreSQL, ClickHouse, Redis and MinIO. Server data uses named
volumes. LibreChat's optional RAG/vector search and Meilisearch are excluded from
this basic chat/agent stack. Ollama stays on the host.

| Service | Address | Login/settings |
| --- | --- | --- |
| AgentOrc chat/admin/docs | http://127.0.0.1:8000 | AGENTORC_USERNAME / AGENTORC_PASSWORD |
| LiteLLM | http://127.0.0.1:4000 | LITELLM_API_KEY or virtual key |
| LibreChat | http://127.0.0.1:3080 | Register a separate local account |
| Langfuse | http://127.0.0.1:3000 | LANGFUSE_INIT_USER_EMAIL / LANGFUSE_INIT_USER_PASSWORD |

On a fresh database, Langfuse initialization creates an organization, project,
API keys and user using `.env`. Existing projects are not reset; supply their
real project keys. LibreChat login is independent of AgentOrc. Enterprise agent
and MCP registration still require their actual upstream endpoints and keys.

Set `AGENTORC_MODE=live` and restart FastAPI after `/api/diagnostics/llm` succeeds.
The routing model must support JSON Schema; MAF MCP tests also require tool-call
support. Setup defaults new routing/synthesis aliases to `phi4-mini`; verify
support with your installed Ollama/model versions.

## Lifecycle

For an 8 GB development Mac, avoid `up all` during normal work. To reuse the
original LiteLLM project/database and run only the tracing stack:

```sh
python -m app.services.lifecycle up legacy-litellm
python -m app.services.lifecycle up langfuse
```

Keep the common stack's `litellm`, `litellm-postgres`, `librechat` and
`librechat-mongodb` stopped in this arrangement. The legacy gateway and common
gateway both publish port 4000, so they cannot run together. Langfuse still needs
its worker, PostgreSQL, ClickHouse, Redis and MinIO. Test `POST /api/diagnostics/llm`
with a `message` body for a real MAF model call; its response includes the trace
ID to find in Langfuse. This test works even when ordinary chat is in mock mode.
The exporter sends the Langfuse v4 ingestion header for immediate observation
availability. For API verification use `/api/public/v2/observations?traceId=...`
with a bounded start/end time; the deprecated trace endpoint may return 404
even though the new observations have arrived. Prompt and response capture stays
disabled in application telemetry; spans, model metadata and timings are recorded.

```sh
python -m app.services.lifecycle up all
python -m app.services.lifecycle status
python -m app.services.lifecycle logs
python -m app.services.lifecycle stop all
```

Select `litellm`, `langfuse`, or `librechat` instead of `all` to target one service.
Starting Langfuse also starts its worker; Compose starts required dependencies.
`stop` retains all volumes and stops the selected service group including its
databases/dependencies. `restart` restarts that group. `legacy-litellm` targets
the original LiteLLM Compose project rather than the common stack.

## SQLite and startup inventory

SQLite needs no server or manual schema import. The app automatically creates
`db/history.sqlite3` and its tables. When the default destination is absent and
`.agentorc/history.sqlite3` exists, SQLite's backup API copies history including
committed WAL data. The source is retained and an existing destination is never
overwritten. Custom `AGENTORC_DB` paths are respected. Stop the old app before
migration so it cannot write more history to the source. A new PC starts with
empty history unless you transfer a SQLite backup. Stop the app before manually
copying its database and any WAL files.

Startup logs report SQLite location and counts, connector counts and eligible
agents, HTTP reachability, LiteLLM readiness, Docker containers, and `SELECT 1`
against discovered LiteLLM PostgreSQL containers. The SQL probe checks the local
database; gateway readiness separately checks LiteLLM. Missing optional services
or Docker are logged without stopping FastAPI. Startup does not invoke models or
tools, or create containers. `/api/diagnostics/docker` repeats the Docker checks.

## Moving from separate stacks

Older stack files remain under `infra/litellm/`, `infra/langfuse/` and
`infra/librechat/`. The common stack uses project `agentorc` and fresh volumes;
it does not adopt or overwrite their databases. Stop the old stacks first to
release ports 4000, 3080 and 3000. Keep old volumes/secrets and migrate their data
separately if needed. Virtual keys must be recreated in a fresh LiteLLM database;
unset LITELLM_VIRTUAL_KEY to use the local master key during initial setup.

If Docker reports its metadata filesystem is read-only, repair/restart Docker
Desktop and check free disk space. Do not delete database volumes. Initial image
downloads and database migrations can take several minutes; inspect logs and
rerun `up` if the wait timeout expires.
