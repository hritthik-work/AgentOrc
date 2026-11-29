# SQLite chat history, ownership and backups

## What is stored where

`app/persistence/history.py` is a Chainlit data layer backed by SQLite. It also
serializes Microsoft Agent Framework conversation sessions. The default file is
`db/history.sqlite3`, resolved relative to the repository root. Set
`AGENTORC_DB` to use another relative or absolute path.

| Table | Stored information |
| --- | --- |
| `users` | Local user identifier, internal ID, creation time |
| `threads` | Thread owner, display data, metadata/tags, serialized MAF session |
| `steps` | Chainlit UI step JSON for a thread |
| `feedback` | Feedback linked to stored steps |
| `registrations` | Managed connector remote IDs and local synchronization state |

SQLite does not store the local login password. That comes from environment.
Langfuse, LiteLLM and LibreChat have separate databases/volumes. Backing up this
SQLite file does not back up those services.

## First startup and migration

`History.__init__()` creates missing parent directories, opens SQLite, enables
WAL journaling, and creates tables/indexes with `IF NOT EXISTS`. You do not need
to create an empty file or manually import a schema on a new PC.

When runtime uses the new default path and the destination does not exist,
`prepare_database()` checks `.agentorc/history.sqlite3`. If it exists, SQLite's
backup API copies it, including committed WAL data. The source stays intact and
an existing destination is never overwritten. Custom DB paths are not silently
migrated. Setup upgrades only the known old default setting to the new default.

During the debugging session, two existing threads were copied successfully.
That is a historical observation, not the expected thread count on a new machine.

Stop the old app before migration so it cannot keep writing the old source after
the copy. Schema creation is idempotent, but it is not a general versioned schema
migration system: a future column change needs an explicit migration strategy.

## Inspect safely

```sh
python docs/scripts/dev_check.py sqlite
```

This opens the configured existing database in read-only mode, runs
`PRAGMA integrity_check`, and prints table counts. It does not create a missing
database. Expected integrity result is `ok`. Counts can be zero on first use.

For direct inspection of the default path when the sqlite3 CLI is installed:

```sh
sqlite3 -readonly db/history.sqlite3 '.tables'
sqlite3 -readonly db/history.sqlite3 'PRAGMA journal_mode;'
sqlite3 -readonly db/history.sqlite3 'SELECT COUNT(*) FROM threads;'
sqlite3 -readonly db/history.sqlite3 'SELECT collection,id,state FROM registrations;'
```

These avoid printing message bodies. Thread/session JSON can contain user
prompts and replies: do not dump it into shared debugging logs without review.

## How a chat turn is saved

Chainlit resolves the signed-in identity, acquires a per-thread asyncio lock,
updates the thread ownership record, and loads that owner's `AgentSession`.
The history provider reconstructs the framework messages from serialized session
state. Orchestration receives recent messages and produces a result. The frontend
saves the user/assistant turn and writes the updated session back to `threads`.
Chainlit UI steps are stored separately via data-layer callbacks.

On resume, the frontend checks that the persisted user owns the thread. Session
loading and saving reject a mismatched owner. Changing `AGENTORC_USERNAME` does
not automatically transfer old threads to the new identifier. The application
does not expose a general multi-user admin ownership-migration interface.

REST `/api/chat` is stateless and does not use these Chainlit thread/session
save calls. A successful REST request therefore does not imply the thread count
will increase. To test persistence end to end, use the browser chat UI, send a
message, restart the application, and resume that thread under the same identity.

## Backup without losing WAL data

SQLite WAL mode can leave committed changes in `history.sqlite3-wal`. Copying
only the main file while the app writes is not a reliable live backup. Prefer
SQLite's backup API. This example creates a uniquely named backup and leaves
the source unchanged:

```sh
python - <<'PY'
from contextlib import closing
from datetime import datetime, UTC
from pathlib import Path
import os
import sqlite3
from dotenv import dotenv_values

root = Path.cwd()
values = {**dotenv_values(root / '.env'), **os.environ}
source = root / values.get('AGENTORC_DB', 'db/history.sqlite3')
if not source.is_file():
    raise SystemExit('Source database does not exist')
destination = root / 'db' / ('history-backup-' + datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ') + '.sqlite3')
destination.parent.mkdir(exist_ok=True)
if destination.exists():
    raise SystemExit('Refusing to overwrite an existing backup')
with closing(sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True)) as src:
    with closing(sqlite3.connect(destination)) as dst:
        src.backup(dst)
        check = dst.execute('PRAGMA integrity_check').fetchone()[0]
print('Backup:', destination)
print('Integrity:', check)
PY
```

To restore, stop all application workers first, retain the current DB and its
sidecar files as a recovery copy, then restore into a clean destination or point
`AGENTORC_DB` at the verified backup. Do not overwrite the live main file while
its old WAL/SHM files remain active. Keep `.env`'s stable identity/signing secret
when you want the same user history and browser sign-in behavior.

## Common failures

| Symptom | Check |
| --- | --- |
| `unable to open database file` | Path, parent permissions, disk space, exported `AGENTORC_DB` override |
| `database is locked` | Other workers/processes, long transactions, two app instances |
| Missing old chats after rename | Correct DB path and username; confirm legacy copy happened once |
| Missing REST history | REST endpoint is intentionally stateless |
| Correct counts but resume fails | Thread ownership and serialized session validity |
| Managed agent disappears from eligible list | Check `registrations` after backup/restore and remote sync state |

WAL mode helps normal local access but does not make SQLite a distributed
database. Locks here are in-process. One worker is the intended local PoC setup.
Element/attachment data-layer methods are currently stubs; do not assume this is
a complete binary attachment archive.

## Tests

```sh
LANGFUSE_BASE_URL= python -m unittest discover -s tests -p 'test_history.py' -v
LANGFUSE_BASE_URL= python -m unittest discover -s tests -p 'test_setup.py' -v
```

History tests prove persisted framework messages survive reconstruction and a
different owner cannot load/replace another user's thread. Setup tests verify
new DB initialization, legacy copy preservation and no overwrite of an existing
destination. These use temporary databases, not your development history.
