import asyncio
from datetime import datetime
from fractions import Fraction
from unittest import TestCase
from unittest.mock import Mock, patch

from jane.core.calculator import calculate, evaluate
from jane.core.desktop import calendar_reply, local_action
from jane.core.russian import duration_seconds, human_duration, read_number
from jane.llm.chat import respond
from jane.voice.tts import spoken_text


class RussianTest(TestCase):
    def test_numbers_and_boundary(self):
        for phrase, want in (("тысяча", 1000), ("двести одиннадцать", 211),
                             ("две тысячи пятьсот тридцать одна", 2531),
                             ("девяносто восемь", 98), ("1,25", Fraction(5, 4))):
            tokens = (phrase + " минут").split()
            self.assertEqual(read_number(tokens), (want, len(tokens)-1))
        self.assertEqual(read_number("два три".split()), (2, 1))
        self.assertEqual(read_number(["голос"]), (None, 0))

    def test_spoken_timers(self):
        for phrase, seconds in (
            ("Джейн, поставь таймер на полчаса!", 1800),
            ("Засеки минуту и 20 секунд.", 80),
            ("Таймер на час с половиной", 5400),
            ("Таймер на две с половиной минуты", 150),
            ("Джейн, пожалуйста, установи таймер на два часа и десять минут", 7800),
            ("Включи таймер на 1ч 30мин", 5400),
            ("таймер на 1,5 минуты", 90),
            ("таймер на полминуты", 30),
            ("Таймер на 3 минуты, 10 секунд", 190),
            ("засеки двадцать одну секунду", 21),
        ):
            with self.subTest(phrase=phrase):
                self.assertEqual(local_action(phrase), ("timer", seconds))
        self.assertEqual(local_action("Сколько осталось на таймере?"), ("timer_status", None))
        self.assertEqual(human_duration(61), "1 минуту 1 секунду")
        self.assertEqual(human_duration(7312), "2 часа 1 минуту 52 секунды")
        self.assertEqual(human_duration(11), "11 секунд")

    def test_reject_ambiguous_time(self):
        for text in ["15", "-1 час", "10 секунд и", "15м выключи", "25 часов", "0 минут",
                     "2 часа и 2 часа", "0,5 секунды", "3 мин 1 час", "минуту или две"]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                duration_seconds(text)
        self.assertNotEqual(local_action("не ставь таймер на час")[0], "timer")

    def test_calendar_from_local_clock(self):
        now = datetime(2026, 12, 31, 23, 55)
        self.assertIn("пятница, 1 января 2027", calendar_reply("какой завтра будет день недели", now))
        self.assertIn("23:55", calendar_reply("который час", now))
        self.assertEqual(calendar_reply("какой сейчас год", now), "2026")
        self.assertIsNone(calendar_reply("какой сегодня праздник", now))

    def test_local_reply_avoids_search(self):
        with patch("jane.llm.chat.web.route") as web:
            agent = Mock()
            reply = asyncio.run(respond("Какая сегодня дата?", agent, "", "auto"))
            self.assertIn("года", reply)
            web.assert_not_called()
            agent.generate.assert_not_called()


class CalculatorTest(TestCase):
    def test_integer_fraction_and_russian_arithmetic(self):
        for phrase, result in [
            ("Сколько будет шесть умножить на девять?", "54"),
            ("Джейн, посчитай 17,5 плюс 2,5", "20"),
            ("(30 + 6) / 4", "9"),
            ("3 в квадрате", "9"),
            ("-2^2", "-4"),
            ("(-2)^2", "4"),
            ("-5 плюс два", "-3"),
            ("сколько будет сто пятьдесят разделить на пять", "30"),
            ("Вычисли 0.1+0.2", "0,3"),
            ("Пятнадцать процентов от 800", "120"),
            ("3×4+7", "19"),
            ("1/3", "0,33333333333333…"),
            ("2 в степени -3", "0,125"),
        ]:
            with self.subTest(text=phrase):
                kind, reply = local_action(phrase)
                self.assertEqual(kind, "calc")
                self.assertEqual(reply.formatted, result)
        self.assertIn("≈", evaluate("1/3").answer())

    def test_bounds_no_evaluation_of_code_or_partial_prose(self):
        for expr in ["", "2**4", "4(5+3)", "2+3)", "10/0", "0^0", "2^99999",
                     "2^2^8", "123456789012345", "1-"*500, "1 / 9 -",
                     "__import__('os')", "2.3.4", "0^-1", "25+10%"]:
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                evaluate(expr)
        for text in ["объясни 2+2", "сделай 1+1 и открой калькулятор",
                     "2026-12-27", "x = 2+3", "расскажи о Python 3.13"]:
            with self.subTest(text=text):
                self.assertIsNone(calculate(text))

    def test_bad_recognition_is_not_guessed(self):
        with self.assertRaisesRegex(ValueError, "число"):
            calculate("сколько будет всем умножить на 9")
        with self.assertRaisesRegex(ValueError, "числа"):
            calculate("сколько будет сорок? 2 плюс 30")
        self.assertEqual(calculate("чему равно 12, разделить на 4").formatted, "3")
        self.assertEqual(spoken_text("3 × 4 = 12"), "3 умножить на 4 равно 12")
        self.assertEqual(calculate("пятьдесят процентов от двухсот").formatted, "100")
