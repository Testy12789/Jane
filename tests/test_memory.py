import asyncio
from contextlib import closing, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from jane.core.context import MAX_TURNS, Memory
from jane.llm.chat import commands, default_model, run
from jane.llm.manager import LLManager


def reply(text):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])


class MemoryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "memory.sqlite3"
        self.m = Memory(self.path, "first")
        self.addCleanup(self.m.close)

    def test_persistent_upsert_and_forget(self):
        commands(self.m, "Запомни Любимый цвет: синий")
        commands(self.m, "/remember любимый цвет = зелёный")
        with closing(Memory(self.path, "FIRST")) as store:
            self.assertEqual(commands(store, "напомни любимый цвет"), "зелёный")
            self.assertEqual(len(store.facts()), 1)
            commands(store, "/forget ЛЮБИМЫЙ ЦВЕТ")
        self.assertEqual(self.m.facts(), {})

    def test_process_restart_and_private_mode(self):
        env = dict(os.environ, XDG_DATA_HOME=str(self.path.parent),
                   LOCALAPPDATA=str(self.path.parent), PYTHONUTF8="1")

        def chat(line, *args):
            return subprocess.run([sys.executable, "-m", "jane.llm.chat", *args],
                                  env=env, input=line + "\n/bye\n", capture_output=True,
                                  encoding="utf-8", timeout=15, check=True).stdout

        chat("запомни язык = русский")
        self.assertIn("русский", chat("напомни язык"))
        self.assertNotIn("русский", chat("/memory", "--private"))
        chat("/remember язык = немецкий", "--private")
        self.assertIn("русский", chat("/memory"))

    def test_profiles_and_erase(self):
        self.m.remember("город", "Москва")
        self.m.save_turn("погода", "ясно")
        with closing(Memory(self.path, "second")) as other:
            self.assertFalse(other.facts())
            self.assertFalse(other.turns())
            other.remember("город", "Казань")
            other.save_turn("тест", "ок")
            with patch("builtins.input", return_value="нет"):
                commands(self.m, "/erase")
            self.assertTrue(self.m.facts())
            with patch("builtins.input", return_value="УДАЛИТЬ"):
                commands(self.m, "/erase")
            self.assertFalse(self.m.facts())
            self.assertFalse(self.m.turns())
            self.assertEqual(other.facts()["город"], "Казань")
            self.assertTrue(other.turns())

    def test_limits_and_literal_search(self):
        with closing(Memory(":memory:")) as mem:
            for i in range(MAX_TURNS + 3):
                mem.save_turn(str(i), "Ответ 100%")
            self.assertEqual(mem.turns(MAX_TURNS + 3)[0][0], "3")
            self.assertEqual(len(mem.turns()), 6)
            self.assertEqual(len(mem.search("ОТВЕТ 100%")), 5)
            self.assertEqual(mem.search("' OR 1=1 --"), [])

    def test_old_question_excludes_recent_and_answers(self):
        self.m.save_turn("Проект называется Магнолия", "Секретный ответ")
        self.assertFalse(self.m.related("Магнолия"))
        for i in range(6):
            self.m.save_turn(str(i), "ок")
        self.assertEqual(self.m.related("Как там магнолия?"), ["Проект называется Магнолия"])
        self.assertFalse(self.m.related("Секретный"))

    def test_find_inflected_words(self):
        self.m.save_turn("Встречаемся в кабинете 412.", "Хорошо.")
        for i in range(7):
            self.m.save_turn(str(i), "ок")
        self.assertEqual(self.m.related("Какой номер кабинета?"), ["Встречаемся в кабинете 412."])

    def test_context_is_restored_but_not_duplicated(self):
        self.m.remember("язык", "русский")
        self.m.save_turn("Как дела?", "Хорошо")
        send = AsyncMock(return_value=reply("Ответ"))
        with closing(Memory(self.path, "first")) as db:
            agent = LLManager("ollama/test", "Jane", memory=db, completion=send)
            asyncio.run(agent.generate("Вопрос"))
            payload = send.call_args.kwargs
            self.assertEqual(payload["api_base"], "http://127.0.0.1:11434")
            self.assertEqual(payload["messages"][1]["content"], "Как дела?")
            self.assertIn("русский", payload["messages"][-1]["content"])
            self.assertEqual(db.turns()[-1], ("Вопрос", "Ответ"))
            agent.clear_history()
            self.assertFalse(db.turns())
            self.assertTrue(db.facts())

    def test_failed_or_empty_response_is_not_saved(self):
        send = AsyncMock(side_effect=[RuntimeError("offline"), reply("")])
        agent = LLManager("ollama/test", memory=self.m, completion=send)
        for error in (RuntimeError, ValueError):
            with self.assertRaises(error):
                asyncio.run(agent.generate("Привет"))
        self.assertEqual(self.m.turns(), [])

    def test_memory_cannot_be_switched_to_cloud(self):
        agent = LLManager("ollama/test", memory=self.m)
        with self.assertRaises(ValueError):
            agent.set_model("openai/test")
        self.assertEqual(agent.model, "ollama/test")

    @patch("jane.llm.manager.HTTPConnection")
    def test_local_chat_request(self, connection):
        response = connection.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"message":{"content":"OK"}}'
        self.m.remember("город", "Казань")
        self.assertEqual(default_model(), "ollama/qwen3.5:4b")
        agent = LLManager(default_model(), memory=self.m)
        self.assertEqual(asyncio.run(agent.generate("Мой город?")), "OK")
        connection.assert_called_once_with("127.0.0.1", 11434, timeout=240)
        args = connection.return_value.request.call_args.args
        self.assertEqual(args[:2], ("POST", "/api/chat"))
        payload = json.loads(args[2])
        self.assertEqual(payload["model"], "qwen3.5:4b")
        self.assertFalse(payload["think"])
        self.assertIn("Казань", payload["messages"][-1]["content"])
        connection.return_value.close.assert_called_once()

    def test_cloud_model_name_rejected_before_connection(self):
        with patch("jane.llm.manager.HTTPConnection") as conn:
            agent = LLManager("ollama/test-cloud", memory=self.m)
            with self.assertRaises(ValueError):
                asyncio.run(agent.generate("Привет"))
            conn.assert_not_called()

    def test_dictation_stores_only_confirmed_text(self):
        with patch("builtins.input", side_effect=["/dictate тема", "/dictate тема", "/bye"]), \
                patch("jane.llm.chat.dictate", side_effect=["Голосовой ввод", None]), \
                redirect_stdout(io.StringIO()):
            asyncio.run(run(self.m, "ollama/test"))
        self.assertEqual(self.m.facts(), {"тема": "Голосовой ввод"})

    def test_bad_values_and_profile(self):
        for name, value in (("", "test"), ("ключ", " "), ("ключ", "a" * 241)):
            with self.assertRaises(ValueError):
                self.m.remember(name, value)
        with self.assertRaises(ValueError):
            Memory(":memory:", "../bad")
