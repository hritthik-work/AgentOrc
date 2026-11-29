# Configuration, aliases and credentials

## Where settings come from

`app/settings.py` defines the project root from its own file location. It loads
the root `.env` with `load_dotenv()` and then reads process environment variables.
Normally an already-exported variable wins over `.env`, including an exported
empty string. The app does not search arbitrary parent projects for its database
or catalog.

`runtime()` and telemetry `configure()` are cached per process. Editing `.env`
does not replace the cached settings. Uvicorn reload watches Python source; do
not depend on it to reload `.env`. Stop/restart FastAPI explicitly after changes.
Docker containers likewise keep their creation-time environment. A Compose
configuration change needs `up -d` to reconcile/recreate containers; `restart`
alone does not apply new environment or mount definitions.

## Settings reference

| Setting | Meaning / current fallback |
| --- | --- |
| `AGENTORC_MODE` | `mock` or `live`; defaults to `mock` |
| `AGENTORC_DB` | Relative to project root, or absolute; defaults to `db/history.sqlite3` |
| `AGENTORC_USERNAME`, `AGENTORC_PASSWORD` | Local chat/admin credentials |
| `CHAINLIT_AUTH_SECRET` | Stable Chainlit session-signing secret |
| `LITELLM_BASE_URL` | OpenAI-compatible API root; defaults to `http://127.0.0.1:4000/v1` |
| `LITELLM_ROUTING_MODEL` | Routing alias; falls back to `LITELLM_MODEL`, then empty |
| `LITELLM_SYNTHESIS_MODEL` | Synthesis alias; falls back to resolved routing alias |
| `LITELLM_VIRTUAL_KEY` | Preferred inference key when nonempty |
| `LITELLM_API_KEY` | Inference fallback; also common Compose gateway master key |
| `LITELLM_MANAGEMENT_KEY` | Separate authorized gateway management key |
| `LITELLM_DB_PASSWORD` | Gateway PostgreSQL password used by Compose |
| `LANGFUSE_BASE_URL` | Host URL for export/API reads; no `/v1` suffix |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | Project API keys; both plus URL are needed for export |
| `OLLAMA_BASE_URL` | Diagnostic/direct-test URL override; default `http://127.0.0.1:11434` |
| `LIBRECHAT_BASE_URL` | Diagnostic reachability override; default `http://127.0.0.1:3080` |
| `AGENTORC_UPSTREAM_*` | Credential references allowed by connector schemas |

`OLLAMA_BASE_URL` does not rewrite the LiteLLM model configuration. To change
the gateway's upstream Ollama address, edit `infra/litellm/config.yaml` too.

## Aliases versus upstream model names

| Layer | Example |
| --- | --- |
| Agent record ID | `local-assistant` |
| Local model connector ID | `local-chat` |
| Gateway alias in that connector | `local-chat` |
| LiteLLM upstream model string | `ollama_chat/qwen2.5:0.5b` |
| Ollama model tag | `qwen2.5:0.5b` |

These strings have different jobs even when some happen to match. The routing
and synthesis aliases are independent of an invoked connector's alias. A
working local-chat invocation does not establish that phi4-mini synthesis works.

```sh
ollama list
python docs/scripts/dev_check.py models
python docs/scripts/dev_check.py model --record local-chat --message 'Say hello.'
python docs/scripts/dev_check.py llm --message 'Say hello.'
```

`models` returns only aliases visible to the inference key, not necessarily
every resource in the gateway's database.

## Setup and first-run secrets

```sh
python -m app.services.setup
python docs/scripts/dev_check.py env
```

`app/services/setup.py` creates `.env` if absent, generates missing credentials,
fills missing URLs/model aliases, creates `db/`, and upgrades the known legacy
database default. It preserves nonempty existing values and custom DB paths.
On Unix it restricts `.env` permissions to the owner. Repeating it should report
no changed settings. It does not pull models, start Docker, validate passwords
against existing database volumes, or create gateway virtual keys.

Fresh setup defaults routing/synthesis to `phi4-mini`, except routing may inherit
an existing `LITELLM_MODEL`. These are editable defaults, not a tested guarantee
of every model's structured-output or tool-call capability.

## Different kinds of secret

Do not swap an application login password, gateway key, PostgreSQL password,
Langfuse API secret, and Langfuse UI password. They authenticate different hops.

Fresh common-stack Langfuse initialization can create a project/user using the
generated settings. Those init variables do not reset an already-existing
project's keys or password. Reuse the actual project keys when pointing at an
existing deployment.

The original and common gateway projects use separate databases. An existing
virtual key may work on one and fail on the other. Changing the port's serving
container does not migrate that key. Recreate the scoped key in the new gateway
or deliberately use an authorized key for that gateway; do not silently copy
private provider credentials into connector JSON files.

## Inspect without revealing secrets

```sh
python docs/scripts/dev_check.py env
git check-ignore .env db/history.sqlite3
```

The developer script prints selected non-secret values and only set/unset for
credentials. Avoid `cat .env`, full `docker inspect`, or unredacted
`docker compose config` in shared logs: they can reveal credentials. Use
`docker compose ... config --quiet` to validate syntax without printing the
resolved environment.
