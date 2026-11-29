# How the orchestrator works

## What is actually running

`main.py` creates one FastAPI app, mounts Chainlit at `/chat`, and registers REST,
admin, and diagnostic routes. Its startup calls the cached `runtime()` factory.
There is no separate MAF server or authentication container.

`app/runtime.py` loads settings, validates the connector catalog, constructs the
gateway, prepares SQLite, configures telemetry, and constructs `Orchestrator`.
`Runtime.registry` is still the attribute name for the renamed `ConnectorCatalog`.
`app/orchestration/registry.py` remains a compatibility import.

```mermaid
flowchart TD
    A[Chainlit message or REST request] --> B[Context: identity, query, optional history]
    B --> C[Eligible agents from connector catalog]
    C --> D[Route: choose one agent, clarify, or unavailable]
    D --> E[Validate selected agent]
    E --> F[Dispatch model connector or configured MCP tool]
    F --> G[Synthesize answer and attach validated sources]
    G --> H[Result with status, steps, timings and trace ID]
```

The orchestration is explicit Python control flow. MAF agents perform the live
routing, argument generation, and synthesis model calls; the application owns
eligibility, validation, dispatch and error handling. This is not a generic
autonomous multi-agent conversation that can select any arbitrary resource.

## Important files

| File | Responsibility |
| --- | --- |
| `app/orchestration/service.py` | Context, decision/result schemas and full execution sequence |
| `app/orchestration/gateway.py` | MAF model calls, gateway HTTP calls, MCP sessions, registration |
| `app/orchestration/catalog.py` | Pydantic record schemas and validated on-disk catalog |
| `connectors/agents/catalog.yaml` | Agent descriptions, enabled flags, connection and tool selection |
| `app/api/routes.py` | Authenticated, stateless REST chat |
| `frontend/chat.py` | Authenticated chat UI, history and resume |
| `app/settings.py` | Mock/live and gateway/model/key settings |

## Eligibility comes before routing

An agent must be enabled and its connection must exist and be enabled. A live
managed connection must also have registration state `registered` in SQLite.
Disabled agents are not candidates. A stored agent record is not proof that the
remote agent exists or can be called.

As last verified, only `local-assistant` was enabled. HR and enterprise-search
entries were examples with disabled agents. The Sinequa connection's presence
alone did not mean an actual server/tool had been verified.

Read the current files without creating runtime resources:

```sh
python - <<'PY'
from app.settings import ROOT
from app.orchestration.catalog import ConnectorCatalog
catalog = ConnectorCatalog(ROOT)
for key, records in catalog.snapshot.items():
    print(key, [(r.id, getattr(r, 'enabled', False)) for r in records.values()])
PY
```

The running app's view, including eligible agents, is available through:

```sh
python docs/scripts/dev_check.py services
curl -fsS -u admin http://127.0.0.1:8000/api/admin/config
```

Curl prompts for the local password. Replace `admin` if you changed the username.
The developer script reads the configured credentials automatically.

## Mock routing

`AGENTORC_MODE=mock` selects fixture behavior. The router compares words in user
requests with each eligible agent's capability words. It can consider recent
user history when the current message has no unique match. A unique highest
positive score selects an agent; otherwise the result asks for clarification.

The invocation uses `mock_reply` and `mock_sources`. Synthesis prefixes the
fixture text with `Simulated reply.` There is no inference or real MCP execution.
Mock mode can still emit application tracing spans. Those spans do not prove a
model was called.

With only the local fixture enabled, use its capability vocabulary:

```sh
curl -fsS -u admin http://127.0.0.1:8000/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"general conversation"}'
```

A casual `hello` may return `clarify` in mock mode. That can be correct fixture
behavior, not a failed model. Do not enable fictional enterprise agents just to
make this fixture match your wording.

## Live routing and synthesis

`Gateway.complete()` creates an `OpenAIChatCompletionClient` pointing at
`LITELLM_BASE_URL`, constructs a MAF `Agent`, calls `Agent.run`, and closes the
client. Routing uses `LITELLM_ROUTING_MODEL`; synthesis uses
`LITELLM_SYNTHESIS_MODEL`.

Routing asks the model to produce a `Decision`:

