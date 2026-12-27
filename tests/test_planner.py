from contextlib import closing
from datetime import datetime
import sqlite3
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from jane.core.context import Memory
from jane.core.desktop import local_action
from jane.core.planner import Draft, parse_when, task_action
from jane.llm.chat import commands


class DateTest(unittest.TestCase):
    now = datetime(2026, 12, 31, 16, 10, 5)

    def test_explicit_times(self):
        for phrase, want in [
            ("через минуту", "2026-12-31 16:11:05"),
            ("через полчаса", "2026-12-31 16:40:05"),
            ("через неделю", "2027-01-07 16:10:05"),
            ("через два дня и час", "2027-01-02 17:10:05"),
            ("через 1 час 30 минут и 3 секунды", "2026-12-31 17:40:08"),
            ("через 2,5 минуты", "2026-12-31 16:12:35"),
            ("завтра в 08:15", "2027-01-01 08:15:00"),
            ("послезавтра в 09.30", "2027-01-02 09:30:00"),
            ("сегодня в шесть вечера", "2026-12-31 18:00:00"),
            ("в 8 часов утра", "2027-01-01 08:00:00"),
            ("в 20 часов 15 минут", "2026-12-31 20:15:00"),
            ("29.02.2028 09:00:05", "2028-02-29 09:00:05"),
            ("в 12 часов ночи", "2027-01-01 00:00:00")
        ]:
            with self.subTest(phrase=phrase):
                stamp, text = parse_when(phrase + " Принести детали!", self.now)
                self.assertEqual(str(datetime.fromtimestamp(stamp)), want)
                self.assertEqual(text, "Принести детали!")

    def test_invalid_times(self):
        for phrase in ["", "завтра", "в 25:00", "в 12:99", "через 15 бла", "29.02.2027 12:00",
                       "сегодня в 09:00", "15.02.2026 10:00", "через 0 секунд", "через -5 минут",
                       "через 15 минут или 30 минут", "в 1:4", "через 10 секунд и 2 часа"]:
            with self.subTest(phrase=phrase), self.assertRaises(ValueError):
                parse_when(phrase, self.now)

    def test_parse_command(self):
        for phrase in ["Напомни через минуту Посмотреть в окно.",
                       "Напомни мне, через 60 секунд Посмотреть в окно.",
                       "/remind через 1 минуту Посмотреть в окно."]:
            action, item = task_action(phrase, self.now)
            self.assertEqual(action, "remind")
            self.assertEqual(item, Draft("Посмотреть в окно.", int(self.now.timestamp()) + 60))
        self.assertEqual(local_action("Джейн, покажи задачи на завтра"), ("list_tasks", "tomorrow"))
        self.assertEqual(local_action("Добавь задачу: Открыть макет"), ("add_task", Draft("Открыть макет")))
        for text in ["Не добавляй задачу Отдых", "Напомни город", "Объясни команду /tasks"]:
            self.assertIsNone(task_action(text, self.now))
        with self.assertRaises(ValueError):
            task_action("Напомни через 5 минут", self.now)


class PlannerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "notes.db"
        self.mem = Memory(self.db)
        self.addCleanup(self.mem.close)
        self.p = self.mem.planner

    def test_no_alerts_across_profiles(self):
        self.p.add(Draft("срок", 10000))
        self.p.add(Draft("другой срок", 10005))
        with closing(Memory(self.db, "alt")) as other:
            self.assertFalse(other.planner.alerts(10001))
            with self.assertRaises(ValueError):
                other.planner.remove(self.p.items()[0])
        self.assertFalse(self.p.alerts(9999))
        with closing(Memory(self.db)) as more:
            self.assertEqual([x.title for x in more.planner.alerts(10002)], ["срок"])
            self.assertFalse(self.p.alerts(10002))
        self.assertEqual([x.title for x in self.p.alerts(10006)], ["другой срок"])

    def test_edit_and_snooze(self):
        self.p.add(Draft("первая", 1000))
        a, = self.p.items()
        self.assertEqual(len(self.p.alerts(1001)), 1)
        self.p.edit(a, Draft("вторая", 1000))
        self.assertFalse(self.p.alerts(1001))
        with self.assertRaises(ValueError):
            self.p.toggle(a)
        b, = self.p.items()
        self.p.edit(b, Draft("перенос", 2000))
        self.assertEqual(len(self.p.alerts(2000)), 1)
        self.p.remove(self.p.items()[0])
        self.assertFalse(self.p.items("all"))

    def test_completed_and_unscheduled(self):
        self.p.add(Draft("обычная"))
        self.p.add(Draft("срок", 500))
        self.p.toggle(self.p.items()[0])
        self.assertFalse(self.p.alerts(600))
        self.assertEqual(self.p.items("done")[0].title, "срок")
        self.assertEqual(self.p.items()[0].title, "обычная")
        self.mem.clear()
        self.assertEqual(len(self.p.items("all")), 2)
        self.mem.clear(include_facts=True)
        self.assertFalse(self.p.items("all"))

    def test_migration_from_existing_database(self):
        path = Path(self.temp.name) / "old.sqlite"
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE facts(profile TEXT, name TEXT, value TEXT, PRIMARY KEY(profile,name));
                INSERT INTO facts VALUES ('default','язык','русский');
            """)
        with closing(Memory(path)) as memory:
            self.assertEqual(memory.facts()["язык"], "русский")
            memory.planner.add(Draft("новая"))
            self.assertTrue(memory.planner.items())

    def test_calendar_filters(self):
        day = datetime(2026, 12, 31, 22)
        for t, name in [(day, "вечер"), (datetime(2027, 1, 1), "ночь")]:
            self.p.add(Draft(name, int(t.timestamp())))
        self.assertEqual(self.p.items("today", day)[0].title, "вечер")
        self.assertEqual(self.p.items("tomorrow", day)[0].title, "ночь")

    def test_console_confirmation(self):
        for result in ["нет", "да"]:
            with patch("builtins.input", return_value=result):
                commands(self.mem, "/task Сделать отчёт")
        self.assertEqual(len(self.p.items()), 1)
        self.assertIn("отчёт", commands(self.mem, "/tasks"))
        self.assertFalse(self.mem.turns())
