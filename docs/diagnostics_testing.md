# Diagnostics and test commands

## Choose the smallest check that answers the question

Work from configuration to connectivity to authenticated access to real execution.
Do not test a full live orchestrator first when the gateway's health endpoint
cannot respond. A passing unit test is evidence about application behavior with
fixtures/mocks; a real endpoint call is evidence about today's environment.

The reusable script is `docs/scripts/dev_check.py`:

```sh
python docs/scripts/dev_check.py --help
```

It locates `.env` from the repository path, overlays process environment, avoids
printing secrets, and makes authenticated requests. It does not start Docker or
change configuration. `maf-direct`, model checks and tool checks execute real
calls; the other modes inspect state/connectivity. App checks need FastAPI
running. `env`, `sqlite`, `maf-direct`, and `langfuse-trace` do not require
FastAPI; they still need their corresponding local files/services.

## Endpoint reference

All routes below except `/health` require local credentials. `/api/chat` needs
the `chat` role; admin and diagnostics require `admin`. `curl -u admin` prompts
for a password. Replace the username if configured differently.

| Method and path | Purpose | Important limit |
| --- | --- | --- |
| `GET /health` | FastAPI is serving | Not infrastructure readiness |
| `POST /api/chat` | Normal orchestration | Uses configured mock/live mode; stateless |
| `GET /api/admin/config` | Current catalog, sync state and schemas | Does not prove remote access |
| `GET /api/diagnostics/auth` | Current username/roles | Does not test upstream credentials |
| `GET /api/diagnostics/services` | HTTP checks, mode, eligible agents | Includes intentionally stopped optional services as unavailable |
| `GET /api/diagnostics/docker` | Cross-project container inventory and active gateway SQL check | Local Docker names/user/database assumptions |
| `GET /api/diagnostics/models` | Models visible to inference key | Not all management resources or model capability tests |
| `POST /api/diagnostics/llm` | Real MAF routing-alias model call and flush | Does not test routing schema, synthesis alias, or tools |
| `POST /api/diagnostics/models/{id}` | Ordinary Chat Completions through connector alias | Does not create a MAF agent |
| `POST /api/diagnostics/orchestrator` | Real full execution engine | Rejects mock mode with 409 |
| `GET /api/diagnostics/mcp` | Configured local MCP records | Not live gateway server discovery |
| `GET /api/diagnostics/mcp/{id}/tools` | Initialize session and list advertised tools | Disabled connector returns 409; max twenty discovery pages |
| `POST /api/diagnostics/mcp/{id}/invoke` | Explicit tool invocation with schema validation | Executes a real tool; may change upstream state |
| `POST /api/diagnostics/mcp/{id}/agent` | MAF model-driven MCP tool loop | Text reply alone does not prove invocation |
| `GET /api/diagnostics/langfuse` | Project API authentication | Does not export or look up a trace |

Prompt bodies are `{"message":"your test"}`. Empty `{}` uses the diagnostic
default prompt. Tool invocation bodies are `{"tool":"exact_name","arguments":{}}`.
Normal `/api/chat` requires a nonempty message. Payload length limit is 16,000
characters. Unknown connector IDs return 404.

## Read status inside the JSON

Diagnostic `probe()` catches provider exceptions, reports their class, and
deliberately omits raw provider messages. A diagnostic can return HTTP 200 with:

```json
{"status":"error","error_type":"ReadTimeout","duration_ms":10000}
```

That is a failed check. Success has `status: ok` and a `data` payload. The
orchestrator endpoint returns an orchestration `Result`, not this probe wrapper.
It can return an error result without the normal `/api/chat` 502 mapping.
`/api/chat` maps `error` to 502 and `misconfigured` to 503; clarify/unavailable
can still be HTTP 200. Always inspect both transport status and JSON status.

The script returns nonzero for HTTP failures and top-level
`error`/`misconfigured`/`not_found`. `services` contains individual checks, so
inspect each one rather than treating its process exit code as aggregate health.
An orchestrator `clarify` or `unavailable` also needs interpretation even when
the script exits zero.

## Fast smoke checks

