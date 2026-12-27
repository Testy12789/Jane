from contextlib import closing
import json
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import Mock, patch

import numpy as np

from jane import desktop_jobs as jobs
from jane.core.context import Memory
from jane.core.preferences import Preferences
from jane.voice import devices
from jane.voice.tts import Piper
from jane.voice.vad import Recorder


class PreferenceTest(unittest.TestCase):
    def test_profile_isolation_and_erasure(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "memory.db"
            preferences = Preferences("study", 115, 65, '["Host", "Микрофон"]', 1550)
            with closing(Memory(path)) as m:
                preferences.save(m)
                m.clear()
            with closing(Memory(path, "school")) as other:
                self.assertEqual(Preferences.load(other), Preferences())
            with closing(Memory(path)) as m:
                self.assertEqual(Preferences.load(m), preferences)
                m.clear(include_facts=True)
                self.assertEqual(Preferences.load(m), Preferences())

    def test_bad_values_and_corrupt_rows(self):
        for opts in (dict(style=[]), dict(volume=True), dict(speed=200), dict(pause_ms=-1),
                     dict(microphone="{}"), dict(microphone="[true,0]")):
            with self.assertRaises(ValueError):
                Preferences(**opts)
        with closing(Memory(":memory:")) as m:
            m.db.execute("INSERT INTO preferences VALUES (?,?)", (m.profile, "broken"))
            self.assertEqual(Preferences.load(m), Preferences())

    def test_rediscover_mic_after_device_reordering_and_fail_closed(self):
        mic = dict(name="Микрофон", hostapi=0, max_input_channels=1)
        out = dict(name="Оut", hostapi=0, max_input_channels=0)
        with patch("sounddevice.query_hostapis", return_value=[dict(name="ALSA")]), \
             patch("sounddevice.query_devices", side_effect=[[mic, out], [out, mic], [out], [mic, mic]]):
            identity, _, index = devices.inputs()[0]
            self.assertEqual(index, 0)
            self.assertEqual(json.loads(identity), ["ALSA", "Микрофон"])
            self.assertEqual(devices.resolve(identity), 1)
            for _ in range(2):
                with self.assertRaises(ValueError):
                    devices.resolve(identity, 0)
            self.assertEqual(devices.resolve("", 5), 5)

    def test_levels_and_cancellation(self):
        levels = []
        stop = Event()
        with patch("sounddevice.query_devices", return_value={"default_samplerate": 16000}), \
             patch("sounddevice.InputStream") as stream:
            for n, word in ((0., "слабый"), (.1, "передаёт"), (1., "предела")):
                stream.return_value.__enter__.return_value.read.return_value = (np.full(1600, n), False)
                self.assertIn(word, devices.check_signal(2, stop, levels.append))
            self.assertEqual(len(levels), 90)
            self.assertIsNone(devices.check_signal(2, stop, lambda _: stop.set()))
            self.assertIsNone(devices.check_signal(2, stop, levels.append))
            self.assertEqual(stream.call_count, 4)

    def test_pause_applies_to_one_capture_only(self):
        recorder = Recorder(Mock(), 5, 1.15, 20, .32)
        stt = Mock()
        stt.transcribe.return_value = "тест"
        with patch("jane.llm.chat.voice_engine", return_value=(recorder, 5, stt)), \
             patch("jane.voice.speech.listen", return_value=np.ones(1600)) as listen:
            self.assertEqual(jobs.dictate(jobs.Job(), Preferences(pause_ms=1800)), "тест")
            self.assertAlmostEqual(listen.call_args.args[0].pause_seconds, 1.8)
            self.assertEqual(listen.call_args.args[1], 5)
            self.assertAlmostEqual(recorder.pause_seconds, 1.15)

    def test_speed_and_volume_are_local_to_piper(self):
        voice = Piper(Path("piper"), Path("test.onnx"), 16000)
        with patch("subprocess.run", return_value=Mock(stdout=b"\x00\x40"*1600)) as call, \
             patch("sounddevice.query_devices", return_value={"default_samplerate": 16000}), \
             patch("sounddevice.OutputStream") as stream, patch("time.sleep"):
            voice.say("привет", speed=125, volume=50)
            args = call.call_args.args[0]
            self.assertAlmostEqual(float(args[args.index("--length-scale") + 1]), .8)
            output = stream.return_value.__enter__.return_value.write.call_args.args[0]
            self.assertTrue(np.allclose(output, .25))

    def test_probe_only_visits_loopback_and_does_not_load_or_capture(self):
        with patch("jane.desktop_jobs.HTTPConnection") as http, patch.object(Piper, "discover",
                side_effect=RuntimeError), patch("sounddevice.InputStream") as stream:
            client = http.return_value
            client.getresponse.return_value = Mock(status=200, read=Mock(return_value=b'{"models":[{"name":"test"}]}'))
            self.assertIn("установлена", jobs.diagnostics(jobs.Job(), "ollama/test"))
            http.assert_called_once_with("127.0.0.1", 11434, timeout=3)
            client.request.assert_called_once_with("GET", "/api/tags")
            client.request.side_effect = TimeoutError()
            self.assertIn("нет связи", jobs.diagnostics(jobs.Job(), "ollama/test"))
            stream.assert_not_called()
