# Infrastructure setup and resource debugging

## Two Compose projects, not two copies to run together

| Project / file | Purpose | Persistent data |
| --- | --- | --- |
| `litellm` / `infra/litellm/compose.yaml` | Original gateway and PostgreSQL | Original named PostgreSQL volume and virtual keys |
| `agentorc` / `infra/compose.yaml` | Common local infrastructure | Separate named volumes for gateway, LibreChat and Langfuse |

Both gateway definitions bind host port 4000. Select one. `legacy-litellm` in the
lifecycle command means the original project's Compose file, not an old Python
package. Standalone upstream files under `infra/langfuse/` and
`infra/librechat/` remain references/alternative stacks; the lifecycle service
now uses the common file for those groups.

On the 8 GB development Mac, the working arrangement was original gateway plus
Langfuse, with LibreChat and the duplicate common gateway/database stopped. The
common file supports all services, but a shared YAML does not make them cheap to
run. Langfuse itself still requires web, worker, PostgreSQL, ClickHouse, Redis,
and MinIO. Ollama runs separately on the host.

## New PC: Python and initial configuration

Install Python 3.13, Docker Desktop/Compose, and Ollama. Then:

```sh
python3.13 -m venv .venv-chat
source .venv-chat/bin/activate
python -m pip install -r requirements.txt
python -m app.services.setup
ollama pull qwen2.5:0.5b
ollama pull phi4-mini
```

Setup fills `.env` and creates `db/`. SQLite tables appear when runtime starts.
A fresh machine does not need a database dump merely to start. It will have
empty history unless you restore a backup. Setup does not discover or recover
an old Docker project's database passwords.

For a new machine using only the common gateway:

```sh
python -m app.services.lifecycle up litellm
```

For the current machine's original gateway/database instead:

```sh
python -m app.services.lifecycle up legacy-litellm
```

After choosing one gateway, add tracing when needed:

```sh
python -m app.services.lifecycle up langfuse
python -m app.services.lifecycle serve
```

`serve` starts FastAPI/Chainlit/MAF/auth in the current Python environment; it
does not start infrastructure. Run it in its own terminal. Use Ctrl+C to stop.
Avoid multiple Uvicorn processes and multiple application workers for this PoC.

The all-services command is explicit and useful only when you have resources:

```sh
python -m app.services.lifecycle up all
```

It must not be used while the original gateway is already serving port 4000.

## Lifecycle behavior

```sh
python -m app.services.lifecycle status
python -m app.services.lifecycle status legacy-litellm
python -m app.services.lifecycle logs langfuse
python -m app.services.lifecycle logs legacy-litellm
python -m app.services.lifecycle restart langfuse
python -m app.services.lifecycle restart legacy-litellm
```

`status` without a stack shows the common project, not the separate original
project. Use `docker ps -a` for a cross-project view. `up langfuse` selects web
and worker, and Compose brings their dependencies up. `stop`, `restart`, `logs`
and `status` select the whole named group, including its dependencies.
`restart` operates on existing containers; use `up` after changing Compose
environment, mounts, image configuration, or health checks.

```sh
python -m app.services.lifecycle stop librechat
python -m app.services.lifecycle stop litellm
python -m app.services.lifecycle stop langfuse
python -m app.services.lifecycle stop legacy-litellm
```

Choose only the groups you intend to stop. These commands retain volumes.
Stopping LibreChat releases its MongoDB too. Stopping Langfuse releases all six
of its services. Stopping a gateway is independent of stopping FastAPI.

## Addresses and network boundaries

| Host URL | Serving service |
| --- | --- |
| `http://127.0.0.1:8000` | FastAPI / Chainlit |
| `http://127.0.0.1:4000/v1` | Selected LiteLLM gateway |
| `http://127.0.0.1:11434` | Ollama on macOS |
| `http://127.0.0.1:3000` | Langfuse web |
| `http://127.0.0.1:3080` | Optional LibreChat |
| `http://127.0.0.1:9090` | Langfuse's published MinIO endpoint |