```sh
curl --max-time 5 -fsS http://127.0.0.1:8000/health
python docs/scripts/dev_check.py env
python docs/scripts/dev_check.py sqlite
python docs/scripts/dev_check.py auth
python docs/scripts/dev_check.py services --timeout 25
python docs/scripts/dev_check.py docker --timeout 25
python docs/scripts/dev_check.py models
```

If the container names differ from the built-in PostgreSQL discovery assumptions,
inspect them directly. A successful local SQL query and gateway readiness are
different checks. No inference or tool is invoked by this sequence.

## Inference and trace check

```sh
python docs/scripts/dev_check.py model --record local-chat --message 'Say hello.'
python docs/scripts/dev_check.py llm --message 'Confirm this telemetry check.'
python docs/scripts/dev_check.py langfuse-trace \
  --trace-id REPLACE_WITH_RETURNED_TRACE_ID --wait-seconds 30
```

The live MAF result includes `trace_id` and `trace_export`. Configured means an
exporter exists. Only a matching observation lookup confirms receipt. The
Langfuse v4 script uses `/api/public/v2/observations`, a bounded UTC time range,
and up to the first 100 rows. `has_more` indicates additional pages; this helper
is a smoke check, not a complete trace archival/export utility.

To isolate the framework/model from LiteLLM:

```sh
python docs/scripts/dev_check.py maf-direct --model qwen2.5:0.5b
```

This prints a clearly labeled direct route and uses the application's actual MAF
and OTLP configuration. It does not change the application gateway settings.
The script's own client timeout cannot extend server-side probe/execution limits.

## Full live orchestration and tool checks

After configuring `AGENTORC_MODE=live` and restarting FastAPI:

```sh
python docs/scripts/dev_check.py orchestrator --message 'Please answer a general question: what is an API?'
```

For an already configured MCP connector:

```sh
python docs/scripts/dev_check.py mcp
python docs/scripts/dev_check.py mcp-tools --record mcp_server_1
python docs/scripts/dev_check.py mcp-invoke --record mcp_server_1 \
  --tool REPLACE_WITH_ADVERTISED_NAME --arguments '{"query":"onboarding"}'
python docs/scripts/dev_check.py mcp-agent --record mcp_server_1 \
  --message 'Use the search tool to find the onboarding guide.'
```

These are examples, not assertions that Sinequa is configured. Use actual tool
names and schemas. Tool calls may have side effects. See [connectors.md](connectors.md)
for the staged verification and managed-registration workflow.

## Automated tests without exporting to local Langfuse

```sh
LANGFUSE_BASE_URL= python -m unittest discover -s tests -v
```

The empty exported value overrides `.env` so the suite does not contact a local
trace collector. Provider/model/MCP calls are mocked where appropriate. Existing
test files and responsibility:

| Test file | Main coverage |
| --- | --- |
| `test_api.py` | Auth, mock chat, admin persistence and registration lifecycle |
| `test_orchestration.py` | Routing eligibility, fixture paths, synthesis/failure behavior, configured MCP validation |
| `test_history.py` | Restarted session persistence and thread ownership |
| `test_setup.py` | Idempotent setup, new DB/legacy copy, optional-dependency startup failure handling |
| `test_lifecycle.py` | Select correct Compose project and service groups |
| `test_diagnostics.py` | Authenticated probe behavior, mock guard, sanitized errors |

At the end of the recovery session 16 tests passed. Future counts can change.
Warnings from expected simulated orchestration failures are not automatically
test failures: read the final unittest result. Do not present this suite as
proof of a real remote gateway, actual MCP permissions, or a running Docker VM.

## Syntax and configuration checks

The developer helper also has its own offline tests. They use an HTTP mock
transport, so they cannot invoke a model/tool or send traces:

```sh
python -m unittest discover -s docs/scripts -p 'test_dev_check.py' -v
```

They check read-only missing-database behavior, authenticated model payloads,
rejection of non-object tool arguments, and bounded Langfuse v2 lookup parameters.

```sh
python -m py_compile docs/scripts/dev_check.py
docker compose --env-file .env -f infra/compose.yaml config --quiet
docker compose --env-file .env -f infra/litellm/compose.yaml config --quiet
git diff --check
```

Use `config --quiet`: expanded Compose output can contain secrets. The developer
script reports HTTP failure classes/status codes without echoing provider error
bodies. For deeper errors, inspect server logs privately and redact before sharing.
