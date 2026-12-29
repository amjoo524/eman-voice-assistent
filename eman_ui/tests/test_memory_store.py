"""Unit tests for Phase Three persistent memory, chat search, and remember_note."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.actions import ActionRouter
from core.chat_store import ChatStore
from core.memory_store import MemoryStore
from core.settings_store import SettingsStore


class MemoryStoreTests(unittest.TestCase):
    def test_crud_and_relevance_retrieval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(Path(tmp) / "memory.db")
            try:
                m1 = store.add_memory("User prefers Urdu replies", kind="preference", tags="language")
                m2 = store.add_memory("Project deadline is Friday", kind="note", tags="work")
                store.add_memory("Favorite color is cyan", kind="fact")

                self.assertEqual(len(store.list_memories()), 3)
                self.assertTrue(store.update_memory(m2.id, "Project deadline moved to Monday"))
                updated = store.list_memories(query="Monday")
                self.assertEqual(len(updated), 1)
                self.assertIn("Monday", updated[0].content)

                relevant = store.retrieve_relevant("When is the project deadline?", limit=2)
                self.assertGreaterEqual(len(relevant), 1)
                self.assertEqual(relevant[0].id, m2.id)

                self.assertTrue(store.delete_memory(m1.id))
                self.assertEqual(len(store.list_memories()), 2)
            finally:
                store.close()

    def test_chat_store_search(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            chat = ChatStore(Path(tmp) / "chat.json")
            chat.append("user", "What is the weather in Lahore?", "English", True)
            chat.append("eman", "It is sunny in Lahore.", "English", True)
            chat.append("user", "Open notepad", "English", False)

            hits = chat.search("Lahore")
            self.assertEqual(len(hits), 2)
            self.assertEqual(hits[0].sender, "eman")

    def test_remember_note_respects_privacy_toggle_and_persists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = SettingsStore(root / "settings.json")
            memory = MemoryStore(root / "memory.db")
            try:
                router = ActionRouter(settings, memory_store=memory)

                outcome = router.handle("Remember that the demo is on Friday")
                self.assertTrue(outcome.handled)
                self.assertIn("demo is on Friday", outcome.reply)
                self.assertEqual(len(memory.list_memories(kind="note")), 1)
                self.assertIn("demo is on Friday", settings.notes)

                settings.set_memory_enabled(False)
                blocked = router.handle("Remember that my pin is 1234")
                self.assertTrue(blocked.handled)
                self.assertEqual(len(memory.list_memories(kind="note")), 1)
            finally:
                memory.close()


if __name__ == "__main__":
    unittest.main()
