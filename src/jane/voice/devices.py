"""Audio device selection. Never substitute a different mic for a missing selection."""

import json
import numpy as np
import sounddevice as sd


def inputs():
    apis = sd.query_hostapis()
    found = []
    for index, info in enumerate(sd.query_devices()):
        if info["max_input_channels"] < 1:
            continue
        name = info["name"]
        host = apis[info["hostapi"]]["name"]
        identity = json.dumps([host, name], ensure_ascii=False)
        found.append((identity, f"{name} · {host}", index))
    return found


def resolve(identity, default=None):
    if not identity:
        return default
    matches = [index for value, _, index in inputs() if value == identity]
    if len(matches) != 1:
        raise ValueError("Не удалось однозначно определить выбранный микрофон. Проверь настройки Jane.")
    return matches[0]


def check_signal(device, cancelled, meter):
    """Three seconds of input levels only. Keep neither a waveform nor a transcript."""
    if cancelled.is_set():
        return None
    rate = int(sd.query_devices(device, "input")["default_samplerate"])
    size = max(1, rate // 10)
    high = signal = 0
    if cancelled.is_set():
        return None
    with sd.InputStream(device=device, channels=1, samplerate=rate, dtype="float32") as stream:
        for _ in range(30):
            if cancelled.is_set():
                return None
            data, skipped = stream.read(size)
            if skipped:
                raise RuntimeError("При записи потеряны данные. Повтори проверку.")
            peak = float(np.max(np.abs(data), initial=0))
            meter(min(1.0, peak))
            high += peak > .995
            signal += peak > .01
    if high >= 2:
        return "Сигнал достигает предела. Отодвинь микрофон или снизь усиление."
    if signal < 2:
        return "Сигнал очень слабый. Проверь выбранный микрофон и повтори."
    return "Микрофон передаёт звук. Для проверки речи попробуй диктовку."
