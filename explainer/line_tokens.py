import re
import unicodedata
from dataclasses import dataclass
from itertools import takewhile
from typing import NamedTuple

from explainer.spoken_numbers import (
    NUMBER_WORDS,
    SCALE_LETTERS,
    SCALE_WORDS,
    NumberReader,
    decade_forms,
    digit_words,
    follows_number,
    fraction_forms,
    ordinal_words,
    plain_digits,
)

FILLERS = {"the", "a", "an", "of", "and"}
NEGATIONS = {"not", "no", "never", "nor", "neither", "none", "nothing", "nobody", "nowhere", "without"}

SYMBOLS = {
    "%": ("percent",),
    "+": ("plus",),
    "=": ("equals", "is", "is equal to", "equal to"),
    "≠": ("is not equal to", "not equal to", "does not equal", "is not"),
    "<": ("is less than", "less than", "is smaller than", "is under"),
    ">": ("is greater than", "greater than", "is more than", "is over"),
    "≤": ("is less than or equal to", "less than or equal to", "is at most"),
    "≥": ("is greater than or equal to", "greater than or equal to", "is at least"),
    "≈": ("is approximately", "approximately", "is about", "is roughly"),
    "×": ("times", "by"),
    "*": ("times",),
    "÷": ("divided by",),
    "−": ("minus", "negative"),
    "&": ("and",),
    "@": ("at",),
    "°": ("degrees",),
    "²": ("squared",),
    "³": ("cubed",),
}
CURRENCIES = {"$": ("dollars", "dollar"), "£": ("pounds", "pound"), "€": ("euros", "euro")}
BITS = {"Kb": "kilobit", "Mb": "megabit", "Gb": "gigabit", "Tb": "terabit"}
RATES = {
    "mph": "miles per hour",
    "kph": "kilometres per hour",
    "kmh": "kilometres per hour",
    "fps": "frames per second",
}
UNITS = {
    "h": "hour",
    "hr": "hour",
    "min": "minute",
    "mi": "mile",
    "kb": "kilobyte",
    "mb": "megabyte",
    "gb": "gigabyte",
    "tb": "terabyte",
    "ns": "nanosecond",
    "ms": "millisecond",
    "s": "second",
    "mm": "millimetre",
    "cm": "centimetre",
    "m": "metre",
    "km": "kilometre",
    "kg": "kilogram",
    "hz": "hertz",
    "ghz": "gigahertz",
    "mhz": "megahertz",
}
ABBREVIATIONS = {"dr": "doctor", "prof": "professor", "mr": "mister", "vs": "versus"}
CONTRACTED_NOT = {"can't": "can", "won't": "will", "shan't": "shall", "ain't": "is", "cannot": "can"}
ENDINGS = {"'re": "are", "'ve": "have", "'ll": "will", "'m": "am"}

PIECE = re.compile(
    r"(?P<price>(?<=[$£€])\d[\d,]*\.\d\d(?!\d|[kKMbBT]\b|\s*(?:thousand|[mbtr]+illion)))"
    r"|(?P<colon>(?<=\d):(?=\d))"
    r"|(?P<fraction>(?<![\d/])\d{1,2}/\d{1,3}(?![\d/]))"
    r"|(?P<ordinal>\d+(?:st|nd|rd|th)\b)"
    r"|(?P<decade>\b(?:(?:1[1-9]|20)\d|[2-9])0s\b)"
    r"|(?P<number>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d*\.\d+|\d+)"
    r"|(?P<word>[^\W\d_²³]+(?:'[^\W\d_²³]+)*)"
    r"|(?P<currency>[$£€])"
    r"|(?P<symbol>[%+=≠<>≤≥≈×*÷−&@°²³])"
    r"|(?P<slash>(?<=\w)/(?=[^\W\d_²³]))"
    r"|(?P<dash>-)"
)


@dataclass(frozen=True)
class Token:
    start: int
    end: int
    raw: str
    forms: tuple
    number: str = ""
    name: tuple = ()
    skippable: bool = False

    @property
    def negative(self):
        return bool(NEGATIONS & set(" ".join(self.forms).split()))


