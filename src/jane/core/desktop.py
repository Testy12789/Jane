"""Fixed local actions. Never interpret model output as a system command."""

from dataclasses import dataclass
from datetime import datetime
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

from jane.voice.dialogue import MONTHS, TIME, addressed, key

APPS = {
    "открой калькулятор": "Калькулятор",
    "запусти калькулятор": "Калькулятор",
    "открой проводник": "Файловый менеджер",
    "открой файловый менеджер": "Файловый менеджер",
}
TIMER = re.compile(
    r"(?:(?:поставь|установи|запусти) )?таймер(?: на)? ([0-9]{1,4}) "
    r"(с|сек|секунд[уы]?|мин|минут[уы]?|ч|час|часа|часов)"
)


def duration(phrase):
    match = TIMER.fullmatch(phrase)
    if not match:
        raise ValueError("Например, «Таймер на 5 минут». Укажите число цифрами.")
    seconds = int(match[1]) * {"с": 1, "м": 60, "ч": 3600}[match[2][0]]
    if not 1 <= seconds <= 86400:
        raise ValueError("Задайте время от одной секунды до 24 часов.")
    return seconds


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


def local_action(text):
    """Parse only the draft submitted by the user, including reviewed dictation."""
    phrase = addressed(text)
    command = key(text if phrase is None else phrase)
    if command in APPS:
        return "launch", APPS[command]
    if command in {"останови таймер", "отмени таймер", "сбрось таймер"}:
        return "stop", None
    if re.match(r"^(?:(?:поставь|установи|запусти) )?таймер\b", command):
        return "timer", duration(command)
    if command in TIME:
        return "reply", datetime.now().strftime("Сейчас %H:%M.")
    if command in {"какая сегодня дата", "какое сегодня число", "сегодняшняя дата"}:
        today = datetime.now()
        return "reply", f"Сегодня {today.day} {MONTHS[today.month - 1]} {today.year} года."
    if re.match(r"^(открой|запусти|выполни|удали|выключи|перезагрузи)\b", command):
        return "reply", "Я могу открыть калькулятор или файловый менеджер. Другие системные команды недоступны."
    return None
