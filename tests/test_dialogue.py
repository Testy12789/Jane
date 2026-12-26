import asyncio
from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

import numpy as np

from jane.core.context import Memory
from jane.llm import chat
from jane.voice.dialogue import addressed, talk
from jane.voice.tts import OutputError, Piper, Speaker, spoken_text


class DialogueTest(unittest.TestCase):
    def setUp(self):
        self.memory = Memory(":memory:")
        self.addCleanup(self.memory.close)
        self.say = Mock()
        self.answer = AsyncMock(return_value="Пять.")
        self.enterContext(redirect_stdout(StringIO()))

    def dialogue(self, *lines):
        capture = Mock(side_effect=lines)
        asyncio.run(talk(self.memory, capture, self.say, self.answer))
        return capture.call_count

    def test_idle_ignores_background_speech_and_times_out(self):
        self.assertEqual(self.dialogue(None, "включи Джейн", "Джейнс привет"), 3)
        self.say.assert_not_called()
        self.answer.assert_not_awaited()
        self.assertIsNone(addressed("Джин, новости"))

    def test_name_grants_one_turn(self):
        self.dialogue("Jane!", "Два плюс три?", "посторонняя речь", "Джейн стоп")
        self.answer.assert_awaited_once_with("Два плюс три?")
        self.say.assert_called_with("Пять.")

    def test_whisper_variants_and_readback(self):
        self.dialogue("Джин, запиши в заметке Мой текст.", "Подтверждаю.",
                      "Джейн, прочитай последнюю заметку.", "Джейн, стоп.")
        self.assertEqual(self.memory.notes(), [(1, "Мой текст.")])
        self.assertIn("Мой текст.", self.say.call_args_list[0].args[0])
        self.assertIn("Мой текст.", self.say.call_args.args[0])
        self.assertEqual(self.memory.turns(), [])
        self.answer.assert_not_awaited()

    def test_cancel_on_timeout_ambiguity_or_stop(self):
        for reply in (None, "нет", "да не надо", "отмена", "Джейн, стоп"):
            self.dialogue("Джейн, создай заметку Тест", reply, "Джейн стоп")
        self.assertEqual(self.memory.notes(), [])

    def test_notes_and_slash_commands_do_not_reach_model(self):
        self.dialogue("Джейн, запиши в заметки https://example.org", "Джейн, /erase",
                      "Джейн, удали все заметки", "Джейн, запиши в заметки " + "а"*230,
                      "Джейн, стоп")
        self.answer.assert_not_awaited()
        self.assertEqual(self.memory.notes(), [])

    def test_local_time_and_date(self):
        self.dialogue("Джейн, который час?", "Джейн, какое сегодня число?", "Джейн стоп")
        self.assertEqual(self.say.call_count, 2)
        self.answer.assert_not_awaited()

    def test_profile_isolation_and_erase(self):
        with tempfile.TemporaryDirectory() as root:
            db = Path(root) / "notes.sqlite"
            with closing(Memory(db, "a")) as a:
                number = a.add_note("задача")
                a.clear()
            with closing(Memory(db, "b")) as b:
                self.assertFalse(b.delete_note(number))
                self.assertEqual(b.notes(), [])
                b.clear(include_facts=True)
            with closing(Memory(db, "a")) as a:
                self.assertEqual(a.notes(), [(number, "задача")])
                self.assertEqual(a.search("задача"), [])
                a.clear(include_facts=True)
                self.assertEqual(a.notes(), [])

    def test_keyboard_notes(self):
        for body in ("", " " * 3, "я"*501):
            with self.assertRaises(ValueError):
                self.memory.add_note(body)
        chat.commands(self.memory, "/note новое")
        for reply in ["нет", "да"]:
            self.assertIn("новое", chat.commands(self.memory, "/notes"))
            with patch("builtins.input", return_value=reply):
                chat.commands(self.memory, "/delnote 1")
        self.assertEqual(self.memory.notes(), [])

    def test_voice_search_needs_keyboard_even_in_auto(self):
        with patch("jane.llm.chat.capture", side_effect=["Джейн, новости космоса", "Джейн стоп"]), \
             patch("jane.llm.chat.web.route", return_value=Mock()), \
             patch("jane.llm.chat.web.answer") as web, patch.object(Piper, "discover"), \
             patch("builtins.input", side_effect=["нет", "/bye"]):
            asyncio.run(chat.run(self.memory, "ollama/test", "auto", start_talk=True))
            web.assert_not_awaited()
            self.assertFalse(self.memory.turns())

    def test_chat_quiet_and_repeat(self):
        with patch.object(Piper, "discover") as discover, \
             patch.object(chat.LLManager, "generate", return_value="ответ"), \
             patch("builtins.input", side_effect=["/local вопрос", "/repeat", "/bye"]), \
             patch("jane.llm.chat.capture") as capture:
            asyncio.run(chat.run(self.memory, "ollama/test"))
            capture.assert_not_called()
            discover.return_value.say.assert_called_once_with("ответ")

    def test_truncated_audio_is_discarded(self):
        engine = Mock(reason="limit"), None, Mock()
        with patch.object(chat, "voice_engine", return_value=engine), \
             patch("jane.voice.speech.listen", return_value=np.ones(5)):
            self.assertIsNone(chat.capture())
            engine[-1].transcribe.assert_not_called()


class SpeechTest(unittest.TestCase):
    def test_text_to_speak(self):
        self.assertEqual(spoken_text("**Jane** [отвечает](https://a.org) [1]."), "Джейн отвечает.")
        self.assertNotIn("print", spoken_text(chr(96)*3 + "print('x')" + chr(96)*3))
        self.assertIn("Продолжение", spoken_text("Длинный текст. " * 80))
        self.assertNotIn("http", spoken_text("https://a.org"))
        self.assertNotIn("Источники", spoken_text("Пять.\nИсточники · проверено сегодня"))

    def test_piper_reads_stdin_and_checks_pcm(self):
        piper = Piper(Path("piper"), Path("test.onnx"), 22050)
        with patch("subprocess.run", return_value=Mock(stdout=b"x")) as call:
            with self.assertRaises(OutputError):
                piper.synthesize("Привет")
            self.assertEqual(call.call_args.kwargs["input"], "Привет\n".encode())
            self.assertNotIn("Привет", call.call_args.args[0])

    def test_speaker_failure_keeps_chat_alive(self):
        speaker = Speaker(True)
        with patch.object(Piper, "discover", side_effect=OutputError("нет голоса")), \
             patch("sys.stderr", StringIO()):
            self.assertFalse(speaker.speak("текст"))
            self.assertFalse(speaker.enabled)

    def test_device_rate_conversion_no_audio_device(self):
        piper = Piper(Path("piper"), Path("test.onnx"), 22050)
        with patch.object(Piper, "synthesize", return_value=b"\x00\x20"*2205), \
             patch("sounddevice.query_devices", return_value={"default_samplerate": 48000}), \
             patch("sounddevice.OutputStream") as stream, patch("time.sleep"):
            piper.say("текст")
            samples = stream.return_value.__enter__.return_value.write.call_args.args[0]
            self.assertEqual(len(samples), 4800)
            self.assertEqual(samples.dtype, np.float32)
