"""Check input levels without saving microphone data."""

import argparse

import numpy as np
import sounddevice as sd


def main():
    parser = argparse.ArgumentParser(description="Тест уровня микрофона за 5 секунд")
    parser.add_argument("--mic", type=int)
    args = parser.parse_args()
    info = sd.query_devices(args.mic, "input")
    rate = int(info["default_samplerate"])
    print(f"Говорите пять секунд ({info['name']})…", flush=True)
    audio = sd.rec(5 * rate, samplerate=rate, channels=1, dtype="float32",
                   device=args.mic, blocking=True)
    print(f"RMS: {np.sqrt(np.mean(audio**2)):.4f}")
    print(f"Peak: {np.max(np.abs(audio)):.4f}")
    print(f"У предела или выше: {np.mean(np.abs(audio) >= .999):.2%}")


if __name__ == "__main__":
    main()
