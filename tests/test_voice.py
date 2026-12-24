import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

import numpy as np
from scipy.io.wavfile import write

from jane.voice.speech import InputFilter, level, read_wav
from jane.voice.stt import STT, clean_text
from jane.voice.vad import BLOCK, RATE, Recorder, detector, trim


def mark_speech(x):
    indexes = np.flatnonzero(x)
    return [{"start": int(indexes[0]), "end": int(indexes[-1]+1)}] if len(indexes) else []


def blocks(mask):
    return (np.full(BLOCK, i, dtype=np.float32) for i in mask)


class EndpointTests(unittest.TestCase):
    def setUp(self):
        self.rec = Recorder(mark_speech, wait_seconds=2, pause_seconds=.8,
                            max_seconds=4, padding_seconds=.16)

    def test_silence_timeout(self):
        self.assertEqual(len(self.rec.capture(blocks([0]*50))), 0)
        self.assertEqual(self.rec.reason, "timeout")

    def test_keeps_short_pause_and_padding(self):
        audio = self.rec.capture(blocks([0]*4+[1]*2+[0]*3+[1]*2+[0]*8))
        self.assertEqual(self.rec.reason, "pause")
        self.assertEqual(len(audio), BLOCK*9)
        self.assertEqual(np.count_nonzero(audio), BLOCK*4)

    def test_long_pause_stops_before_second_phrase(self):
        audio = self.rec.capture(blocks([1]*3+[0]*8+[1]*4))
        self.assertEqual(len(audio), 4*BLOCK)

    def test_limit(self):
        self.assertEqual(len(self.rec.capture(blocks([1]*60))), 4*RATE)
        self.assertEqual(self.rec.reason, "limit")

    def test_real_vad_rejects_silence_and_stationary_noise(self):
        d = detector({"threshold": .45})
        rng = np.random.default_rng(42)
        for x in (np.zeros(RATE), rng.normal(0, .02, RATE*2)):
            self.assertEqual(len(trim(x.astype("f"), d, 512)), 0)

    def test_precise_boundaries_and_internal_pause(self):
        x = np.arange(9000)
        y = trim(x, lambda _: [{"start": 103, "end": 905},
                               {"start": 3050, "end": 7843}], 100)
        np.testing.assert_array_equal(y, x[3:7943])


class SoundTests(unittest.TestCase):
    def test_stereo_int16_file(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)/"stereo.wav"
            tone = (np.sin(2*np.pi*440*np.arange(44100)/44100)*16384).astype("int16")
            write(p, 44100, np.stack((tone, tone), axis=1))
            result = read_wav(p)
            self.assertEqual(result.shape, (RATE,))
            self.assertAlmostEqual(float(np.std(result)), .354, places=2)

    def test_low_frequency_attenuation(self):
        times = np.arange(48000)/48000
        x = InputFilter(48000).apply(np.sin(2*np.pi*10*times))
        self.assertLess(float(x.std()), .04)

    def test_nonfinite_input(self):
        with self.assertRaises(ValueError):
            InputFilter(RATE).apply([1, np.nan])

    def test_level_is_bounded(self):
        self.assertAlmostEqual(float(level(np.array([1.3])).max()), .95)
        self.assertAlmostEqual(float(level(np.array([.001])).max()), .004)
        self.assertEqual(level(np.array([0.])), 0.)


class RecognitionTests(unittest.TestCase):
    def test_preserve_negation(self):
        self.assertEqual(clean_text("  Не   открывай редактор ! "), "Не открывай редактор!")
        self.assertEqual(clean_text("запиши в заметки"), "Запиши в заметки")
        self.assertEqual(clean_text("iPhone 12"), "iPhone 12")

    def test_reject_repetitions(self):
        for text in ["Рууууууууууууу", "Да. "*9, "..."]:
            self.assertEqual(clean_text(text), "")

    @patch("jane.voice.stt.WhisperModel")
    def test_skip_empty_reuse_model(self, create):
        create.return_value.transcribe.return_value = ([Mock(text="Тест.")], None)
        engine = STT(device="cpu")
        self.assertEqual(engine.transcribe(np.empty(0)), "")
        create.assert_not_called()
        for _ in range(2):
            self.assertEqual(engine.transcribe(np.ones(RATE)), "Тест.")
        create.assert_called_once()

    @patch("jane.voice.stt.ctranslate2.get_cuda_device_count", return_value=1)
    @patch("jane.voice.stt.WhisperModel")
    def test_gpu_fallback_during_iteration(self, create, _count):
        def fail():
            raise RuntimeError("CUDA out of memory")
            yield
        create.return_value.transcribe.side_effect = [(fail(), None), ([Mock(text="Да.")], None)]
        stt = STT()
        self.assertEqual(stt.transcribe(np.ones(RATE)), "Да.")
        self.assertEqual(stt.device, "cpu")


if __name__ == "__main__":
    unittest.main()
