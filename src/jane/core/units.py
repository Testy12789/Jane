"""Exact conversions for common classroom quantities. No evaluation of user code."""

from dataclasses import dataclass
from fractions import Fraction
import re

from jane.core.calculator import Result
from jane.core.phrases import normalize
from jane.core.russian import plural, read_number


@dataclass(frozen=True)
class Unit:
    dimension: str
    symbol: str
    forms: tuple[str, str, str]
    scale: Fraction
    offset: Fraction

    def spoken(self, number):
        number = number.rstrip("…")
        if "," in number or "/" in number:
            return self.forms[1]
        return plural(int(number), self.forms)


ALIASES = {}
SYMBOLS = {}


def _unit(kind, symbol, factor, words, *aliases, offset=0):
    names = words.split()
    obj = Unit(kind, symbol, tuple(names[:3]), Fraction(factor), Fraction(offset))
    SYMBOLS[symbol] = obj
    for name in (symbol, *names, *aliases):
        ALIASES[normalize(name)] = obj
    return obj


def _metres(prefix, symbol, factor):
    nouns = [prefix + "метр" + suffix for suffix in ("", "а", "ов", "е", "ах", "ы")]
    _unit("длина", symbol, factor, " ".join(nouns))
    for exponent, adjective, sign in ((2, "квадратн", "²"), (3, "кубическ", "³")):
        endings = ("ый", "ых", "ых", "ом", "ых", "ые") if exponent == 2 else ("ий", "их", "их", "ом", "их", "ие")
        phrases = tuple(adjective + ending + " " + noun for ending, noun in zip(endings, nouns))
        item = Unit("площадь" if exponent == 2 else "объём", symbol + sign,
                    phrases[:3], Fraction(factor)**exponent, Fraction(0))
        SYMBOLS[item.symbol] = item
        short = "кв" if exponent == 2 else "куб"
        for name in (item.symbol, symbol + str(exponent), symbol + "^" + str(exponent),
                     short + ". " + symbol, short + " " + symbol, *phrases):
            ALIASES[name] = item


for _prefix, _symbol, _scale in (("милли", "мм", "0.001"), ("санти", "см", "0.01"),
                                  ("деци", "дм", "0.1"), ("", "м", 1), ("кило", "км", 1000)):
    _metres(_prefix, _symbol, _scale)

_unit("площадь", "га", 10000, "гектар гектара гектаров гектаре гектарах гектары")
_unit("объём", "л", "0.001", "литр литра литров литре литрах литры")
_unit("объём", "мл", "0.000001", "миллилитр миллилитра миллилитров миллилитре миллилитрах миллилитры")
_unit("масса", "мг", "0.000001", "миллиграмм миллиграмма миллиграммов миллиграмме миллиграммах миллиграммы")
_unit("масса", "г", "0.001", "грамм грамма граммов грамме граммах граммы", "гр")
_unit("масса", "кг", 1, "килограмм килограмма килограммов килограмме килограммах килограммы")
_unit("масса", "т", 1000, "тонна тонны тонн тонне тоннах тонну")
_unit("время", "мс", "0.001", "миллисекунда миллисекунды миллисекунд миллисекунде миллисекундах миллисекунду")
_unit("время", "с", 1, "секунда секунды секунд секунде секундах секунду", "сек")
_unit("время", "мин", 60, "минута минуты минут минуте минутах минуту")
_unit("время", "ч", 3600, "час часа часов часе часах часы")
_unit("время", "сут", 86400, "день дня дней дне днях дни сутки суток сутках")
_unit("время", "нед", 604800, "неделя недели недель неделе неделях неделю")
_unit("мощность", "Вт", 1, "ватт ватта ватт ватте ваттах ватты ваттов")
_unit("мощность", "кВт", 1000, "киловатт киловатта киловатт киловатте киловаттах киловатты киловаттов")
_unit("энергия", "Дж", 1, "джоуль джоуля джоулей джоуле джоулях джоули")
_unit("энергия", "кДж", 1000, "килоджоуль килоджоуля килоджоулей килоджоуле килоджоулях килоджоули")
_unit("давление", "Па", 1, "паскаль паскаля паскалей паскале паскалях паскали")
_unit("давление", "кПа", 1000, "килопаскаль килопаскаля килопаскалей килопаскале килопаскалях килопаскали")
_unit("напряжение", "В", 1, "вольт вольта вольт вольте вольтах вольты вольтов")
_unit("напряжение", "кВ", 1000, "киловольт киловольта киловольт киловольте киловольтах киловольты киловольтов")
_unit("ток", "А", 1, "ампер ампера ампер ампере амперах амперы амперов")
_unit("ток", "мА", "0.001", "миллиампер миллиампера миллиампер миллиампере миллиамперах миллиамперы миллиамперов")
_unit("сопротивление", "Ом", 1, "ом ома ом оме омах омы омов")
_unit("сопротивление", "кОм", 1000, "килоом килоома килоом килооме килоомах килоомы килоомов")
_unit("температура", "К", 1, "кельвин кельвина кельвинов кельвине кельвинах кельвины", "K")

