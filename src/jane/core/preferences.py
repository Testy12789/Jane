"""Explicit, profile-local desktop preferences. Never added to model prompts as JSON."""

from dataclasses import asdict, dataclass
import json

STYLES = {
    "auto": ("По ситуации", ""),
    "brief": ("Коротко", "Дай прямой ответ в двух-трёх предложениях, если пользователь не попросил подробнее."),
    "study": ("Для учёбы", "Объясняй как ученику старших классов. Для задачи покажи формулу, "
              "подстановку чисел, единицы измерения и проверяемый ответ. Для понятия приведи короткий пример."),
    "detail": ("Подробно", "Для сложного вопроса начни с вывода, затем раскрой его по пунктам "
               "с примерами и существенными ограничениями."),
}


@dataclass(frozen=True)
class Preferences:
    style: str = "auto"
    speed: int = 100
    volume: int = 75
    microphone: str = ""
    pause_ms: int = 1150

    def __post_init__(self):
        if not isinstance(self.style, str) or self.style not in STYLES:
            raise ValueError("Выбери один из режимов ответа.")
        for n, low, high in ((self.speed, 75, 140), (self.volume, 10, 100), (self.pause_ms, 600, 2400)):
            if type(n) is not int or not low <= n <= high:
                raise ValueError("Проверь настройки голоса.")
        if not isinstance(self.microphone, str) or len(self.microphone) > 1024:
            raise ValueError("Выбери микрофон из списка.")
        if self.microphone:
            identity = json.loads(self.microphone)
            if (not isinstance(identity, list) or len(identity) != 2 or
                    any(not isinstance(s, str) or not s or "\0" in s for s in identity)):
                raise ValueError("Неверное имя микрофона.")

    def instruction(self, *, spoken=False):
        if spoken:
            return ("Ответ произносится вслух. Начни с сути, обычно достаточно одной-трёх коротких фраз. "
                    "Избегай таблиц, ссылок, кода и разметки, если их не попросили.")
        return STYLES[self.style][1]

    @classmethod
    def load(cls, memory):
        row = memory.db.execute("SELECT data FROM preferences WHERE profile=?", (memory.profile,)).fetchone()
        if row:
            try:
                return cls(**json.loads(row[0]))
            except (TypeError, ValueError):
                pass
        return cls()

    def save(self, memory):
        with memory.db:
            memory.db.execute("INSERT INTO preferences(profile,data) VALUES (?,?) "
                              "ON CONFLICT(profile) DO UPDATE SET data=excluded.data",
                              (memory.profile, json.dumps(asdict(self), ensure_ascii=False)))
