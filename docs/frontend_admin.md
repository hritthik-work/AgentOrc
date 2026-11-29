# Chat frontend and admin interface

## Entry points

| URL | Purpose | Authentication |
| --- | --- | --- |
| `/chat/` | Chainlit chat and thread history | Chainlit login form/session |
| `/admin` | Local agent/connector management | HTTP Basic using the same local account |
| `/docs` | FastAPI interactive endpoint reference | Use Authorize for protected requests |

`main.py` mounts `frontend/chat.py` through `mount_chainlit`. The admin page is
the static `app/api/admin.html` served by `app/api/admin.py`; its requests call
the authenticated admin API. Neither interface is a separate Docker service.
LibreChat is a different optional product at port 3080 with its own account.

```sh
curl -fsS http://127.0.0.1:8000/health
curl -I http://127.0.0.1:8000/chat/
python docs/scripts/dev_check.py auth
```

The chat page being served does not prove login or inference works. A redirect
to login without a session is expected. HTTP Basic admin requests can prompt
again even after successful Chainlit sign-in because they use different auth
transports. See [auth.md](auth.md).

## A browser chat turn

`frontend/chat.py` registers four hooks: password authentication, the SQLite data
layer, thread resume, and message handling. On a message it validates length,
resolves the identity, locks the thread, loads framework history, executes the
orchestrator, saves the turn, and renders the answer with execution information.

The execution block shows mode, status, duration, trace ID and export configuration,
plus agent/protocol/intent and individual steps when available. Sources appear
separately. A `trace_export: configured` label is not a trace-delivery receipt.
Use the Langfuse API helper with the displayed ID to confirm delivery.

The trace and timings are valuable even for an error result: they show whether
the failure happened during routing, invocation, or synthesis. A mock reply's
trace may contain application spans without any real generation. For actual MAF
generation spans while normal chat remains mock, run the `/llm` diagnostic.

## Why admin and chat can both say mock

They share the same cached application runtime. Admin displays
`gateway.settings.mode`; chat displays the returned result's mode. Neither UI
changes mode automatically just because a Docker service becomes available.
Set `.env` deliberately and restart FastAPI. Confirm via:

```sh
python docs/scripts/dev_check.py env
python docs/scripts/dev_check.py services
```

The first reads this terminal's configuration; the second reads the running
server's runtime. A mismatch suggests an old process or environment override.

## Editing records

The admin receives record schemas with `/api/admin/config`. The backend validates
full records with Pydantic, checks IDs, relationships and enable/sync rules, then
writes catalog files atomically. A successful save updates the in-process
snapshot immediately. Manual file edits need a restart.

For managed resources, save disabled → sync with gateway → grant runtime-key
permissions → enable connection → enable agent. Disabling the agent alone does
not deregister a gateway resource. Local removal and remote deregistration are
distinct operations. See [connectors.md](connectors.md) for exact restrictions.

If the admin returns 409, inspect state/dependencies rather than repeatedly
submitting the same change. A 422 means the proposed record does not match the
schema. The backend is the authority even if the browser form permits an input.

## When a new conversation appears to lose context

History is scoped to a signed-in user's thread. A new thread is a new session;
REST chat is stateless. The frontend passes recent history from the current
owned session, not every prior conversation in SQLite. Changing username or DB
path can make older threads unavailable under the new identity/configuration.

Check counts with `python docs/scripts/dev_check.py sqlite`, then use the same
browser identity and resume the existing thread. Do not edit thread ownership
or delete SQLite just to make the UI display a conversation. Attachment methods
are currently placeholders, so persistent text conversation support does not
imply complete file-upload archival support.

## Browser errors versus provider errors

Open the browser's Network panel and reproduce one failing action. Check the
request path, HTTP status and JSON status. If `/api/chat` returns an orchestration
error, use its trace/step data before changing frontend code. If the app health
endpoint does not answer, debug process startup/port binding first.

For a narrower server-only check:

```sh
python docs/scripts/dev_check.py model --record local-chat --message 'Say hello.'
python docs/scripts/dev_check.py llm --message 'Say hello.'
```

These bypass browser rendering and the conversation UI. They do not prove browser
cookies, resume behavior, or the full live routing decision works.

## Tests

```sh
LANGFUSE_BASE_URL= python -m unittest discover -s tests -p 'test_api.py' -v
LANGFUSE_BASE_URL= python -m unittest discover -s tests -p 'test_history.py' -v
```

The API suite checks serving/login and backend behavior. A complete browser
interaction remains a manual check: sign in, send a message, inspect its result,
restart, and resume the same thread. Do not claim these tests are a full browser
automation suite.
