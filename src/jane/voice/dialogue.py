"""A foreground, turn-based voice session. No background microphone thread."""

import re
from datetime import datetime

from jane.core.context import normalize
from jane.voice.tts import spoken_text

NAME = re.compile(r"^(джейн|jane|джин)(?=$|[\s,.:;!?…—-])[\s,.:;!?…—-]*", re.I)
NOTE = re.compile(r"^(?:запиши|сохрани|добавь|создай)(?: в заметк[ие]| заметку)(?=$|[\s,.:!?—-])[\s,.:!?—-]*", re.I)
READ = {"прочитай последнюю заметку", "последняя заметка", "прочитай заметку"}
STOP = {"стоп", "выход", "хватит", "закончи разговор", "остановись"}
TIME = {"сколько времени", "который час", "сколько сейчас времени"}
MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()


def key(text):
    return normalize(text or "").strip(" .,!?:;…—-")


def addressed(text):
    text = (text or "").strip()
    match = NAME.match(text)
    if not match:
        return None
    line = text[match.end():]
    # Whisper sometimes hears «Джин». Allow that only for fixed local phrases.
    if match[1].casefold() == "джин" and not (NOTE.match(line) or key(line) in READ | STOP | TIME):
        return None
    return line


def save_note(memory, body, capture, say):
    # Never ask for a decision on a shortened or filtered preview.
    if not body or len(body) > 220 or spoken_text(body) != body:
        say("Продиктуй короткую заметку без ссылок или введи её командой на клавиатуре.")
        return
    preview = body if body.endswith((".", "!", "?")) else body + "."
    say(f"Записать в заметки? {preview} Скажи «подтверждаю» или «отмена».")
    reply = capture()
    if key(reply) in STOP or key(addressed(reply)) in STOP:
        return True
    if key(reply) in {"да", "подтверждаю", "сохрани"}:
        memory.add_note(body)
        say("Заметка сохранена.")
    else:
        say("Отменено.")


async def talk(memory, capture, say, answer):
    """Only one unaddressed turn after the name alone or a confirmation prompt."""
    misses = 0
    while misses < 3:
        line = addressed(capture())
        if line == "":
            say("Слушаю.")
            follow = capture()
            line = addressed(follow)
            if line is None:
                line = follow
        if not key(line):
            misses += 1
            continue
        misses = 0
        print("Вы:", line)
        command = key(line)
        if command in STOP:
            return
        note = NOTE.match(line)
        if note:
            if save_note(memory, line[note.end():].strip(), capture, say):
                return
        elif command in READ:
            notes = memory.notes(1)
            say("Последняя заметка. " + notes[0][1] if notes else "Заметок пока нет.")
        elif "заметк" in command or line.startswith("/"):
            say("Для записи скажи «Джейн, запиши в заметки» и текст. Остальные команды доступны с клавиатуры.")
        elif command in TIME:
            say(datetime.now().strftime("Сейчас %H:%M."))
        elif command in {"какая сегодня дата", "какое сегодня число"}:
            today = datetime.now()
            say(f"Сегодня {today.day} {MONTHS[today.month - 1]} {today.year} года.")
        else:
            say(await answer(line))
    print("Три раза не услышала обращение.")
