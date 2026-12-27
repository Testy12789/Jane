import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock
import asyncio

from jane.core.context import Memory
from jane.core.history import recall
from jane.llm.manager import LLManager
from jane.llm.chat import commands, respond


class ConversationTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "conversations.sqlite"
        self.m = Memory(self.path)
        self.addCleanup(self.m.close)

    def test_existing_rows_migrated_once_without_loss(self):
        db = self.path.with_name("legacy.sqlite")
        with closing(sqlite3.connect(db)) as conn:
            conn.executescript("""
                CREATE TABLE turns(id INTEGER PRIMARY KEY,profile TEXT,question TEXT,answer TEXT);
                INSERT INTO turns VALUES (3,'a','старый вопрос','ответ'),(9,'b','чужой','ответ'),
                                         (13,'a','продолжение','итог');
            """)
        for _ in range(2):
            with closing(Memory(db, "a")) as old:
                self.assertEqual(len(old.chats.list()), 1)
                self.assertEqual(old.turns(), [("старый вопрос","ответ"), ("продолжение","итог")])
                self.assertEqual(old.db.execute("SELECT id FROM turns ORDER BY id").fetchall(), [(3,), (9,), (13,)])
        with closing(Memory(db, "b")) as old:
            self.assertEqual(old.turns(), [("чужой", "ответ")])

    def test_context_isolated_and_facts_shared(self):
        self.m.remember("город", "Сочи")
        self.m.save_turn("Зелёный робот считает.", "Синий фонарь.")
        self.assertEqual(recall(self.m, "Какое второе слово из предыдущего сообщения? Только это слово."), "робот")
        self.assertEqual(recall(self.m, "Последнее слово в твоем предыдущем ответе"), "фонарь")
        self.assertEqual(recall(self.m, "Назови 1-е слово из моего предыдущего вопроса"), "Зелёный")
        agent = LLManager("ollama/test", memory=self.m)
        self.assertEqual(asyncio.run(respond("Повтори мой последний вопрос", agent, "ollama/test", "off")),
                         "Зелёный робот считает.")
        number = self.m.chats.current
        commands(self.m, "/new")
        self.assertEqual(self.m.turns(), [])
        self.assertIn("Сочи", str(agent.messages_for("Где я живу?")))
        self.assertNotIn("робот", str(agent.messages_for("Где я живу?")))
        self.assertFalse(self.m.related("робот"))
        self.assertNotIn("робот", recall(self.m, "Повтори мой последний вопрос"))
        self.assertEqual(len(self.m.chats.list()), 1)
        self.m.save_turn("встреча", "пятница")
        self.m.chats.rename(number, "Цвета")
        self.assertIn("Цвета", commands(self.m, "/chats"))
        self.assertEqual(self.m.chats.list("зелЁный")[0].title, "Цвета")
        self.assertEqual(self.m.chats.list("фонарь")[0].number, number)
        self.assertIn("робот", commands(self.m, "/find робот"))
        commands(self.m, f"/open {number}")
        self.assertEqual(self.m.turns(), [("Зелёный робот считает.", "Синий фонарь.")])
        self.m.save_turn("Напомни", "Цвета")
        with closing(Memory(self.path)) as restored:
            self.assertEqual(restored.chats.current, number)
            self.assertEqual(len(restored.turns()), 2)
            self.assertNotIn("пятница", str(restored.turns()))

    def test_ownership_and_deleted_chat(self):
        self.m.save_turn("a", "b")
        number = self.m.chats.current
        with closing(Memory(self.path, "another")) as other:
            self.assertFalse(other.chats.pairs(number))
            for fn in (other.chats.select, other.chats.remove):
                with self.assertRaises(ValueError):
                    fn(number)
            with self.assertRaises(ValueError):
                other.chats.rename(number, "имя")
        with closing(Memory(self.path)) as other:
            self.m.chats.remove(number)
            with self.assertRaises(ValueError):
                other.save_turn("stale", "output")
            other.chats.new()
            other.save_turn("new", "ok")
            self.assertNotEqual(other.chats.current, number)
        self.assertFalse(self.m.chats.pairs(number))
        self.assertFalse(self.m.search("stale"))

    def test_retention_and_reset(self):
        self.m.chats.limit = 3
        self.m.save_turn("old", "old")
        self.m.chats.new()
        for i in range(3):
            self.m.save_turn(str(i), "новое")
        self.assertEqual(len(self.m.chats.list()), 1)
        self.assertFalse(self.m.search("old"))
        self.m.clear()
        self.assertEqual(self.m.chats.list(), [])
        self.assertIsNone(self.m.chats.current)
        self.m.save_turn("new", "ok")
        self.assertEqual(len(self.m.turns()), 1)

    def test_exact_lookup_does_not_consume_a_new_turn(self):
        self.m.save_turn("один два три", "OK")
        model = Mock(memory=self.m)
        text = asyncio.run(respond("Какое второе слово в моем предыдущем сообщении?",
                                   model, "ollama/test", "auto"))
        self.assertEqual(text, "два")
        model.generate.assert_not_called()
        self.assertIsNone(recall(self.m, "Придумай рассказ с первым словом «Однажды»"))
