"""Mono input, high-pass filtering and conservative level adjustment."""

from math import gcd
import sys

import numpy as np
import sounddevice as sd
from scipy.io.wavfile import read
from scipy.signal import butter, resample_poly, sosfilt

from jane.voice.vad import BLOCK, RATE


class InputFilter:
    def __init__(self, source_rate):
        factor = gcd(source_rate, RATE)
        self.up, self.down = RATE // factor, source_rate // factor
        self.sos = butter(2, 70, "highpass", fs=RATE, output="sos")
        self.state = np.zeros((len(self.sos), 2))
        self.warned = False

    def apply(self, mono):
        samples = np.asarray(mono, dtype=np.float32)
        if not np.isfinite(samples).all():
            raise ValueError("Повреждённые аудиоданные")
        if not self.warned and len(samples) and np.mean(np.abs(samples) >= 0.999) > 0.005:
            print("Высокий уровень сигнала. Уменьшите усиление микрофона.", file=sys.stderr)
            self.warned = True
        if self.up != self.down:
            samples = resample_poly(samples, self.up, self.down)
        filtered, self.state = sosfilt(self.sos, samples, zi=self.state)
        return filtered.astype(np.float32)


def read_wav(path):
    rate, samples = read(path)
    if not len(samples):
        raise ValueError("Пустой WAV")
    if samples.dtype.kind in "iu":
        scale = 2 ** (samples.dtype.itemsize * 8 - 1)
        offset = scale if samples.dtype.kind == "u" else 0
        samples = (samples.astype(np.float32) - offset) / scale
    if samples.ndim == 2:
        samples = samples.mean(axis=1)
    return InputFilter(rate).apply(samples)


def level(samples):
    # Apply once per detected utterance, never increase gain in silent gaps.
    peak = float(np.max(np.abs(samples), initial=0))
    if peak == 0:
        return samples
    return samples * min(4.0, 0.95 / peak)


def listen(recorder, device=None, *, ready=None, cancelled=None, meter=None):
    info = sd.query_devices(device, "input")
    rate = int(info["default_samplerate"])
    size = round(rate * BLOCK / RATE)
    filt = InputFilter(rate)

    def blocks(stream):
        while True:
            if cancelled is not None and cancelled.is_set():
                return
            data, overflow = stream.read(size)
            if overflow:
                raise RuntimeError("Пропуск звука с микрофона. Повторите запись.")
            if meter is not None:
                # Only send an aggregate peak to Tk, never samples from the microphone.
                peak = float(np.max(np.abs(data), initial=0))
                meter(max(0.0, min(1.0, peak)))
            yield filt.apply(data[:, 0])[:BLOCK]

    with sd.InputStream(device=device, channels=1, samplerate=rate, dtype="float32") as stream:
        if ready:
            ready()
        else:
            print(f"Говорите ({info['name']})…", file=sys.stderr, flush=True)
        return recorder.capture(blocks(stream))