for _unit_name, _degree, _end, _symbol, _factor, _offset in (
    ("скорость", "м", "в секунду", "м/с", 1, 0),
    ("скорость", "км", "в час", "км/ч", Fraction(5, 18), 0),
    ("температура", "градус", "Цельсия", "°C", 1, "273.15"),
    ("температура", "градус", "Фаренгейта", "°F", Fraction(5, 9), Fraction(45967, 180)),
):
    if _degree == "градус":
        _forms = "градус градуса градусов градусе градусах градусы".split()
    else:
        _forms = [("кило" if _degree == "км" else "") + word
                  for word in "метр метра метров метре метрах метры".split()]
    _phrases = tuple(word + " " + _end for word in _forms)
    _item = Unit(_unit_name, _symbol, _phrases[:3], Fraction(_factor), Fraction(_offset))
    SYMBOLS[_symbol] = _item
    for _alias in (*_phrases, _symbol):
        ALIASES[normalize(_alias)] = _item
    if _degree == "градус":
        _dative = "Цельсию" if _symbol == "°C" else "Фаренгейту"
        for _word in _forms:
            ALIASES[normalize(f"{_word} по {_dative}")] = _item
    else:
        ALIASES[_degree + " " + _end] = _item
ALIASES["°с"] = SYMBOLS["°C"]


def _number(value):
    return Result(value, "").formatted


def _exact(value):
    text = _number(value)
    return str(value) if text.endswith("…") else text


@dataclass(frozen=True)
class Conversion:
    amount: Fraction
    source: Unit
    target: Unit
    value: Fraction

    def answer(self, *, explain=False):
        result = _number(self.value)
        sign = "≈" if result.endswith("…") else "="
        start = _exact(self.amount)
        line = f"{start} {self.source.symbol} {sign} {result} {self.target.symbol}"
        if not explain or self.source == self.target:
            return line
        ratio = self.source.scale / self.target.scale
        shift = (self.source.offset - self.target.offset) / self.target.scale
        expr = start
        if ratio.numerator != 1:
            expr += f" × {ratio.numerator}"
        if ratio.denominator != 1:
            expr += f" ÷ {ratio.denominator}"
        if shift:
            expr += (" + " if shift > 0 else " − ") + _exact(abs(shift))
        return f"{line}\nРасчёт в {self.target.symbol} → {expr} {sign} {result}"


def _resolve(text):
    return ALIASES.get(re.sub(r"\s*([/°^])\s*", r"\1", normalize(text)))


def _quantity(text, implicit):
    raw = normalize(text).replace("−", "-")
    sign = -1 if raw.startswith(("-", "минус ")) else 1
    raw = re.sub(r"^(?:минус |плюс |[+-])\s*", "", raw)
    if match := re.match(r"^([0-9]{1,14}(?:[.,][0-9]{1,10}|/[0-9]{1,14})?)\s*([^\d\s].*)$", raw):
        if obj := _resolve(match[2]):
            try:
                return sign * Fraction(match[1].replace(",", ".")), obj
            except ZeroDivisionError as exc:
                raise ValueError("На ноль делить нельзя.") from exc
    words = raw.split()
    if words and words[0] in {"одном", "одной"}:
        words[0] = "один"
    number, end = read_number(words)
    if number is not None:
        if words[end:end+2] == ["с", "половиной"]:
            number += Fraction(1, 2)
            end += 2
        if obj := _resolve(" ".join(words[end:])):
            return sign * number, obj
    if implicit and (obj := _resolve(raw)):
        return Fraction(sign), obj


def _convert(quantity, target):
    number, source = quantity
    if source.dimension != target.dimension:
        raise ValueError(f"{source.symbol} и {target.symbol} измеряют разные величины. Проверь единицы.")
    canonical = number * source.scale + source.offset
    if source.dimension == "температура" and canonical < 0:
        raise ValueError("Температура ниже абсолютного нуля. Проверь исходное число.")
    return Conversion(number, source, target, (canonical - target.offset) / target.scale)


PREFIX = re.compile(r"^(?:переведи|перевести|вырази|пересчитай|конвертируй|сколько(?: будет)?|/convert)[\s,:]+")


def convert(text):
    if len(text) > 240:
        return None
    line = normalize(text).strip(" .?!")
    strict = line.partition(" ")[0] == "/convert"
    if " в " not in line and " во " not in line and "->" not in line and "→" not in line and not strict:
        return None
    if re.search(r"(?<![а-яА-Я])М(?:А|с|г)\b", text):
        raise ValueError("Уточни приставку словами. Пример — «250 миллиампер в амперах».")
    reverse = line.startswith("сколько ")
    start = PREFIX.match(line)
    body = line[start.end():] if start else line
    for separator in re.finditer(r"(?<!\S)(?:в|во)(?!\S)|->|→", body):
        left, right = body[:separator.start()], body[separator.end():]
        for src, dst in ((right, left), (left, right)) if reverse else ((left, right),):
            if (unit := _resolve(dst)) and (qty := _quantity(src, bool(start))):
                return _convert(qty, unit)
    if reverse and body.startswith("в "):
        for space in re.finditer(" ", body[2:]):
            if (unit := _resolve(body[space.end()+2:])) and (qty := _quantity(body[2:space.start()+2], True)):
                return _convert(qty, unit)
    if strict:
        raise ValueError("Пример — /convert 72 км/ч в м/с. Поддерживаются только известные единицы.")


def spoken_conversion(text):
    """Expand unit symbols for speech, only on the exact form produced above."""
    first = text.partition("\nРасчёт в ")[0]
    if len(first) > 160:
        return None
    match = re.fullmatch(r"(-?\d+(?:[,/]\d+)?) (\S+) ([=≈]) (-?\d+(?:,\d+)?…?) (\S+)", first)
    if not match or match[2] not in SYMBOLS or match[5] not in SYMBOLS:
        return None
    x, y = SYMBOLS[match[2]], SYMBOLS[match[5]]
    if x.dimension != y.dimension:
        return None
    sign = "это" if match[3] == "=" else "это примерно"
    return f"{match[1]} {x.spoken(match[1])} — {sign} {match[4].rstrip('…')} {y.spoken(match[4])}."
