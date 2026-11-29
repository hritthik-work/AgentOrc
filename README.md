# AgentOrc

AgentOrc is a local AI chatbot with a Chainlit web interface and a FastAPI JSON API. Microsoft Agent Framework manages chat sessions and sends requests to a local LiteLLM proxy. LiteLLM routes requests to Ollama models running on the Mac.

## Requirements

- macOS on Apple Silicon, with [Ollama](https://ollama.com/download) and [Docker Desktop](https://www.docker.com/products/docker-desktop/) installed and running.
- Python 3.13. Chainlit supports Python through 3.13, and the existing `.venv` may point to Python 3.14.
- The Ollama models `qwen2.5:0.5b` and `phi4-mini:latest`.

## First-time setup

Open a terminal at the project root. Start Ollama and Docker Desktop, then check that the model tags are available:

```sh
ollama list
```

If needed, download the models:

```sh
ollama pull qwen2.5:0.5b
ollama pull phi4-mini
```

Create and activate a Python 3.13 environment, then install the application dependencies:

```sh
python3.13 -m venv .venv-chat
source .venv-chat/bin/activate
python -m pip install -r requirements.txt
```

Create the project `.env` from the example if it does not already exist. The `-n` option preserves an existing local configuration:

```sh
cp -n .env.example .env
```

Generate a local key for LiteLLM and a password for its PostgreSQL database. Put both values in the root `.env` file. Prefix the key with `sk-`, then set the model name to `local-chat`:

```sh
printf 'LITELLM_API_KEY=sk-%s\nLITELLM_DB_PASSWORD=%s\n' "$(openssl rand -hex 32)" "$(openssl rand -hex 24)"
```

The root `.env` must contain these settings:

```dotenv
LITELLM_BASE_URL=http://127.0.0.1:4000/v1
LITELLM_API_KEY=sk-your-generated-key
LITELLM_DB_PASSWORD=your-generated-database-password
LITELLM_MODEL=local-chat
```

Keep the generated values private. `.env` is excluded from Git. LiteLLM's Compose service reads the API key as its master key and connects to the PostgreSQL service configured in `litellm/compose.yaml`.

## Start the application

Make sure Ollama and Docker Desktop are running. From the project root, start LiteLLM and PostgreSQL:

```sh
docker compose --env-file .env -f litellm/compose.yaml up -d
```

If the `docker` command is not on your shell's `PATH`, add Docker Desktop's command-line tools first:

```sh
export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
```

Confirm that both containers are running and LiteLLM is healthy:

```sh
docker compose --env-file .env -f litellm/compose.yaml ps
curl -fsS http://127.0.0.1:4000/health/liveliness
```

Activate the Python environment in this terminal if needed, then run FastAPI and the mounted Chainlit app:

```sh
source .venv-chat/bin/activate
python -m uvicorn main:app --reload
```

Open the chat at [http://127.0.0.1:8000/chat/](http://127.0.0.1:8000/chat/). The API docs are at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs). Chainlit keeps conversation context during a chat session. Each REST request starts a new conversation.

## Select a model

LiteLLM exposes two model aliases:

| Alias | Ollama model | Use |
| --- | --- | --- |
| `local-chat` | `qwen2.5:0.5b` | Default, lightweight model |
| `phi4-mini` | `phi4-mini:latest` | Alternate model |

To switch models, change `LITELLM_MODEL` in `.env` to `phi4-mini`, then restart FastAPI so it reloads the configuration. Set it back to `local-chat` to use Qwen.

## Use the JSON API

The liveness endpoint does not contact the model:

```sh
curl -fsS http://127.0.0.1:8000/health
```

Send a chat message to the API:

```sh
curl -fsS http://127.0.0.1:8000/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"Hello!"}'
```

The response has the form `{"reply":"..."}`. Requests with a missing or blank message return HTTP 422. Missing LiteLLM configuration returns HTTP 503, and model provider errors return HTTP 502.

## Check LiteLLM directly

The proxy requires its API key. To request a model directly, load the key from `.env` in your current shell and submit a chat completion:

```sh
set -a
source .env
set +a
curl -fsS http://127.0.0.1:4000/v1/chat/completions \
  -H "Authorization: Bearer $LITELLM_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"model":"local-chat","messages":[{"role":"user","content":"Say hello."}],"max_tokens":32}'
```

Use `phi4-mini` as the `model` value to test the alternate model. An unauthenticated request to `/v1/models` should be rejected.

## Stop services

Stop FastAPI with `Ctrl+C` in its terminal. Stop LiteLLM and PostgreSQL from the project root:

```sh
docker compose --env-file .env -f litellm/compose.yaml down
```

This stops the containers and retains the PostgreSQL volume. To also delete LiteLLM's local database and its stored data, run `docker compose --env-file .env -f litellm/compose.yaml down -v`.

## Troubleshooting

- **Docker command not found:** run the `export PATH=...` command above and check that Docker Desktop is open.
- **LiteLLM cannot connect to Ollama:** confirm `ollama list` works and Ollama is running on the Mac. The container reaches Ollama at `http://host.docker.internal:11434`, as set in `litellm/config.yaml`.
- **Missing model:** check the exact tag shown by `ollama list`. Pull any missing tag with `ollama pull <model>`.
- **401 from LiteLLM:** ensure the same `LITELLM_API_KEY` is in `.env` when starting Compose and running AgentOrc. Recreate the LiteLLM container after changing the key with `docker compose --env-file .env -f litellm/compose.yaml up -d --force-recreate`.
- **See proxy logs:** run `docker compose --env-file .env -f litellm/compose.yaml logs --tail=100 litellm`.
- **Port already in use:** LiteLLM uses port 4000 and AgentOrc uses port 8000. Stop the existing process using the port or adjust the relevant port mapping.

## Project layout

```text
app/
  api/            FastAPI health and chat endpoints
  services/       Microsoft Agent Framework and LiteLLM client
frontend/         Chainlit chat callbacks
litellm/
  compose.yaml    LiteLLM and PostgreSQL containers
  config.yaml     Model aliases and Ollama endpoints
main.py           FastAPI application and Chainlit mount
requirements.txt  Python dependencies
```
