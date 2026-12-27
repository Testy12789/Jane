"""Small Russian number grammar shared by timers, reminders and arithmetic."""

import re
from fractions import Fraction


def vocabulary(words, factor=1):
    return {word: n * factor for n, word in enumerate(words.split(), 1)}


SMALL = vocabulary(
    "один два три четыре пять шесть семь восемь девять десять одиннадцать двенадцать "
    "тринадцать четырнадцать пятнадцать шестнадцать семнадцать восемнадцать девятнадцать"
)
SMALL.update({"одна": 1, "одну": 1, "одно": 1, "две": 2})
TENS = vocabulary("десять двадцать тридцать сорок пятьдесят шестьдесят семьдесят восемьдесят девяносто", 10)
HUNDREDS = vocabulary("сто двести триста четыреста пятьсот шестьсот семьсот восемьсот девятьсот", 100)
HUNDREDS.update(vocabulary("ста двухсот трехсот четырехсот пятисот шестисот семисот восьмисот девятисот", 100))
SMALL.update(vocabulary("одного двух трех четырех пяти шести семи восьми девяти десяти"))
THOUSAND = {"тысяч", "тысяча", "тысячи", "тысячу"}
NUMERIC = re.compile(r"[0-9]{1,14}(?:[.,][0-9]{1,10})?")


def _group(tokens, i):
    """Read one group below a thousand, stopping before a second complete number."""
    total = 0
    if i < len(tokens) and tokens[i] in HUNDREDS:
        total = HUNDREDS[tokens[i]]
        i += 1
    if i < len(tokens) and tokens[i] in TENS and TENS[tokens[i]] >= 20:
        total += TENS[tokens[i]]
        i += 1
        if i < len(tokens) and 0 < SMALL.get(tokens[i], 100) < 10:
            total += SMALL[tokens[i]]
            i += 1
    elif i < len(tokens) and tokens[i] in SMALL:
        total += SMALL[tokens[i]]
        i += 1
    return total, i


def read_number(tokens, start=0):
    """Return (exact value, next index), or (None, start) for a non-number."""
    if start >= len(tokens):
        return None, start
    word = tokens[start]
    if NUMERIC.fullmatch(word):
        return Fraction(word.replace(",", ".")), start + 1
    if word in {"ноль", "нуль"}:
        return Fraction(0), start + 1
    if word in {"полтора", "полторы"}:
        return Fraction(3, 2), start + 1
    number, i = _group(tokens, start)
    if i < len(tokens) and tokens[i] in THOUSAND:
        tail, i = _group(tokens, i + 1)
        number = (number or 1) * 1000 + tail
    return (Fraction(number), i) if i > start else (None, start)


def plural(number, forms):
    """Choose one of three Russian word forms for an integer."""
    n = abs(number)
    return forms[2 if 11 <= n % 100 <= 14 else 0 if n % 10 == 1 else 1 if 2 <= n % 10 <= 4 else 2]


UNITS = (
    (604800, ("неделя", "недели", "недель"), {"неделю"}),
    (86400, ("день", "дня", "дней"), {"сутки", "д"}),
    (3600, ("час", "часа", "часов"), {"ч"}),
    (60, ("минута", "минуты", "минут"), {"мин", "м", "минуту", "минутку"}),
    (1, ("секунда", "секунды", "секунд"), {"с", "сек", "секунду", "секундочку"}),
)
SCALES = {word: scale for scale, forms, extra in UNITS for word in (*forms, *extra)}
FRACTIONS = {"полчаса": 1800, "полминуты": 30, "четверть часа": 900, "полтора часа": 5400}
DURATION_HINT = "Скажи, например, «таймер на две минуты и десять секунд»."


def duration_prefix(words):
    """Parse descending units and return unconsumed words for a reminder title."""
    total = Fraction(0)
    index = 0
    last = 604801
    while index < len(words):
        start = index
        if index and words[index] == "и":
            index += 1
        if index == len(words):
            return int(total), start
        phrase = " ".join(words[index:index+2])
        short = words[index]
        if phrase in FRACTIONS or short in FRACTIONS:
            unit = phrase if phrase in FRACTIONS else short
            value = FRACTIONS[unit]
            scale = 60 if value < 60 else 3600
            index += len(unit.split())
        else:
            amount, end = read_number(words, index)
            if amount is None:
                amount = Fraction(1)
            halves = words[end:end+2] == ["с", "половиной"]
            if halves:
                end += 2
            if end >= len(words) or words[end] not in SCALES:
                index = start
                break
            scale = SCALES[words[end]]
            value = (amount + (Fraction(1, 2) if halves else 0)) * scale
            index = end + 1
            if not halves and words[index:index+2] == ["с", "половиной"]:
                value += Fraction(scale, 2)
                index += 2
        if scale >= last or value <= 0 or value % 1:
            raise ValueError(DURATION_HINT)
        last = scale
        total += value
    if not total:
        raise ValueError(DURATION_HINT)
    return int(total), index


def duration_seconds(text, maximum=86400):
    phrase = re.sub(r"(?<=\d)(?=[а-я])", " ", text.strip().casefold())
    words = phrase.replace("пол часа", "полчаса").replace("пол минуты", "полминуты").replace(", ", " ").split()
    seconds, end = duration_prefix(words)
    if end != len(words):
        raise ValueError(DURATION_HINT)
    if seconds > maximum:
        raise ValueError("Для таймера нужно время от одной секунды до 24 часов.")
    return seconds


def human_duration(seconds, *, accusative=True):
    parts = []
    for scale, forms, _ in UNITS:
        n, seconds = divmod(seconds, scale)
        if n:
            word = plural(n, forms)
            if accusative and n % 10 == 1 and n % 100 != 11 and scale in {604800, 60, 1}:
                word = word[:-1] + ("ю" if scale == 604800 else "у")
            parts.append(f"{n} {word}")
    return " ".join(parts) or "0 секунд"
