# AgentOrc developer guides

These guides describe the code in this repository and the debugging session that
led to the current local setup. They explain what each check proves, what it
does not prove, and the next place to look. Commands assume the repository root
and the Python 3.13 virtual environment:

```sh
source .venv-chat/bin/activate
python --version
```

| Guide | Start here when… |
| --- | --- |
| [maf_langfuse_debug.md](maf_langfuse_debug.md) | You want the incident history, commands, decisions, and real trace verification |
| [orch_agent.md](orch_agent.md) | You need to understand routing, MAF, dispatch, synthesis, or mock/live behavior |
| [auth.md](auth.md) | Login fails, REST returns 401/403, or credentials are confusing |
| [infra_setup.md](infra_setup.md) | Starting on a new PC, selecting Docker stacks, or diagnosing resource pressure |
| [connectors.md](connectors.md) | Adding models/MCP agents or debugging discovery, registration and tools |
| [chat_history.md](chat_history.md) | SQLite, migration, ownership, backups, and session resume |
| [diagnostics_testing.md](diagnostics_testing.md) | Endpoint reference, repeatable checks, and automated tests |
| [configuration.md](configuration.md) | Environment precedence, model aliases, keys, and restart behavior |
| [frontend_admin.md](frontend_admin.md) | Chainlit chat, browser login, admin edits and displayed execution details |

## Quick health sequence

```sh
python docs/scripts/dev_check.py env
python docs/scripts/dev_check.py sqlite
python docs/scripts/dev_check.py auth
python docs/scripts/dev_check.py services
python docs/scripts/dev_check.py docker
python docs/scripts/dev_check.py models
```

These commands inspect configuration or connectivity. They do not start or stop
containers. `sqlite` opens the existing database read-only and does not create it.
The script reads credentials from `.env` and process environment without printing
them. Model and tool check commands execute real requests; use them deliberately.
`services` reports separate component statuses: its exit code alone is not an
aggregate readiness verdict.

For a real MAF call and trace:

```sh
python docs/scripts/dev_check.py llm --message 'Confirm this telemetry test.'
python docs/scripts/dev_check.py langfuse-trace --trace-id REPLACE_WITH_RETURNED_TRACE_ID
```

`REPLACE_WITH_RETURNED_TRACE_ID` is a placeholder. Copy the 32-character ID from
the first command. Seeing a model reply proves inference; seeing matching
observations in Langfuse proves trace receipt. Neither proves enterprise MCP tools
work or that normal chat is in live mode.

## Current development arrangement

The last verified session used the original `litellm` Docker project and the
common `agentorc` project's Langfuse services. LibreChat and the common project's
duplicate gateway/database were stopped. This preserves the original gateway's
virtual key and database. This is a session snapshot, not a promise about future
container status. Run the checks again after changing machines or restarting.

At the end of that recorded recovery, the app was left in mock mode. A later
read-only check while writing these guides found `.env` set to `live`; that is
not proof that a previously started server has reloaded it. Check the running
app's `/api/diagnostics/services` result. `/api/diagnostics/llm` makes a real MAF call in either mode.
Do not use `up all` as a routine command on the 8 GB development Mac.

The guides contain no `.env` secret values. Old trace IDs are non-secret incident
references; they are not credentials. Prompts and tool results may contain private
data, so inspect diagnostic output before sharing it.
