import unittest
from unittest.mock import patch
from contextlib import closing

from jane.core import facts
from jane.core.context import Memory
from jane.llm.chat import commands
from jane.voice.session import Session


class FactsTest(unittest.TestCase):
    def test_explicit_and_spoken_forms(self):
        for phrase, want in [
            ("Запомни, что мой любимый предмет — физика.", ("любимый предмет", "физика")),
            ("Запомни, что меня зовут Ира.", ("имя", "Ира")),
            ("Запомни: класс = 10Б", ("класс", "10Б")),
            ("Запомни, что проект называется Маяк", ("название проекта", "Маяк")),
            ("Запомни мой город Омск", ("город", "Омск")),
            ("Запомни, что мой любимый цвет синий", ("любимый цвет", "синий")),
            ("/remember название проекта = Jane", ("название проекта", "Jane")),
        ]:
            with self.subTest(phrase=phrase):
                fact = facts.parse(phrase)
                self.assertEqual((fact.name, fact.value), want)
        self.assertIsNone(facts.parse("Не запоминай, что меня зовут Раиса"))
        self.assertIsNone(facts.parse("Напомни завтра в 09:00 встретиться"))

    def test_old_formats(self):
        with closing(Memory(":memory:")) as memory:
            commands(memory, "Запомни Любимый цвет: синий")
            self.assertEqual(commands(memory, "Напомни любимый цвет"), "синий")
            self.assertEqual(commands(memory, "Какой мой любимый цвет?"), "синий")
            with patch("builtins.input", return_value="нет"):
                commands(memory, "Забудь мой любимый цвет")
                commands(memory, "Запомни, что меня зовут Ира")
            self.assertEqual(memory.facts(), {"любимый цвет": "синий"})
            commands(memory, "/forget любимый цвет")
            self.assertFalse(memory.facts())

    def test_conflict_and_sensitive_input(self):
        with closing(Memory(":memory:")) as memory:
            memory.remember("город", "Омск")
            with self.assertRaises(ValueError):
                memory.forget("город", expected="Рязань")
            with self.assertRaises(ValueError):
                memory.remember("город", "Казань", expected=None)
            self.assertEqual(memory.facts()["город"], "Омск")
            for key in ["пароль", "API key", "токен"]:
                with self.assertRaises(ValueError):
                    memory.remember(key, "test")

    def test_session_requires_separate_yes(self):
        s = Session()
        self.assertEqual(s.advance("Джейн, запомни, что меня зовут Саша.").kind, "say")
        self.assertEqual(s.advance("Нет.").value, "Отменено.")
        self.assertEqual(s.advance("Джейн, запомни, что меня зовут Саша.").kind, "say")
        result = s.advance("Да.")
        self.assertEqual((result.kind, result.value.name, result.value.value), ("fact", "имя", "Саша"))
        self.assertEqual(s.advance("Джейн, как меня зовут?").kind, "lookup")
        self.assertEqual(s.advance("Джейн, забудь имя.").kind, "say")
