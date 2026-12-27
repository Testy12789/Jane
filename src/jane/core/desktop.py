"""Fixed local actions. Never interpret model output as a system command."""

from dataclasses import dataclass
from datetime import datetime, timedelta
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

from jane.core.phrases import MONTHS, TIME, addressed, key
from jane.core.calculator import calculate
from jane.core.units import convert
from jane.core.planner import task_action
from jane.core.russian import duration_seconds

APPS = {
    "открой калькулятор": "Калькулятор",
    "запусти калькулятор": "Калькулятор",
    "открой проводник": "Файловый менеджер",
    "открой файловый менеджер": "Файловый менеджер",
}
TIMER = re.compile(r"^(?:(?:(?:поставь|установи|запусти|включи) )?таймер(?: на)?|засеки)(?: |$)")
DAYS = "понедельник вторник среда четверг пятница суббота воскресенье".split()
DAY_OFFSETS = {"позавчера": -2, "вчера": -1, "сегодня": 0, "завтра": 1, "послезавтра": 2}
CALENDAR = re.compile(
    r"(?:какой|какая|какое|назови|скажи)(?: (вчера|сегодня|завтра|послезавтра|позавчера))? "
    r"(?:(?:будет|был|была|было) )?(день(?: недели)?|дат[ау]|число)"
    r"(?: (вчера|сегодня|завтра|послезавтра|позавчера))?"
)


def duration(phrase):
    match = TIMER.match(phrase)
    if not match:
        raise ValueError("Пример — «таймер на пять минут».")
    return duration_seconds(phrase[match.end():])


def calendar_reply(command, now=None):
    now = now or datetime.now()
    if command in {"какой сейчас год", "какой сегодня год", "какой год"}:
        return str(now.year)
    command = re.sub(r"[,.?!]+\s+", " ", command)
    if command in TIME | {"скажи время", "сколько сейчас времени", "который сейчас час"}:
        return now.strftime("Сейчас %H:%M.")
    if command in {"сегодняшняя дата", "скажи сегодняшнюю дату", "назови сегодняшнюю дату",
                   "какая сейчас дата", "сегодня какое число", "сегодня какая дата"}:
        command = "какая сегодня дата"
    match = CALENDAR.fullmatch(command)
    if match and not (match[1] and match[3]):
        relative = match[1] or match[3] or "сегодня"
        day = now + timedelta(days=DAY_OFFSETS[relative])
        return (f"{relative.capitalize()} {DAYS[day.weekday()]}, "
                f"{day.day} {MONTHS[day.month - 1]} {day.year} года.")


@dataclass
class Timer:
    deadline: float | None = None

    def start(self, seconds):
        self.deadline = time.monotonic() + seconds

    def remaining(self):
        if self.deadline is None:
            return None
        return max(0, math.ceil(self.deadline - time.monotonic()))

    def stop(self):
        self.deadline = None


def clock_text(seconds):
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return (f"{hours}:" if hours else "") + f"{minutes:02}:{seconds:02}"


def application(name):
    if name not in APPS.values():
        raise ValueError("Эта программа не поддерживается.")
    calculator = name == "Калькулятор"
    if sys.platform == "win32":
        base = Path(os.environ["SystemRoot"])
        path = base / ("System32/calc.exe" if calculator else "explorer.exe")
        if path.is_file():
            return [str(path)]
    elif sys.platform.startswith("linux"):
        if not calculator and shutil.which("xdg-open"):
            return [shutil.which("xdg-open"), str(Path.home())]
        if calculator:
            for app in ("gnome-calculator", "kcalc", "galculator", "mate-calc", "xcalc"):
                if path := shutil.which(app):
                    return [path]
    raise ValueError(f"{name} не найден на этом компьютере.")


def launch(name):
    subprocess.Popen(application(name), stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def local_action(text, *, now=None):
    """Parse only the draft submitted by the user, including reviewed dictation."""
    phrase = addressed(text)
    line = text if phrase is None else phrase
    if task := task_action(line, now):
        return task
    command = key(line)
    command = re.sub(r"^пожалуйста,?\s+|,?\s+пожалуйста$", "", command)
    if command in APPS:
        return "launch", APPS[command]
    if command in {"что ты умеешь", "чем ты можешь помочь", "помощь", "твои возможности"}:
        return "help", ("Я могу считать, переводить единицы, запоминать факты и вести заметки и задачи. "
                        "Попробуй «Переведи 72 км/ч в м/с» или «Прочитай последнюю заметку». "
                        "В окне можно расшифровать запись, поставить таймер и найти другие команды по F1.")
    if command in {"останови таймер", "отмени таймер", "сбрось таймер"}:
        return "stop", None
    if command in {"сколько осталось на таймере", "сколько времени осталось", "покажи таймер",
                   "сколько осталось до конца таймера", "статус таймера"}:
        return "timer_status", None
    if TIMER.match(command):
        return "timer", duration(command)
    if response := calendar_reply(command, now):
        return "reply", response
    if result := convert(line):
        return "convert", result
    if result := calculate(command):
        return "calc", result
    if re.match(r"^не (?:надо |нужно )?(откр|запус|включ|став|сохра|запис|удал|добав|напом|устан)", command):
        return "reply", "Хорошо, ничего не меняю."
    if re.match(r"^(открой|запусти|выполни|удали|выключи|перезагрузи)\b", command):
        return "reply", "Я могу открыть калькулятор или файловый менеджер. Другие системные команды недоступны."
    return None
