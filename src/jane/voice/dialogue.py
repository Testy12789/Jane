"""A foreground, turn-based voice session. No background microphone thread."""

from jane.core.phrases import NOTE, READ, STOP, addressed, key
from jane.core.desktop import calendar_reply
from jane.voice.tts import spoken_text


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


async def talk(memory, capture, say, answer, *, listen_command=None):
    """Only one unaddressed turn after the name alone or a confirmation prompt."""
    misses = 0
    while misses < 3:
        line = addressed((listen_command or capture)())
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
        elif response := calendar_reply(command):
            say(response)
        else:
            say(await answer(line))
    print("Три раза не услышала обращение.")
