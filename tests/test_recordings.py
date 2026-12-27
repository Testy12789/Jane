from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np
from scipy.io.wavfile import write

from jane.core.cancellation import Cancellation, Cancelled, current
from jane.voice import recordings
from jane.voice.vad import RATE


class RecordingTests(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/"пример.WAV"

    def test_decode_stereo_at_44100_and_normalise_rate(self):
        tone = (np.sin(2*np.pi*440*np.arange(44100)/44100)*16384).astype("int16")
        write(self.path, 44100, np.stack((tone, tone), axis=1))
        audio = recordings.decode(self.path)
        self.assertEqual(audio.shape, (RATE,))
        self.assertAlmostEqual(float(np.std(audio)), .354, places=2)

    def test_check_both_file_size_and_decoded_samples(self):
        write(self.path, RATE, np.zeros(RATE, dtype="int16"))
        with patch.object(recordings, "MAX_BYTES", 500), self.assertRaisesRegex(ValueError, "МБ"):
            recordings.decode(self.path)
        with patch.object(recordings, "MAX_SAMPLES", 500), self.assertRaisesRegex(ValueError, "минут"):
            recordings.decode(self.path)

    def test_missing_and_invalid_input(self):
        self.path.write_bytes(b"not audio")
        for p in (self.path, self.path.with_suffix(".m3u8"), self.path.parent, self.path.with_suffix(".ogg")):
            with self.subTest(path=p), self.assertRaises(ValueError):
                recordings.decode(p)

    def test_silence_skips_model(self):
        write(self.path, RATE, np.zeros(RATE, dtype="int16"))
        stt = Mock()
        with self.assertRaisesRegex(ValueError, "не обнаружена"):
            recordings.transcribe_file(self.path, lambda _: [], stt)
        stt.transcribe.assert_not_called()

    def test_long_speech_split_without_losing_or_duplicating_samples(self):
        audio = np.ones(72 * RATE, dtype="float32")
        audio[21*RATE:22*RATE] = 0
        parts = list(recordings.ranges(audio, [dict(start=0, end=len(audio))]))
        self.assertTrue(21*RATE <= parts[0][1] <= 22*RATE)
        self.assertTrue(all(0 < right-left < 24*RATE for left, right in parts))
        self.assertEqual(parts[0][0], 0)
        self.assertEqual(parts[-1][1], len(audio))
        self.assertTrue(all(a[1] == b[0] for a, b in zip(parts, parts[1:])))

    def test_pause_boundary_and_missing_transcript(self):
        spans = [dict(start=i*RATE, end=(i+1)*RATE) for i in [0, 2, 7]]
        stt = Mock()
        stt.transcribe.side_effect = ("Джейн, запиши в заметки тест.", "")
        with patch.object(recordings, "decode", return_value=np.ones(RATE * 10)):
            result = recordings.transcribe_file(self.path, lambda x: spans, stt)
        self.assertEqual(result.missed, 1)
        self.assertEqual(result.seconds, 10)
        self.assertIn("не удалось", result.text.lower())
        self.assertIn("заметки", result.text)
        self.assertEqual(stt.transcribe.call_count, 2)
        for args in stt.transcribe.call_args_list:
            self.assertFalse(args.kwargs["commands"])

    def test_stop_does_not_decode_remaining_sections(self):
        stop = Cancellation()
        token = current.set(stop)
        self.addCleanup(current.reset, token)
        spans = [dict(start=0, end=RATE), dict(start=4*RATE, end=5*RATE)]
        stt = Mock()
        stt.transcribe.side_effect = lambda *_, **kw: stop.set() or "готово"
        with patch.object(recordings, "decode", return_value=np.ones(RATE * 5)), self.assertRaises(Cancelled):
            recordings.transcribe_file(self.path, lambda x: spans, stt)
        stt.transcribe.assert_called_once()
