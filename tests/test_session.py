import unittest
from unittest.mock import patch

from jane.voice.session import Session


class SessionTest(unittest.TestCase):
    def setUp(self):
        self.session = Session()
        self.next = self.session.advance

    def test_wake_guard_and_timeout(self):
        for text in ("Открой калькулятор", "Она сказала Джейн", "Джейнс привет"):
            self.assertIn(self.next(text).kind, ("listen", "end"))
        self.assertEqual(self.session.misses, 3)
        self.assertEqual(self.next("Джейн, стоп").kind, "end")

    def test_one_unaddressed_followup(self):
        self.assertEqual(self.next("Джейн!").value, "Слушаю.")
        self.assertFalse(self.session.waiting_for_name)
        self.assertEqual(self.next("Как устроен компьютер?").kind, "ask")
        self.assertTrue(self.session.waiting_for_name)
        self.assertEqual(self.next("Другой вопрос").kind, "listen")

    def test_confirmation_is_exact_and_one_time(self):
        for reply in ["не надо", "да не сохраняй", "да, стоп", "Джейн, открой проводник",
                      "подтверждаю запись", "", None]:
            self.assertEqual(self.next("Джейн, добавь задачу купить карандаш.").kind, "say")
            self.assertTrue(self.session.pending)
            self.assertEqual(self.next(reply).value, "Отменено.")
            self.assertFalse(self.session.pending)
            self.assertEqual(self.next("Да.").kind, "listen")
        self.next("Джейн, запиши в заметки Проверить звук")
        self.assertEqual(self.next("Подтверждаю!").kind, "note")
        self.assertEqual(self.next("Сохрани").kind, "listen")

    def test_no_dangerous_actions_from_audio(self):
        with patch("jane.llm.web.collect") as remote, patch("jane.core.desktop.launch") as launch:
            for phrase in ["Открой калькулятор", "Запусти калькулятор", "Найди свежие новости",
                           "Какая погода сегодня?", "Открой проводник"]:
                self.assertEqual(self.next("Джейн, " + phrase).kind, "review")
                self.assertFalse(self.session.pending)
            for phrase in ["/erase", "удали мои заметки", "не ставь таймер на 5 минут"]:
                self.assertEqual(self.next("Джейн, " + phrase).kind, "say")
                self.assertFalse(self.session.pending)
            remote.assert_not_called()
            launch.assert_not_called()

    def test_do_not_change_preview(self):
        for text in ["https://example.org", "слово " * 60, "x = 5"]:
            self.assertEqual(self.next("Джейн, запиши в заметки " + text).kind, "review")
            self.assertFalse(self.session.pending)

    def test_calculations_and_timer(self):
        self.assertTrue(self.next("Джейн, сколько будет 2 плюс 3?").value.endswith("= 5"))
        self.assertEqual(self.next("Джейн, поставь таймер на минуту.").kind, "say")
        self.assertEqual(self.next("да").value, 60)
        self.next("Джейн, останови таймер.")
        self.assertEqual(self.next("нет").value, "Отменено.")
        self.next("Джейн, напомни через минуту проверить ответ.")
        self.assertEqual(self.next("Стоп").kind, "end")
        self.assertIsNone(self.session.pending)

    def test_short_delay_runs_after_confirmation(self):
        prompt = self.next("Джейн, напомни через 5 секунд проверить звук")
        self.assertIn("через 5 секунд", prompt.value)
        with patch("jane.voice.session.time.time", return_value=2000):
            step = self.next("подтверждаю")
        self.assertEqual(step.value.due, 2005)
