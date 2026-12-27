"""Explicit local facts. The language model can read facts, never write them."""

from dataclasses import dataclass
import re

from jane.core.phrases import key, normalize

SAVE = re.compile(r"^(?:запомни|сохрани факт|/remember)(?=$|[\s,:])[\s,:]*(?:что\s+)?", re.I)
ASK = re.compile(r"^(?:напомни(?: мне)?|/get)\s+(.+)$", re.I)
FORGET = re.compile(r"^(?:забудь(?: факт)?|/forget)\s+(.+)$", re.I)
LIST = {"/memory", "моя память", "покажи память", "что ты обо мне помнишь",
        "что ты помнишь обо мне", "что ты знаешь обо мне", "покажи факты"}
PREFERENCE = re.compile(
    r"^(?:какой|какая|какое|как(?:ой)? называется)(?: у меня)? "
    r"(?:мой|моя|мое|у меня) (.+)$"
)
SHORTCUTS = {
    "как меня зовут": "имя", "какое у меня имя": "имя", "мое имя": "имя",
    "где я живу": "город", "в каком городе я живу": "город",
    "как называется мой проект": "название проекта", "как называется наш проект": "название проекта",
    "какая тема моего проекта": "тема проекта", "как называется моя школа": "школа",
}
PATTERNS = [
    (re.compile(r"^(?:меня зовут|моё имя|мое имя)\s+(?:[-–—]\s+)?(.+)$", re.I), "имя"),
    (re.compile(r"^я живу (?:в|во)\s+(.+)$", re.I), "город"),
    (re.compile(r"^(?:мой |наш )?проект называется\s+(.+)$", re.I), "название проекта"),
    (re.compile(r"^(?:мой |моя |моё |мое )?(любим(?:ый|ое|ая) [а-яё-]+|город|школа|класс|"
                r"язык|имя|тема проекта|название проекта)\s+(?:это\s+|[-–—]\s+)?(.+)$", re.I), None)
]
EXAMPLE = "Скажи «запомни, что меня зовут Ира» или введи «запомни тема = голосовой помощник»."
SENSITIVE = re.compile(r"\b(?:парол\w*|пин[- ]?код\w*|секретн\w* ключ\w*|токен\w*|"
                       r"api[- _]?key|password|bearer)\b|(?:\d[ -]?){13,19}\b", re.I)


@dataclass(frozen=True)
class Fact:
    kind: str
    name: str = ""
    value: str = ""
    explicit: bool = True


def validate(name, value):
    name = normalize(name)
    value = value.strip()
    if not 1 <= len(name) <= 48 or not 1 <= len(value) <= 240 or "\x00" in name + value:
        raise ValueError("Укажи название до 48 символов и значение до 240 символов.")
    if SENSITIVE.search(name + " " + value):
        raise ValueError("Не сохраняй пароли, ключи или платёжные данные в памяти Jane.")
    return name, value


def _name(text):
    text = key(text)
    if text in SHORTCUTS:
        return SHORTCUTS[text]
    return re.sub(r"^(?:мой|моё|мое|моя|мою|наш|наше|наша) ", "", text)


def parse(text):
    line = " ".join(text.split())
    command = key(line)
    if command in LIST:
        return Fact("list")
    if match := SAVE.match(line):
        rest = line[match.end():]
        if not rest:
            raise ValueError(EXAMPLE)
        explicit = re.fullmatch(r"(.{1,48}?)(\s*[:=]\s*|\s+[—–-]\s+)(.+)", rest)
        if explicit:
            name, sep, value = explicit.groups()
            if line.startswith("/remember"):
                return Fact("set", *validate(name, value))
            if sep.strip() in {"-", "—", "–"}:
                return Fact("set", *validate(_name(name), value.rstrip(".!?")), explicit=False)
            return Fact("set", *validate(_name(name), value))
        for pattern, name in PATTERNS:
            if parsed := pattern.fullmatch(rest.rstrip(".!?")):
                if name is None:
                    name, value = parsed.groups()
                else:
                    value = parsed[1]
                return Fact("set", *validate(name, value), explicit=False)
        raise ValueError(EXAMPLE)
    if match := FORGET.fullmatch(line):
        return Fact("forget", normalize(match[1]) if line.startswith("/") else _name(match[1]))
    if match := ASK.fullmatch(line):
        if line.startswith("/get "):
            return Fact("get", normalize(match[1]))
        if re.match(r"^(?:через|в|завтра|послезавтра|сегодня)\b", match[1], re.I):
            return None
        return Fact("get", _name(match[1]))
    if command in SHORTCUTS:
        return Fact("get", SHORTCUTS[command], explicit=False)
    if match := PREFERENCE.fullmatch(command):
        return Fact("get", _name(match[1]), explicit=False)
    return None


def lookup(memory, fact):
    facts = memory.facts()
    if fact.kind == "list":
        return "\n".join(f"{k} = {v}" for k, v in sorted(facts.items())) or "Фактов нет."
    if fact.name in facts:
        return facts[fact.name]
    return "Такой записи нет." if fact.explicit else None
