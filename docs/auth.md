# Authentication and login debugging

## The account model

The PoC has one local identity provider in `app/services/auth.py`. It reads a
username and plaintext local password from process environment. The password
must be nonempty. Successful login returns an `Identity` with `chat` and `admin`
roles. Comparisons use `secrets.compare_digest`.

There is no auth microservice, user-registration API, password-hash database,
SSO, or enterprise role directory in this provider. The `IdentityProvider`
protocol leaves a place to implement a different provider later.
`app/auth.py` remains a compatibility import; make changes in the service module.

| Name | Purpose |
| --- | --- |
| `AGENTORC_USERNAME` | The value to type into the chat username field; usually `admin` |
| `AGENTORC_PASSWORD` | The value to type into the password field |
| `CHAINLIT_AUTH_SECRET` | Signs/verifies Chainlit authentication tokens; not a login password |
| `LITELLM_API_KEY` / `LITELLM_VIRTUAL_KEY` | Application-to-gateway credentials; not chat login |
| `LANGFUSE_INIT_USER_*` | Separate Langfuse UI account initialization |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` | Project-level trace export/read credentials |

Type `admin` if `.env` says `AGENTORC_USERNAME=admin`. Typing the variable name
`AGENTORC_USERNAME` will fail. Quotes used in `.env` syntax are not part of the
parsed password. Setup generates missing credentials and never prints them:

```sh
python -m app.services.setup
python docs/scripts/dev_check.py env
```

Open `.env` locally to retrieve the password. Do not paste it into a bug report
or commit it. Setup does not automatically rotate passwords that already exist.

## Browser chat versus REST/admin authentication

```mermaid
flowchart LR
    A[Chainlit login form] --> C[LocalIdentityProvider.authenticate]
    B[REST HTTP Basic username/password] --> C
    C --> D[Identity with roles]
    D --> E[Chainlit signed session]
    D --> F[chat_identity / admin_identity dependencies]
```

`frontend/chat.py` registers a Chainlit password callback. Chainlit manages its
login cookie/token. The `/chat/` UI redirect to a login page is expected when no
valid session exists. Resumed messages resolve the username again and verify
the `chat` role.

FastAPI REST, admin and diagnostics use HTTP Basic. A Chainlit cookie is not a
replacement for Basic credentials on these endpoints. The same local account
values work, but the authentication transport differs.

```sh
curl -i http://127.0.0.1:8000/api/diagnostics/auth
curl -i -u admin http://127.0.0.1:8000/api/diagnostics/auth
python docs/scripts/dev_check.py auth
```

The first request should return 401. The second prompts for the password. The
third reads the configured values and should return the username and both roles.
`/health` is public and cannot prove login works.

## Interpret failures

| Observation | Likely meaning | Next action |
| --- | --- | --- |
| 401 | Missing or mismatched credentials | Verify parsed username/password and server environment |
| 403 | Authenticated identity lacks the required role | Inspect provider/role changes |
| Login works but admin asks again | Browser endpoint uses HTTP Basic | Enter the same local account in the browser challenge |
| Session invalid after restart | Signing secret changed, token expired, or cookie is stale | Keep the secret stable and sign in again |
| Correct `.env` still fails | Server loaded an older value or exported env overrides the file | Inspect overrides and fully restart FastAPI |
| Connection error rather than HTTP response | Server is not listening / still starting | Check port 8000 before debugging passwords |

The default local provider gives both roles to every successful local login, so
a 403 normally means code was changed or a test is substituting another identity.
An empty password cannot authenticate, even if both input and configuration are
empty, because identity resolution also requires a configured password.

## Check a credential match without printing it

This deliberately tests the provider in a fresh process. It proves local matching,
not which environment an already-running server inherited.

```sh
python - <<'PY'
from app.settings import Settings
from app.services.auth import identity_provider
import os
Settings.load()
identity = identity_provider.authenticate(os.getenv('AGENTORC_USERNAME', 'admin'),
                                          os.getenv('AGENTORC_PASSWORD', ''))
print('local credential match:', bool(identity))
print('roles:', sorted(identity.roles) if identity else [])
PY
```

Check whether your terminal exports an override, without dumping its value:

```sh
python - <<'PY'
import os
for name in ('AGENTORC_USERNAME', 'AGENTORC_PASSWORD', 'CHAINLIT_AUTH_SECRET'):
    print(name, 'exported in this terminal' if name in os.environ else 'not exported')
PY
```

`load_dotenv()` normally does not overwrite exported variables. PyCharm run
configuration environment variables can override the file as well. See
[configuration.md](configuration.md).

## Change credentials deliberately

Edit the local values in `.env`, fully stop FastAPI, and start it again. Keep
`CHAINLIT_AUTH_SECRET` stable unless you intend to invalidate existing sessions.
Changing the username creates a different identity: existing SQLite threads are
owned by the previous identity, not automatically transferred to the new one.

Existing browser sessions are not a full centralized session-revocation system.
Changing the password does not constitute a production-grade global logout
implementation. Do not expose this local Basic/plaintext-env setup publicly as
though it were enterprise authentication.

## Tests and source navigation

```sh
rg -n 'authenticate|resolve|chat_identity|admin_identity' app/services/auth.py frontend/chat.py
LANGFUSE_BASE_URL= python -m unittest discover -s tests -p 'test_api.py' -v
LANGFUSE_BASE_URL= python -m unittest discover -s tests -p 'test_diagnostics.py' -v
```

Tests cover missing/wrong credentials, chat/admin access, a simulated insufficient
role, and Chainlit login. Do not use the test fixture's credentials in `.env`.
