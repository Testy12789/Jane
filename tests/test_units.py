from fractions import Fraction
from unittest import TestCase

from jane.core.desktop import local_action
from jane.core.units import SYMBOLS, convert
from jane.voice.session import Session
from jane.voice.tts import spoken_text


class UnitTests(TestCase):
    def test_text_speech_and_short_form(self):
        for phrase, target in [
            ("Сколько метров в одном километре?", "1 км = 1000 м"),
            ("Сколько в двух литрах миллилитров?", "2 л = 2000 мл"),
            ("Сколько граммов в двух килограммах?", "2 кг = 2000 г"),
            ("Сколько минут в трёх часах?", "3 ч = 180 мин"),
            ("Сколько кубических сантиметров в литре?", "1 л = 1000 см³"),
            ("Сколько квадратных сантиметров в квадратном метре?", "1 м² = 10000 см²"),
            ("Переведи 5 га в м2", "5 га = 50000 м²"),
            ("72 км/ч в м/с", "72 км/ч = 20 м/с"),
            ("Переведи семьдесят два километра в час в метры в секунду", "72 км/ч = 20 м/с"),
            ("10м/с → км/ч", "10 м/с = 36 км/ч"),
            ("1/2 км в м", "0,5 км = 500 м"),
            ("восемь В в кВ", "8 В = 0,008 кВ"),
            ("/convert 0,25 кВт в ваттах", "0,25 кВт = 250 Вт"),
            ("/convert 2500 мА в А", "2500 мА = 2,5 А"),
            ("0,5 кОм в Ом", "0,5 кОм = 500 Ом"),
            ("Переведи два с половиной часа в минуты", "2,5 ч = 150 мин"),
            ("100 градусов по Цельсию в градусы Фаренгейта", "100 °C = 212 °F"),
            ("-40°С в °F", "-40 °C = -40 °F"),
            ("0 К в °C", "0 К = -273,15 °C"),
        ]:
            with self.subTest(phrase=phrase):
                kind, result = local_action(phrase)
                self.assertEqual(kind, "convert")
                self.assertEqual(result.answer(), target)

    def test_math_and_teaching_style(self):
        value = convert("72 км/ч в м/с")
        self.assertIn("72 × 5 ÷ 18 = 20", value.answer(explain=True))
        self.assertEqual(convert("1 км/ч в м/с").value, Fraction(5, 18))
        self.assertIn("≈", convert("1 км/ч в м/с").answer())
        self.assertIn("примерно", spoken_text(convert("1 км/ч в м/с").answer()))
        self.assertEqual(spoken_text(value.answer(explain=True)), "72 километра в час — это 20 метров в секунду.")
        self.assertEqual(Session().advance("Джейн, переведи 250 см в метры").value, "250 см = 2,5 м")

    def test_all_symbol_pairs_preserve_exact_value(self):
        for a in SYMBOLS.values():
            for b in SYMBOLS.values():
                if a.dimension == b.dimension:
                    with self.subTest(source=a.symbol, target=b.symbol):
                        result = convert(f"/convert 303 {a.symbol} в {b.symbol}")
                        self.assertEqual(result.source, a)
                        self.assertEqual(result.target, b)
                        self.assertEqual(result.value * b.scale + b.offset, 303 * a.scale + a.offset)

    def test_incompatible_ambiguous_and_unknown(self):
        for line in ("15 м в кг", "-2 К в °C", "−274 °C в кельвины", "1/0 г в кг",
                     "/convert", "/convert 2 яблока в груши", "/convert 10 МА в А"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                convert(line)
        for line in ("Переведи текст на английский", "Что в моей заметке?", "Сегодня в 6 часов",
                     "5 в квадрате", "В 8:00 урок", "Почему в одном километре тысяча метров?"):
            self.assertIsNone(convert(line))