def unit_forms(raw):
    word = raw.lower()
    if word in RATES:
        return [RATES[word]]
    if re.fullmatch(r"[kmgt]bps", word):
        size = {"k": "kilo", "m": "mega", "g": "giga", "t": "tera"}[word[0]]
        return [f"{size}{'bytes' if raw[1] == 'B' else 'bits'} per second"]
    names = [BITS[raw]] if raw in BITS else [UNITS[word]] if word in UNITS else []
    return [form for name in names for form in (name, name + "s")]


def is_abbreviated_bits(raw):
    return raw in BITS or raw.lower().endswith("bps")


def is_unit(raw):
    return bool(unit_forms(raw)) and raw not in SCALE_LETTERS


def in_a_rate(text, start, end):
    after = re.match(r"/([^\W\d_²³]+)", text[end:])
    return (text[:start].endswith("/") and start > 1 and text[start - 2].isalnum()) or bool(after and is_unit(after[1]))


def is_per(text, slash):
    above, below = re.search(r"\w+$", text[:slash]), re.match(r"[^\W\d_²³]+", text[slash + 1 :])
    if not above or not below or not is_unit(below[0]):
        return False
    return is_unit(above[0]) or above[0].isdigit() or follows_number(text, above.start())


def word_forms(raw, is_measure, after_number):
    word = raw.lower()
    forms = [word]
    if word.endswith("'s"):
        forms += [f"{word[:-2]} is", f"{word[:-2]} has"] + (["let us"] if word == "let's" else [])
    elif word.endswith("'d"):
        forms += [f"{word[:-2]} would", f"{word[:-2]} had"]
    if re.search(r"meters?$", word):
        forms.append(re.sub(r"meter(s?)$", r"metre\1", word))
    if word in ABBREVIATIONS:
        forms.append(ABBREVIATIONS[word])
    if is_measure:
        forms = unit_forms(raw) if is_abbreviated_bits(raw) and unit_forms(raw) else forms + unit_forms(raw)
    if after_number and word == "x":
        forms += ["times", "by"]
    return tuple(forms)


def word_tokens(raw, start, end, is_measure, after_number):
    word = raw.lower()
    base = CONTRACTED_NOT.get(word) or (word[:-3] if word.endswith("n't") else None)
    if base:
        return [Token(start, end, base, (base,)), Token(start, end, "not", ("not",))]
    for ending, full in ENDINGS.items():
        if word.endswith(ending):
            return [Token(start, end, raw[: -len(ending)], (word[: -len(ending)],)), Token(start, end, full, (full,))]
    return [Token(start, end, raw, word_forms(raw, is_measure and raw not in SCALE_LETTERS, after_number))]


class Piece(NamedTuple):
    kind: str
    raw: str
    start: int
    end: int


def price_tokens(piece, currency):
    spot = (piece.start, piece.end)
    whole, cents = plain_digits(piece.raw).split(".")
    tokens = [Token(*spot, piece.raw, (digit_words(whole or "0"),), number=whole or "0")]
    tokens += [currency] if currency else []
    if cents != "00":
        cents = str(int(cents))
        tokens.append(Token(*spot, piece.raw, (digit_words(cents),), number=cents))
        tokens.append(Token(*spot, currency.raw if currency else piece.raw, ("cents", "cent", "pence")))
    return tokens


def dash_tokens(text, dash, previous, following):
    if not following or following.kind != "number":
        return []
    spot = (dash.start, dash.end)
    if following.start == dash.end and not text[dash.start - 1 : dash.start].isalnum():
        return [Token(*spot, dash.raw, ("minus", "negative"))]
    if previous and previous.kind == "number":
        return [Token(*spot, dash.raw, ("to", "minus", "or"), skippable=True)]
    return []


def piece_tokens(text, piece):
    kind, raw, start, end = piece
    match kind:
        case "word":
            after_number = follows_number(text, start)
            return word_tokens(raw, start, end, after_number or in_a_rate(text, start, end), after_number)
        case "number":
            digits = plain_digits(raw)
            return [Token(start, end, raw, (digit_words(digits),), number=digits)]
        case "colon":
            return [Token(start, end, raw, ("to",), skippable=True)]
        case "slash":
            per = is_per(text, start)
            return [Token(start, end, raw, ("per",) if per else ("", "per", "or", "slash"), skippable=not per)]
        case "fraction":
            forms = fraction_forms(raw)
        case "ordinal":
            forms = (" ".join(ordinal_words(int(raw[:-2]))),)
        case "decade":
            forms = decade_forms(raw[:-1])
        case "symbol":
            forms = SYMBOLS[raw]
    return [Token(start, end, raw, forms)]


