"""Pure tests for desktop actions, jobs and streaming. No microphone or external apps."""
from contextlib import closing
from io import BytesIO
from pathlib import Path
from threading import Event
import json
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np

from jane.core.context import Memory
from jane.core.desktop import Timer, application, clock_text, local_action
from jane.desktop_jobs import Job, dictate, speak
from jane.llm.manager import LLManager, local_chat
from jane.voice.tts import Piper


class ToolsTest(unittest.TestCase):
    def test_explicit_intent(self):
        for text in ["Джейн, открой калькулятор.", "Запусти калькулятор!"]:
            self.assertEqual(local_action(text), ("launch", "Калькулятор"))
        for text in ["Не открой калькулятор", "Открой калькулятор и терминал",
                     "Открой калькулятор & whoami", "Как открыть проводник?"]:
            result = local_action(text)
            self.assertTrue(result is None or result[0] != "launch")
        with self.assertRaises(ValueError):
            application("other")

    def test_fixed_linux_applications(self):
        with patch("sys.platform", "linux"), patch("shutil.which", return_value="/usr/bin/kcalc"):
            self.assertEqual(application("Калькулятор"), ["/usr/bin/kcalc"])
        with patch("sys.platform", "linux"), patch("shutil.which", return_value=None):
            with self.assertRaises(ValueError):
                application("Калькулятор")

    def test_timer_grammar_and_bounds(self):
        for s, value in [("1 минуту", 60), ("5 минут", 300), ("2 часа", 7200),
                         ("11 секунд", 11), ("24 часа", 86400)]:
            self.assertEqual(local_action("Джейн, поставь таймер на " + s), ("timer", value))
        for text in ["таймер на 0 минут", "таймер на 25 часов", "таймер на 4 дня"]:
            with self.assertRaises(ValueError):
                local_action(text)
        self.assertEqual(local_action("Отмени таймер"), ("stop", None))
        self.assertEqual(clock_text(65), "01:05")
        self.assertEqual(clock_text(3661), "1:01:01")

    def test_countdown_uses_elapsed_time(self):
        timer = Timer()
        with patch("jane.core.desktop.time.monotonic", side_effect=[100, 100.2, 101, 105]):
            timer.start(2)
            self.assertEqual(timer.remaining(), 2)
            self.assertEqual(timer.remaining(), 1)
            self.assertEqual(timer.remaining(), 0)
        timer.stop()
        self.assertIsNone(timer.remaining())

    def test_note_concurrent_changes(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "db"
            with closing(Memory(path)) as a, closing(Memory(path)) as b:
                n = a.add_note("первый вариант")
                a.edit_note(n, "первый вариант", "новый")
                with self.assertRaises(ValueError):
                    b.edit_note(n, "первый вариант", "конфликт")
                self.assertFalse(b.delete_note(n, original="первый вариант"))
                self.assertEqual(b.notes(), [(n, "новый")])
                self.assertTrue(a.delete_note(n, original="новый"))

    def test_notes_are_excluded_from_prompt(self):
        with closing(Memory(":memory:")) as m:
            m.add_note("личная заметка")
            m.remember("город", "Сочи")
            messages = LLManager("ollama/local", memory=m).messages_for("Где я живу?")
            self.assertIn("Сочи", str(messages))
            self.assertNotIn("личная заметка", str(messages))


class StreamTest(unittest.TestCase):
    def stream(self, packets, emit, event=None):
        data = BytesIO(b"".join(json.dumps(p).encode() + b"\n" for p in packets))
        data.status = 200
        with patch("jane.llm.manager.HTTPConnection") as factory:
            client = factory.return_value
            client.getresponse.return_value = data
            try:
                return local_chat("ollama/test", [], emit=emit, cancelled=event)
            finally:
                client.close.assert_called_once()

    def test_assemble(self):
        chunks = []
        result = self.stream([{"message": {"content": "При"}}, {"message": {"content": "вет"}},
                              {"done": True}], chunks.append)
        self.assertEqual(chunks, ["При", "вет"])
        self.assertEqual(result, "Привет")

    def test_broken_stream(self):
        for tail in [[], [{"error": "failed"}]]:
            with self.assertRaises(ValueError):
                self.stream([{"message": {"content": "Не всё"}}] + tail, Mock())

    def test_cancel_stream(self):
        event = Event()
        emit = Mock(side_effect=lambda part: event.set())
        result = self.stream([{"message": {"content": "а"}}, {"message": {"content": "б"}},
                              {"done": True}], emit, event)
        self.assertIsNone(result)
        emit.assert_called_once_with("а")

    def test_no_late_events_or_device_activation(self):
        job = Job()
        job.cancelled.set()
        job.send("done", "stale")
        self.assertTrue(job.events.empty())
        with patch("jane.desktop_jobs._record") as record, patch.object(Piper, "discover") as voice:
            dictate(job)
            speak(job, "тишина")
            record.assert_not_called()
            voice.assert_not_called()

    def test_audio_abort(self):
        event = Event()
        piper = Piper(Path("none"), Path("test.onnx"), 16000)
        with patch.object(Piper, "synthesize", return_value=np.ones(16000, "<i2").tobytes()), \
             patch("sounddevice.query_devices", return_value={"default_samplerate": 16000}), \
             patch("sounddevice.OutputStream") as stream:
            out = stream.return_value.__enter__.return_value
            out.write.side_effect = lambda _: event.set()
            piper.say("текст", cancelled=event)
            out.write.assert_called_once()
            out.abort.assert_called_once()