Inside a container, `127.0.0.1` means that container, not the Mac. LiteLLM uses
`host.docker.internal:11434` to reach host Ollama. Common-stack LibreChat uses
`http://litellm:4000/v1` on the Compose network. That name refers to the common
gateway, not a separate project's original container. If you later run LibreChat
against the original gateway, update its config/network address deliberately;
the current common config is not automatically switched by `legacy-litellm`.

The common LibreChat stack includes basic chat/agent support and MongoDB. It
does not include optional RAG/vector search or Meilisearch services from the
full upstream repository. Starting it does not create enterprise agents.

## What the startup report means

`main.py` awaits `app/services/startup.py:report()` before accepting requests.
It prints the mode, SQLite path and counts, connector counts/eligibility, HTTP
checks, Docker inventory, and a local PostgreSQL `SELECT 1` query.

HTTP checks run concurrently. The usual HTTP request timeout is 10 seconds;
Docker subprocesses have an 8-second timeout. Docker SQL queries are only made
against running matching PostgreSQL containers. Root `/health` only confirms
FastAPI is serving; it is not aggregate infrastructure readiness.

Unavailable optional services are recorded but do not prevent startup. Local
configuration errors, invalid catalog records, or an unwritable SQLite path
can still prevent startup because runtime must initialize those resources.

If you intentionally stopped LibreChat, `Resource librechat: ConnectError` is an
expected unavailable optional dependency. `telemetry: configured` says the
exporter was constructed, not that a trace arrived. Use the live trace lookup.

```sh
python docs/scripts/dev_check.py services
python docs/scripts/dev_check.py docker
python docs/scripts/dev_check.py langfuse
```

## Inspect overload before increasing timeouts

On macOS:

```sh
df -h /System/Volumes/Data
memory_pressure
sysctl -n hw.memsize hw.logicalcpu
docker system df
docker stats --no-stream --format '{{.Name}} CPU={{.CPUPerc}} RAM={{.MemUsage}}'
docker ps -a --format '{{.Names}} | {{.Status}} | {{.Ports}}'
```

Resource pressure can make Docker CLI, gateway health, databases and Langfuse
all time out together. A container marked running is only a process-state check.
Even a healthy gateway liveness check does not prove DB-backed inference works.
CPU caps in the Compose files are ceilings, not reservations or RAM limits.
Increasing exporter timeouts accommodates slow ingestion but does not solve
overload. Do not repeatedly pull/recreate a whole stack while the host is thrashing.

The optional VM pressure command is in [maf_langfuse_debug.md](maf_langfuse_debug.md).
`docker stats` itself timing out is useful evidence that this is broader than
one wrong application password.

## Diagnose a port collision or stale mount

```sh
lsof -nP -iTCP:4000 -sTCP:LISTEN
docker ps -a --format '{{.Names}} | {{.Ports}}'
```

Stop the undesired gateway, then start the desired project. Do not solve a port
collision by randomly changing `.env` without checking which service owns the port.

If an original container references the pre-refactor `litellm/config.yaml`, use
the updated Compose file to recreate that container. Restart cannot repair a
saved mount definition. The original PostgreSQL volume is separate and retained.

## Docker storage errors

For `meta.db: read-only file system`, stop retrying image pulls. Inspect disk
space and Desktop status, then restart Docker Desktop after addressing storage:

```sh
docker desktop status
docker desktop restart --timeout 90
```

This is a disruptive recovery command, not a normal health check. Recheck desired
containers afterward. The original project's services do not have the same
automatic restart policy as every common-stack service, so bring them back with
`up legacy-litellm` if needed.

Do not run `docker compose down -v`, volume prune, Clean/Purge Data, or Factory
Reset as a routine fix. They can destroy database data and keys. Back up before
storage repair that could reset Docker's VM disk.

## Validate configuration without starting anything

```sh
docker compose --env-file .env -f infra/compose.yaml config --quiet
docker compose --env-file .env -f infra/litellm/compose.yaml config --quiet
LANGFUSE_BASE_URL= python -m unittest discover -s tests -p 'test_lifecycle.py' -v
LANGFUSE_BASE_URL= python -m unittest discover -s tests -p 'test_setup.py' -v
```

These prove parsing and command construction, not successful image downloads,
runtime health or actual model capability. Full new-PC instructions are also in
[../infra/README.md](../infra/README.md).
