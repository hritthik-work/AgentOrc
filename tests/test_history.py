import tempfile
import unittest
from pathlib import Path

from chainlit.types import Pagination, ThreadFilter
from chainlit.user import User

from app.persistence.history import History


class HistoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_restarts_restore_framework_messages_and_isolate_users(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "history.sqlite3"
            history = History(path)
            alice = await history.create_user(User(identifier="alice"))
            bob = await history.create_user(User(identifier="bob"))
            await history.update_thread("first", "My thread", alice.id)
            session = history.load_session("first", alice.id)
            await history.save_turn(session, alice.id, "Remember me", "I will")

            history = History(path)
            messages = await history.messages(history.load_session("first", alice.id))
            self.assertEqual([message.text for message in messages], ["Remember me", "I will"])
            with self.assertRaises(PermissionError):
                history.load_session("first", bob.id)
            await history.update_thread("first", "Unauthorized", bob.id)
            thread = await history.get_thread("first")
            self.assertEqual((thread["name"], thread["userIdentifier"]), ("My thread", "alice"))
            threads = await history.list_threads(Pagination(first=10), ThreadFilter(userId=bob.id))
            self.assertEqual(threads.data, [])
