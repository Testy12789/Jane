"""Run with uv run jane, or uv run jane --file voice.wav."""

import argparse
import os
from pathlib import Path
import sys
import time

import sounddevice as sd
from yaml import safe_load

from jane.voice.speech import listen, level, read_wav
from jane.voice.stt import STT
from jane.voice.vad import RATE, Recorder, detector, trim


def main():
    parser = argparse.ArgumentParser(description="Jane — распознавание русской речи")
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("config.yaml"))
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--file", type=Path, help="обработать WAV без микрофона")
    modes.add_argument("--transcribe", type=Path, help="расшифровать аудиозапись до 5 минут")
    modes.add_argument("--devices", action="store_true", help="показать устройства")
    modes.add_argument("--loop", action="store_true", help="слушать до Ctrl+C")
    parser.add_argument("--mic", type=int, help="номер микрофона")
    parser.add_argument("--device", choices=["auto", "cuda", "cpu"])
    parser.add_argument("--model", default=os.environ.get("JANE_MODEL"), help="модель или папка")
    args = parser.parse_args()
    try:
        if args.devices:
            print(sd.query_devices())
            return 0
        config = safe_load(args.config.read_text(encoding="utf-8"))
        settings = config["audio"].copy()
        mic = settings.pop("device", None)
        if args.mic is not None:
            mic = args.mic
        detect = detector(config["vad"])
        recorder = Recorder(detect, **settings)
        options = config["stt"].copy()
        if args.device:
            options["device"] = args.device
        if args.model:
            options["model"] = args.model
        stt = STT(**options)
        if args.transcribe:
            from jane.voice.recordings import transcribe_file
            result = transcribe_file(args.transcribe, detect, stt,
                                     lambda line: print(line, file=sys.stderr, flush=True))
            print(result.text)
            return 0
        while True:
            if args.file:
                data = read_wav(args.file)
                audio = trim(data, detect, round(RATE * recorder.padding_seconds))
            else:
                audio = listen(recorder, mic)
                if recorder.reason == "limit":
                    print("Достигнут лимит записи. Фраза могла оборваться.", file=sys.stderr)
            start = time.perf_counter()
            text = stt.transcribe(level(audio))
            if text:
                print(text, flush=True)
                elapsed = time.perf_counter() - start
                print(f"Звук {len(audio)/RATE:.2f} с, обработка {elapsed:.2f} с "
                      f"({stt.device})", file=sys.stderr)
            else:
                print("Речь не распознана. Повторите фразу.", file=sys.stderr)
            if not args.loop:
                return 0
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, KeyError, RuntimeError, sd.PortAudioError) as exc:
        print(f"Ошибка Jane: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