def is_size(word):
    return word.lower() in SCALE_WORDS or word in SCALE_LETTERS


def pieces(text, begin=0, stop=None):
    tokens, currency = [], None
    text = text.replace("’", "'").replace("–", "-").replace("—", " ")
    stop = len(text) if stop is None else stop
    found = [Piece(m.lastgroup, m.group(), *m.span()) for m in takewhile(lambda m: m.start() < stop, PIECE.finditer(text, begin))]
    for previous, piece, following in zip([None, *found], found, [*found[1:], None]):
        if piece.kind == "currency":
            currency = Token(piece.start, piece.end, piece.raw, CURRENCIES[piece.raw])
        elif piece.kind == "price":
            tokens += price_tokens(piece, currency)
            currency = None
        elif piece.kind == "dash":
            tokens += dash_tokens(text, piece, previous, following)
        else:
            tokens += piece_tokens(text, piece)
            ends_amount = (piece.kind == "number" or is_size(piece.raw)) and not (following and is_size(following.raw))
            if currency and ends_amount:
                tokens.append(currency)
                currency = None
    return tokens


def add_halves(tokens):
    out = []
    for token in tokens:
        whole = next((t for t in reversed(out) if t.forms[0] not in ("and", "a")), None)
        words = [t.forms[0] for t in out[out.index(whole) + 1 :]] if whole else []
        if whole and whole.number.isdigit() and "half" in token.forms and words == ([] if token.raw == "1/2" else ["and", "a"]):
            del out[out.index(whole) :]
            digits = whole.number + ".5"
            token = Token(whole.start, token.end, whole.raw, (digit_words(digits),), number=digits)
        out.append(token)
    return out


def join_numbers(tokens, text):
    out, i = [], 0
    while i < len(tokens):
        digits, end = ("", i) if tokens[i].name else NumberReader(tokens, i, text).read()
        if not digits or end == i:
            out.append(tokens[i])
            i += 1
            continue
        words = " ".join(t.forms[0] for t in tokens[i:end] if t.forms[0] != "and")
        out.append(Token(tokens[i].start, tokens[end - 1].end, text[tokens[i].start : tokens[end - 1].end], (words,), number=digits))
        i = end
    return add_halves(out)


def name_token(text, start, end, spoken):
    raw = text[start:end]
    possessive = "s" if text[end : end + 2].replace("’", "'") == "'s" else ""
    end += 2 * bool(possessive)
    written, said = [tuple(pieces(form + possessive)) for form in (raw.replace("/", " "), spoken.replace("/", " "))]
    forms = tuple(dict.fromkeys(" ".join(t.forms[0] for t in form) for form in (written, said) if form))
    return Token(start, end, raw, forms, name=tuple(dict.fromkeys(form for form in (written, said) if form)))


def is_ordinary(name):
    word = name.lower()
    return word in FILLERS | NEGATIONS or word in CONTRACTED_NOT or word in NUMBER_WORDS


def without_accents(text):
    split = lambda c: "".join(part for part in unicodedata.normalize("NFD", c) if not unicodedata.combining(part))
    return "".join(c if c in SYMBOLS else split(c) for c in unicodedata.normalize("NFC", text))


def tokenize(text, names=None):
    names = {name: spoken for name, spoken in (names or {}).items() if name and not is_ordinary(name)}
    tokens, at = [], 0
    if names:
        listed = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
        for m in re.finditer(rf"(?<!\w)({listed})(s?)(?!\w|['’](?!s\b)\w)", text):
            if is_unit(m.group(1)) and (follows_number(text, m.start()) or in_a_rate(text, m.start(), m.end())):
                continue
            tokens += pieces(text, at, m.start())
            tokens.append(name_token(text, m.start(), m.end(), names[m.group(1)] + m.group(2)))
            at = tokens[-1].end
    tokens += pieces(text, at)
    return join_numbers(tokens, text)
