import asyncio
import json
import logging
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4
from weakref import WeakValueDictionary

from agent_framework import AgentSession, InMemoryHistoryProvider, Message
from chainlit.data.base import BaseDataLayer
from chainlit.data.utils import queue_until_user_message
from chainlit.types import PageInfo, PaginatedResponse
from chainlit.user import PersistedUser


def now():
    return datetime.now(UTC).isoformat()


def prepare_database(path: Path, legacy: Path | None = None):
    """Copy legacy history with SQLite's WAL-aware backup; retain the source."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() and legacy and legacy.is_file() and legacy.resolve() != path.resolve():
        with closing(sqlite3.connect(legacy)) as source, closing(sqlite3.connect(path)) as target:
            with target:
                source.backup(target)
        logging.getLogger("uvicorn.error").info("SQLite history copied from %s to %s; source retained", legacy, path)


class History(BaseDataLayer):
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.history_provider = InMemoryHistoryProvider()
        self.locks = WeakValueDictionary()
        with self.connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY, identifier TEXT UNIQUE NOT NULL, created TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS threads (
                    id TEXT PRIMARY KEY, owner TEXT REFERENCES users(id), created TEXT NOT NULL,
                    name TEXT, metadata TEXT, tags TEXT, session TEXT
                );
                CREATE TABLE IF NOT EXISTS steps (
                    id TEXT PRIMARY KEY, thread TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
                    body TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS steps_thread ON steps(thread);
                CREATE TABLE IF NOT EXISTS feedback (
                    id TEXT PRIMARY KEY, step TEXT UNIQUE REFERENCES steps(id) ON DELETE CASCADE,
                    body TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS registrations (
                    collection TEXT NOT NULL, id TEXT NOT NULL, resource_id TEXT, state TEXT NOT NULL,
                    PRIMARY KEY (collection, id)
                );
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def thread_lock(self, thread_id):
        lock = self.locks.get(thread_id)
        if lock is None:
            lock = self.locks[thread_id] = asyncio.Lock()
        return lock

    async def get_user(self, identifier):
        with self.connect() as db:
            row = db.execute("SELECT * FROM users WHERE identifier=?", (identifier,)).fetchone()
        if row:
            return PersistedUser(id=row["id"], identifier=row["identifier"], createdAt=row["created"])

    async def create_user(self, user):
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO users VALUES (?, ?, ?)", (str(uuid4()), user.identifier, now()))
        return await self.get_user(user.identifier)

    async def update_thread(self, thread_id, name=None, user_id=None, metadata=None, tags=None):
        with self.connect() as db:
            db.execute(
                """INSERT INTO threads (id, owner, created, name, metadata, tags) VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET owner=COALESCE(threads.owner, excluded.owner),
                   name=COALESCE(excluded.name, threads.name), metadata=COALESCE(excluded.metadata, threads.metadata),
                   tags=COALESCE(excluded.tags, threads.tags)
                   WHERE excluded.owner IS NULL OR threads.owner IS NULL OR threads.owner=excluded.owner""",
                (thread_id, user_id, now(), name, json.dumps(metadata) if metadata is not None else None,
                 json.dumps(tags) if tags is not None else None),
            )

    def thread_dict(self, db, row, *, include_steps=True):
        steps = []
        if include_steps:
            for step in db.execute(
                "SELECT steps.body, feedback.body AS feedback FROM steps LEFT JOIN feedback ON feedback.step=steps.id "
                "WHERE steps.thread=? ORDER BY steps.rowid", (row["id"],),
            ):
                item = json.loads(step["body"])
                if step["feedback"]:
                    item["feedback"] = json.loads(step["feedback"])
                steps.append(item)
        return {
            "id": row["id"], "createdAt": row["created"], "name": row["name"],
            "userId": row["owner"], "userIdentifier": row["identifier"], "steps": steps, "elements": [],
            "metadata": json.loads(row["metadata"] or "{}"), "tags": json.loads(row["tags"] or "[]"),
        }

    async def get_thread(self, thread_id):
        with self.connect() as db:
            row = db.execute(
                "SELECT threads.*, users.identifier FROM threads JOIN users ON users.id=threads.owner WHERE threads.id=?",
                (thread_id,),
            ).fetchone()
            return self.thread_dict(db, row) if row else None

    async def get_thread_author(self, thread_id):
        thread = await self.get_thread(thread_id)
        return thread["userIdentifier"] if thread else ""

    async def list_threads(self, pagination, filters):
        with self.connect() as db:
            rows = db.execute(
                "SELECT threads.*, users.identifier FROM threads JOIN users ON users.id=threads.owner "
                "WHERE threads.owner=? ORDER BY threads.created DESC, threads.id DESC", (filters.userId,),
            ).fetchall()
            threads = []
            for row in rows:
                thread = self.thread_dict(db, row)
                if filters.search and filters.search.casefold() not in " ".join(
                    [thread["name"] or ""] + [step.get("output") or "" for step in thread["steps"]]
                ).casefold():
                    continue
                if filters.feedback is not None and not any(
                    (step.get("feedback") or {}).get("value") == filters.feedback for step in thread["steps"]
                ):
                    continue
                threads.append(thread)
        start = 0
        if pagination.cursor:
            start = next((i + 1 for i, item in enumerate(threads) if item["id"] == pagination.cursor), len(threads))
        end = start + min(max(pagination.first, 1), 100)
        page = threads[start:end]
        return PaginatedResponse(
            PageInfo(end < len(threads), page[0]["id"] if page else None, page[-1]["id"] if page else None), page,
        )

    async def delete_thread(self, thread_id):
        async with self.thread_lock(thread_id):
            with self.connect() as db:
                db.execute("DELETE FROM threads WHERE id=?", (thread_id,))

    @queue_until_user_message()
    async def create_step(self, step_dict):
        with self.connect() as db:
            thread_id = step_dict["threadId"]
            db.execute("INSERT OR IGNORE INTO threads (id, created) VALUES (?, ?)", (thread_id, now()))
            db.execute(
                "INSERT INTO steps VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET body=excluded.body "
                "WHERE steps.thread=excluded.thread",
                (step_dict["id"], thread_id, json.dumps(step_dict)),
            )

    @queue_until_user_message()
    async def update_step(self, step_dict):
        return await self.create_step(step_dict)

    @queue_until_user_message()
    async def delete_step(self, step_id):
        with self.connect() as db:
            db.execute("DELETE FROM steps WHERE id=?", (step_id,))

    async def upsert_feedback(self, feedback):
        item = asdict(feedback)
        with self.connect() as db:
            row = db.execute("SELECT id FROM feedback WHERE step=?", (item["forId"],)).fetchone()
            item["id"] = row["id"] if row else item["id"] or str(uuid4())
            db.execute(
                "INSERT INTO feedback VALUES (?, ?, ?) ON CONFLICT(step) DO UPDATE SET body=excluded.body",
                (item["id"], item["forId"], json.dumps(item)),
            )
        return item["id"]

    async def delete_feedback(self, feedback_id):
        with self.connect() as db:
            return bool(db.execute("DELETE FROM feedback WHERE id=?", (feedback_id,)).rowcount)

    async def get_favorite_steps(self, user_id):
        with self.connect() as db:
            rows = db.execute(
                "SELECT steps.body FROM steps JOIN threads ON threads.id=steps.thread WHERE threads.owner=?", (user_id,),
            ).fetchall()
        steps = [json.loads(row["body"]) for row in rows]
        return [step for step in steps if (step.get("metadata") or {}).get("favorite")]

    async def create_element(self, element):
        return None

    async def get_element(self, thread_id, element_id):
        return None

    async def delete_element(self, element_id, thread_id=None):
        return None

    async def build_debug_url(self):
        return ""

    async def close(self):
        pass

    def load_session(self, thread_id, user_id):
        with self.connect() as db:
            row = db.execute("SELECT session FROM threads WHERE id=? AND owner=?", (thread_id, user_id)).fetchone()
        if row is None:
            raise PermissionError("Thread access denied")
        return AgentSession.from_dict(json.loads(row["session"])) if row["session"] else AgentSession(session_id=thread_id)

    async def messages(self, session):
        return await self.history_provider.get_messages(session.session_id, state=session.state)

    async def save_turn(self, session, user_id, prompt, reply):
        await self.history_provider.save_messages(
            session.session_id, [Message(role="user", contents=prompt), Message(role="assistant", contents=reply)],
            state=session.state,
        )
        with self.connect() as db:
            count = db.execute(
                "UPDATE threads SET session=? WHERE id=? AND owner=?",
                (json.dumps(session.to_dict()), session.session_id, user_id),
            ).rowcount
        if not count:
            raise PermissionError("Thread access denied")

    def registrations(self):
        with self.connect() as db:
            rows = db.execute("SELECT * FROM registrations").fetchall()
        return {(row["collection"], row["id"]): dict(row) for row in rows}

    def set_registration(self, collection, record_id, resource_id, state):
        with self.connect() as db:
            db.execute(
                "INSERT INTO registrations VALUES (?, ?, ?, ?) ON CONFLICT(collection,id) "
                "DO UPDATE SET resource_id=excluded.resource_id, state=excluded.state",
                (collection, record_id, resource_id, state),
            )

    def clear_registration(self, collection, record_id):
        with self.connect() as db:
            db.execute("DELETE FROM registrations WHERE collection=? AND id=?", (collection, record_id))