```json
{
  "intent": "general",
  "action": "invoke_agent",
  "agent_id": "local-assistant",
  "reason": "The request is a general question."
}
```

The model can instead choose `clarify` or `unavailable` with `agent_id: null`.
The application validates that an invoked ID is in the eligible set. A model
cannot enable an agent or bypass the catalog by inventing an ID.

For a `chat_completions` connector, invocation is an ordinary HTTP POST through
LiteLLM using that connector's alias. It is not another MAF `Agent.run` call.
The master then uses MAF for synthesis from the returned reference text.

For MCP orchestration, the application initializes a gateway MCP session, finds
the agent's exact configured tool, asks MAF to generate JSON arguments, validates
them against the tool's JSON Schema, and explicitly calls the tool with the SDK.
It then synthesizes the result. The separate `/mcp/{id}/agent` diagnostic lets
MAF's own tool-call loop connect and choose tool calls; that diagnostic does not
replace the normal orchestrator's configured-tool dispatch.

Sources are extracted and validated as HTTP URLs, then attached separately.
Synthesis is instructed to treat references as data. This is a local PoC control,
not a complete production authorization or prompt-injection defense.

## Safely move from mock to live

First prove the simpler layers:

```sh
python docs/scripts/dev_check.py auth
python docs/scripts/dev_check.py models
python docs/scripts/dev_check.py model --record local-chat --message 'Say hello.'
python docs/scripts/dev_check.py llm --message 'Say hello.'
```

The model connector check tests ordinary gateway inference. The `llm` check
tests a real MAF call using the routing alias, even while normal chat is mock.
Neither check proves the model supports the structured routing schema.

In `.env`, set the following names to real configured aliases, then stop and
restart FastAPI:

```dotenv
AGENTORC_MODE=live
LITELLM_ROUTING_MODEL=phi4-mini
LITELLM_SYNTHESIS_MODEL=phi4-mini
```

These are example aliases, not a guarantee of structured-output support in every
Ollama/model version. Confirm the alias exists and can satisfy the decision
schema. Do not change the enabled connector's alias unless the gateway has it.

```sh
python docs/scripts/dev_check.py orchestrator --message 'Please answer a general question: what is an API?'
```

If this returns 409, the server still sees mock mode. Inspect process environment
overrides and restart. The diagnostic runs the same execution engine as REST
chat; ordinary `/api/chat` additionally maps error/misconfigured results to HTTP
502/503.

## Results and error handling

| Result | Meaning / next check |
| --- | --- |
| `ok` | Routing, invocation and synthesis completed |
| `clarify` | Request was ambiguous or did not match a mock fixture |
| `unavailable` | No eligible agent, or selected agent was unavailable |
| `misconfigured` | Live inference key or routing alias is missing |
| `error` | A stage failed; inspect step statuses, trace and provider logs |

Trace steps are named `registry.eligible`, `master_agent.route`,
`routing.validate`, `external_agent.invoke`, and `master_agent.synthesize`.
The execution has an overall 90-second timeout. Generic error replies avoid
returning provider exception strings that may contain private information.
An error does not fall back to a simulated successful live reply.

If route fails, inspect the routing alias and JSON Schema support. If invocation
fails, test the selected model or MCP connector directly. If synthesis fails,
test its alias separately through the gateway. The current `/llm` diagnostic
targets routing, not the independently configured synthesis alias.

## History and concurrency

Chainlit loads an owned thread's `AgentSession`, retrieves recent framework
messages, and passes them in `Context`. It saves the new turn afterward. The
orchestrator uses at most the last twelve history messages for model messages.
REST chat constructs an empty-history context and is stateless.

Per-thread locks and admin configuration locks are in-process. Run one worker
for this PoC; these locks do not coordinate multiple independent processes.

## Tests

```sh
LANGFUSE_BASE_URL= python -m unittest discover -s tests -p 'test_orchestration.py' -v
LANGFUSE_BASE_URL= python -m unittest discover -s tests -p 'test_api.py' -v
```

Tests exercise disabled/unknown agents, mock dispatch, live synthesis with a
mocked gateway, provider failures, source validation and configured MCP argument
validation. They do not establish a live enterprise integration. See
[connectors.md](connectors.md) for that check sequence.
