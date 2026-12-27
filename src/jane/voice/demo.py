"""Exercise the real voice pipeline in memory, without opening audio devices."""

import asyncio
from contextlib import closing

import numpy as np

from jane.core.context import Memory
from jane.llm.chat import voice_engine
from jane.voice.dialogue import talk
from jane.voice.speech import InputFilter, level
from jane.voice.tts import Piper
from jane.voice.vad import BLOCK


async def demo():
    voice = Piper.discover()
    recorder, _, stt = voice_engine()
    phrases = iter([
        "Джейн, запиши в заметки проверить микрофон.",
        "Подтверждаю.",
        "Джейн, прочитай последнюю заметку.",
        "Джейн, запиши в заметки отменить встречу.",
        "Отмена.",
        "Джейн, стоп.",
    ])
    replies = []

    def capture():
        phrase = next(phrases, None)
        if phrase is None:
            raise RuntimeError("Не распознана команда остановки.")
        pcm = voice.synthesize(phrase)
        samples = np.frombuffer(pcm, "<i2").astype("float32") / 32768
        data = InputFilter(voice.rate).apply(samples)
        data = np.pad(data, (3 * BLOCK, 10 * BLOCK))
        audio = recorder.capture(data[i:i + BLOCK] for i in range(0, len(data), BLOCK))
        text = stt.transcribe(level(audio), commands=phrase.startswith("Джейн"))
        print(f"Фраза     {phrase}\nWhisper   {text}", flush=True)
        return text

    def say(text):
        duration = len(voice.synthesize(text)) / (2 * voice.rate)
        replies.append(text)
        print(f"Jane      {text} ({duration:.1f} с)", flush=True)

    async def unexpected(text):
        raise RuntimeError(f"Вместо команды распознан вопрос «{text}».")

    print("Тест на синтетической речи. Микрофон и динамики не используются.")
    with closing(Memory(":memory:")) as memory:
        await talk(memory, capture, say, unexpected)
        saved = memory.notes()
        if (next(phrases, None) is not None or len(saved) != 1
                or "проверить микрофон" not in saved[0][1].casefold()
                or "Последняя заметка. " + saved[0][1] not in replies
                or "Отменено." not in replies or memory.turns()):
            raise RuntimeError("Сценарий не совпал с ожидаемым. Проверьте расшифровку выше.")
    print("Готово. Первая заметка сохранена и прочитана, вторая отменена. Тестовая база закрыта.")


if __name__ == "__main__":
    try:
        asyncio.run(demo())
    except (RuntimeError, ValueError, OSError) as exc:
        raise SystemExit(f"Проверка не пройдена. {exc}") from exc
