"""State machine for a user-started, foreground conversation.

No storage, network calls or hardware access. A turn returns at most one action.
Only an explicit confirmation can release a pending write to the desktop.
"""

from dataclasses import dataclass
from datetime import datetime
import re
import time

from jane.core.desktop import local_action
from jane.core.calculator import calculate
from jane.core import facts
from jane.core.phrases import MONTHS, NOTE, READ, STOP, addressed, key
from jane.core.planner import Draft, REMIND, TASK, parse_when
from jane.core.russian import duration_seconds, human_duration
from jane.llm import web
from jane.voice.tts import spoken_text

YES = {"да", "подтверждаю", "сохрани", "согласен", "согласна"}
BYE = STOP | {"конец разговора", "заверши разговор", "отключи микрофон"}
FORBIDDEN = re.compile(r"^(?:удали|забудь|очисти|запусти команду|отметь|исправь)\b", re.I)


@dataclass(frozen=True)
class Step:
    kind: str
    value: object = None
    heard: str = ""


class Session:
    def __init__(self):
        self.pending = None
        self.relative_delay = None
        self.follow = False
        self.clarify = None
        self.misses = 0

    @property
    def waiting_for_name(self):
        return not self.pending and not self.follow

    def _confirm(self, kind, value, preview, line):
        if len(preview) > 300 or spoken_text(preview) != preview:
            return Step("review", "Проверь текст в поле ввода и отправь его вручную.", line)
        self.pending = Step(kind, value)
        return Step("say", preview + " Скажи «подтверждаю» или «отмена».", line)

    def _question(self, kind, prompt, line):
        self.follow = True
        self.clarify = (kind, line)
        return Step("say", prompt + " Можно ответить без имени или сказать «отмена».", line)

    def _complete(self, kind, original, reply):
        """One clarification, constrained to the original intent. No open command routing."""
        command = key(reply)
        if (not command or command in YES | {"нет", "отмени", "отмена", "не надо"}
                or reply.startswith("/") or re.match(r"^не\s", command)):
            return Step("say", "Отменено.")
        if kind == "calc":
            result = calculate(command)
            return Step("say", result.answer() if result else "Не разобрала пример. Введи его цифрами.", reply)
        if kind == "timer":
            seconds = duration_seconds(command.removeprefix("на "))
            return self._confirm("timer", seconds, "Поставить таймер на " + human_duration(seconds) + "?", reply)
        if kind in {"note", "task", "remind"}:
            return self._request(original.rstrip(" .!?,:…") + " " + reply)
        return Step("say", "Отменено.")

    def advance(self, transcript):
        raw = (transcript or "").strip()
        line = addressed(raw)
        if key(line) in BYE or (not self.waiting_for_name and key(raw) in BYE):
            self.pending = None
            self.follow = False
            self.clarify = None
            return Step("end", "Разговор завершён.")
        if self.pending:
            action, self.pending = self.pending, None
            delay, self.relative_delay = self.relative_delay, None
            if key(raw) in YES:
                if delay is not None and action.kind == "task":
                    return Step("task", Draft(action.value.title, int(time.time()) + delay), raw)
                return Step(action.kind, action.value, raw)
            return Step("say", "Отменено.")
        if self.follow:
            self.follow = False
            slot, self.clarify = self.clarify, None
            if slot and line is None:
                try:
                    return self._complete(*slot, raw)
                except ValueError as exc:
                    return Step("say", str(exc), raw)
            if line is None:
                line = raw or None
        if line is None:
            self.misses += 1
            if self.misses >= 3:
                return Step("end", "Три раза не услышала обращение. Микрофон выключен.")
            return Step("listen")
        self.misses = 0
        if not key(line):
            self.follow = True
            return Step("say", "Слушаю.")
        try:
            return self._request(line)
        except ValueError as exc:
            if re.match(r"^(?:сколько будет|чему равно|посчитай|вычисли)\b", key(line)) and (
                    "не разобрала" in str(exc).casefold() or "не уверена" in str(exc).casefold()):
                return self._question("calc", "Не уверена в числе. Повтори весь пример.", line)
            return Step("say", str(exc), line)

    def _request(self, line):
        self.relative_delay = None
        command = key(line)
        if line.startswith("/") or FORBIDDEN.match(command):
            return Step("say", "Для этого действия используй клавиатуру.", line)
        if command in {"повтори", "повтори ответ", "повтори последний ответ"}:
            return Step("repeat", heard=line)
        if note := NOTE.match(line):
            title = line[note.end():].strip()
            if not key(title):
                return self._question("note", "Что записать в заметку?", line)
            if len(title) > 220 or spoken_text(title) != title:
                return Step("review", "Проверь текст перед сохранением заметки.", line)
            return self._confirm("note", title, f"Сохранить заметку? {title.rstrip('.!?')}.", line)
        if command in READ:
            return Step("last_note", heard=line)
        if command in {"таймер", "поставь таймер", "поставь таймер на", "засеки", "запусти таймер"}:
            return self._question("timer", "На сколько поставить таймер?", line)
        if TASK.fullmatch(command):
            return self._question("task", "Какую задачу добавить?", line)
        started = int(time.time())
        if match := REMIND.match(command):
            _, tail = parse_when(command[match.end():], datetime.fromtimestamp(started))
            if not key(tail):
                return self._question("remind", "О чём напомнить?", line)
        action = local_action(line, now=datetime.fromtimestamp(started))
        if action:
            kind, value = action
            if kind == "launch":
                return Step("review", "Для запуска программы проверь команду и нажми «Отправить».", line)
            if kind in {"add_task", "remind"}:
                assert isinstance(value, Draft)
                when = ""
                if value.due is not None and re.match(
                        r"^(?:напомни(?: мне)?|(?:создай|поставь) напоминание),? через ", command):
                    self.relative_delay = value.due - started
                    when = " через " + human_duration(self.relative_delay)
                elif value.due is not None:
                    date = datetime.fromtimestamp(value.due)
                    clock = date.strftime("%H:%M:%S" if date.second else "%H:%M")
                    when = f" на {date.day} {MONTHS[date.month-1]} {date.year} года в {clock}"
                else:
                    self.relative_delay = None
                preview = f"Создать задачу{when}? {value.title.rstrip('.!?')}."
                return self._confirm("task", value, preview, line)
            if kind == "timer":
                return self._confirm("timer", value, "Поставить таймер на " + human_duration(value) + "?", line)
            if kind == "stop":
                return self._confirm("stop", None, "Остановить таймер?", line)
            if kind in {"calc", "convert"}:
                return Step("say", value.answer(), line)
            if kind in {"timer_status", "list_tasks"}:
                return Step(kind, value, line)
            if kind in {"reply", "help"}:
                return Step("say", value, line)
            return Step("say", "Эту команду можно выполнить в окне Jane.", line)
        fact = facts.parse(line)
        if fact:
            if fact.kind == "set":
                return self._confirm("fact", fact, f"Запомнить? {fact.name} — {fact.value.rstrip('.!?')}.", line)
            if fact.kind == "get":
                return Step("lookup", fact, line)
            return Step("say", "Для просмотра и удаления фактов открой вкладку «Память».")
        if "заметк" in command or command.startswith(("напомни", "запомни")):
            return Step("review", "Проверь команду перед сохранением или чтением.", line)
        if web.route(line):
            return Step("review", "Для поиска проверь текст и нажми «Искать в сети».", line)
        return Step("ask", line, line)
