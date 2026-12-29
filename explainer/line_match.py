import heapq
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from itertools import product, takewhile

FILLERS = {"the", "a", "an", "of", "and"}
NEGATIONS = {"not", "no", "never", "nor", "neither", "none", "nothing", "nobody", "nowhere", "without"}
WEAK_FORMS = {"and": {"in"}, "at": {"it"}, "than": {"then"}, "then": {"than"}}
NAME_DISTANCE = 0.34
CAPITALS_DISTANCE = 0.1
NAME_WORDS = 5
JOINED_WORDS = 3
BLOCK_WORDS = 6
NUMBER_RUN = 12
SKIP_COST = 0.01
JOIN_COST = 0.0001

ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
SCALES = [(10**12, "trillion"), (10**9, "billion"), (10**6, "million"), (1000, "thousand")]
SCALE_WORDS = {name: size for size, name in SCALES}
SCALE_LETTERS = {"k": 1000, "K": 1000, "M": 10**6, "b": 10**9, "B": 10**9, "T": 10**12}
DIGITS = {word: n for n, word in enumerate(ONES[:10])} | {"oh": 0}
TEENS = {word: n for n, word in enumerate(ONES) if n >= 10}
TENS_WORDS = {word: 10 * n for n, word in enumerate(TENS) if n >= 2}
ORDINALS = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}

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


def number_words(n):
    if n < 20:
        return [ONES[n]]
    if n < 100:
        return [TENS[n // 10]] + (number_words(n % 10) if n % 10 else [])
    if n < 1000:
        rest = n % 100
        return [ONES[n // 100], "hundred"] + (number_words(rest) if rest else [])
    for size, name in SCALES:
        if n >= size:
            rest = n % size
            return number_words(n // size) + [name] + (number_words(rest) if rest else [])
    return [str(n)]


def ordinal_words(n):
    words = number_words(n)
    last = words[-1]
    words[-1] = ORDINALS.get(last) or (last[:-1] + "ieth" if last.endswith("y") else last + "th")
    return words


def digit_words(number):
    whole, point, rest = number.partition(".")
    words = number_words(int(whole)) if whole else []
    return " ".join(words + (["point"] if point else []) + [ONES[int(d)] for d in rest])


def plain_digits(number):
    whole, point, rest = number.replace(",", "").partition(".")
    whole = whole if point == "" else whole.lstrip("0")
    return whole + point + rest


def scaled(number, size):
    whole, _, rest = number.partition(".")
    zeros = len(str(size)) - 1
    if len(rest) > zeros:
        return number
    return str(int((whole or "0") + rest.ljust(zeros, "0")))


def fraction_forms(text):
    top, bottom = (int(n) for n in text.split("/"))
    above, below = " ".join(number_words(top)), " ".join(number_words(bottom))
    part = {2: "half", 4: "quarter"}.get(bottom, " ".join(ordinal_words(bottom)) if bottom else below)
    parts = {part, " ".join(ordinal_words(bottom))} if bottom else {part}
    plurals = {"halves" if p == "half" else p + "s" for p in parts} if top != 1 else set()
    alone = tuple(sorted(parts)) if top == 1 else ()
    return (
        alone
        + tuple(f"{above} {p}" for p in sorted(parts | plurals))
        + tuple(f"{above} {j} {below}" for j in ("", "over", "by", "out of", "slash"))
    )


def follows_number(text, start):
    before = re.search(r"(\d|[A-Za-z]+)[\s-]*$", text[:start])
    word = before[1].lower() if before else ""
    return word.isdigit() or word in DIGITS or word in TEENS or word in TENS_WORDS or word in SCALE_WORDS or word == "hundred"


def decade_forms(year):
    if len(year) == 2:
        tens = TENS[int(year[0])]
        return (tens[:-1] + "ies", f"{tens} seconds", f"{tens} s")
    century, decade = int(year[:2]), int(year[2])
    if decade == 0:
        return ("two thousands" if century == 20 else " ".join([*number_words(century), "hundreds"]),)
    return (" ".join([*number_words(century), "tens" if decade == 1 else TENS[decade][:-1] + "ies"]),)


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


def pieces(text, begin=0, stop=None):
    tokens, currency = [], None
    text = text.replace("’", "'").replace("–", "-").replace("—", " ")
    stop = len(text) if stop is None else stop
    found = [(m.lastgroup, m.group(), m.start(), m.end()) for m in takewhile(lambda m: m.start() < stop, PIECE.finditer(text, begin))]
    for i, (kind, raw, start, end) in enumerate(found):
        following = found[i + 1] if i + 1 < len(found) else None
        before = text[start - 1] if start else " "
        spot = (start, end)
        if kind == "number":
            digits = plain_digits(raw)
            tokens.append(Token(*spot, raw, (digit_words(digits),), number=digits))
        elif kind == "price":
            whole, cents = plain_digits(raw).split(".")
            tokens.append(Token(*spot, raw, (digit_words(whole or "0"),), number=whole or "0"))
            tokens += [currency] if currency else []
            if cents != "00":
                tokens.append(Token(*spot, raw, (digit_words(str(int(cents))),), number=str(int(cents))))
                tokens.append(Token(*spot, currency.raw if currency else raw, ("cents", "cent", "pence")))
            currency = None
        elif kind == "colon":
            tokens.append(Token(*spot, raw, ("to",), skippable=True))
        elif kind == "fraction":
            tokens.append(Token(*spot, raw, fraction_forms(raw)))
        elif kind == "ordinal":
            tokens.append(Token(*spot, raw, (" ".join(ordinal_words(int(raw[:-2]))),)))
        elif kind == "decade":
            tokens.append(Token(*spot, raw, decade_forms(raw[:-1])))
        elif kind == "word":
            number = follows_number(text, start)
            tokens += word_tokens(raw, *spot, number or in_a_rate(text, start, end), number)
        elif kind == "currency":
            currency = Token(*spot, raw, CURRENCIES[raw])
            continue
        elif kind == "symbol":
            tokens.append(Token(*spot, raw, SYMBOLS[raw]))
        elif kind == "slash":
            per = is_per(text, start)
            tokens.append(Token(*spot, raw, ("per",) if per else ("", "per", "or", "slash"), skippable=not per))
        elif following and following[0] == "number" and following[2] == end and not before.isalnum():
            tokens.append(Token(*spot, raw, ("minus", "negative")))
        elif i and following and found[i - 1][0] == following[0] == "number":
            tokens.append(Token(*spot, raw, ("to", "minus", "or"), skippable=True))
        is_size = lambda word: word.lower() in SCALE_WORDS or word in SCALE_LETTERS
        if currency and not (following and is_size(following[1])) and (kind == "number" or is_size(raw)):
            tokens.append(currency)
            currency = None
    return tokens


def spoken_number(tokens, i, text):
    def word(k):
        if not 0 <= k < len(tokens) or tokens[k].name:
            return None
        left, right = (k - 1, k) if k > i else (k, k + 1)
        if k != i and re.search(r"[,;:.!?]", text[tokens[left].end : tokens[right].start]):
            return None
        return tokens[k].forms[0] if not tokens[k].number else tokens[k].number

    def under_hundred(k):
        w = word(k)
        if w in TEENS:
            return TEENS[w], k + 1
        if w in TENS_WORDS:
            unit = DIGITS.get(word(k + 1), 0) if word(k + 1) != "oh" else 0
            return TENS_WORDS[w] + unit, k + 1 + bool(unit)
        if w in DIGITS and (
            w != "oh" or word(k - 1) in DIGITS or word(k - 1) in TEENS or word(k - 1) in TENS_WORDS or word(k - 1) == "point"
        ):
            return DIGITS[w], k + 1
        return None, k

    def under_thousand(k):
        value, end = under_hundred(k)
        if value is None and word(k) == "hundred":
            value, end = 1, k
        if value is None or word(end) != "hundred":
            return value, end
        value, end = value * 100, end + 1
        rest, after = under_hundred(end + (word(end) == "and"))
        return (value + rest, after) if rest and word(after) != "hundred" else (value, end)

    if word(i) is not None and tokens[i].number:
        digits, k = tokens[i].number, i + 1
        if word(k) == "hundred":
            digits, k = scaled(digits, 100), k + 1
        while word(k) in SCALE_WORDS:
            digits, k = scaled(digits, SCALE_WORDS[word(k)]), k + 1
        return digits, k
    total, k, limit, found = 0, i, 10**15, False
    if word(i) in SCALE_WORDS:
        total, limit, found, k = SCALE_WORDS[word(i)], SCALE_WORDS[word(i)], True, i + 1
    while True:
        start = k + (found and word(k) == "and")
        value, end = under_thousand(start)
        size = SCALE_WORDS.get(word(end), 1) if value is not None else 1
        if value is None or size >= limit or (found and (value == 0 or limit == 1)):
            break
        total, limit, found, k = total + value * size, size, True, end + (size > 1)
    digits = str(total) if found else ""
    if word(k) == "point":
        rest, end = "", k + 1
        while word(end) in DIGITS or word(end) in TEENS or word(end) in TENS_WORDS:
            value, end = under_hundred(end)
            rest += str(value)
        if rest:
            digits, k = plain_digits(f"{digits}.{rest}"), end
            while word(k) in SCALE_WORDS:
                digits, k = scaled(digits, SCALE_WORDS[word(k)]), k + 1
    return digits, k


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
        digits, end = ("", i) if tokens[i].name else spoken_number(tokens, i, text)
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
    return (
        word in FILLERS | NEGATIONS
        or word in CONTRACTED_NOT
        or word in SCALE_WORDS
        or word in DIGITS
        or word in TEENS
        or word in TENS_WORDS
    )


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


@lru_cache(maxsize=1)
def espeak():
    import espeakng_loader
    from phonemizer.backend import EspeakBackend
    from phonemizer.backend.espeak.wrapper import EspeakWrapper

    EspeakWrapper.set_library(espeakng_loader.get_library_path())
    EspeakWrapper.set_data_path(espeakng_loader.get_data_path())
    return EspeakBackend("en-us", with_stress=False)


SOUND = re.compile(r"tʃ|dʒ|eɪ|aɪ|ɔɪ|aʊ|oʊ|\S")
SAME_SOUND = [("ː", ""), ("ɐ", "ə"), ("ᵻ", "i"), ("ɚ", "əɹ"), ("ɜ", "əɹ"), ("əɹɹ", "əɹ"), ("ɔ", "ɑ"), ("ɾ", "t"), ("ʔ", "t"), ("ɡ", "g")]
VOWELS = set("aeiouæɑɒəɛɪʊʌ") | {"eɪ", "aɪ", "ɔɪ", "ɑɪ", "aʊ", "oʊ"}
CLOSE_SOUNDS = [
    set("vwfb"),
    set("szʃ"),
    {"ʃ", "tʃ", "dʒ", "ʒ"},
    set("td"),
    set("kg"),
    set("pb"),
    set("mnŋ"),
    set("ɹl"),
    set("θðtdfs"),
    set("uw"),
    set("ij"),
]


@lru_cache(maxsize=20000)
def word_sounds(word):
    sounds = "".join(espeak().phonemize([word])[0].split())
    for written, same in SAME_SOUND:
        sounds = sounds.replace(written, same)
    return tuple(SOUND.findall(sounds))


@lru_cache(maxsize=20000)
def sounds_of(text):
    return tuple(sound for word in text.split() for sound in word_sounds(word))


def sound_cost(a, b):
    if a == b:
        return 0.0
    close = (a in VOWELS and b in VOWELS) or any(a in group and b in group for group in CLOSE_SOUNDS)
    return 0.5 if close else 1.0


def sound_distance(a, b):
    row = [float(j) for j in range(len(b) + 1)]
    for i, x in enumerate(a, 1):
        previous, row = row, [float(i)]
        for j, y in enumerate(b, 1):
            row.append(min(previous[j] + 1, row[j - 1] + 1, previous[j - 1] + sound_cost(x, y)))
    return row[-1] / max(len(a), len(b), 1)


def digits_in(tokens):
    return "".join(t.number for t in tokens)


def initials(tokens):
    capitals = [t.raw for t in tokens if t.raw.isalpha() and t.raw.isupper()]
    return "".join(capitals) if any(len(raw) > 1 for raw in capitals) else ""


def is_spelt_out(letters):
    return bool(letters) and sounds_of(letters) == sounds_of(" ".join(letters))


def name_sounds(tokens):
    raw = " ".join(t.raw for t in tokens if not t.number) or " ".join(t.forms[0] for t in tokens)
    return {sounds_of(raw), sounds_of(raw.lower())}


@lru_cache(maxsize=20000)
def name_distance(name, block):
    letters, distances = initials(block), [1.0]
    for form in name:
        if digits_in(form) != digits_in(block):
            continue
        if letters and is_spelt_out(initials(form)) and letters != initials(form):
            return 1.0
        distances += [sound_distance(a, b) for a in name_sounds(form) for b in name_sounds(block)]
    return min(distances)


def same_name(token, block):
    if any(t.negative for t in block):
        return False
    distance = name_distance(token.name, block)
    capitals = token.raw.isalpha() and token.raw.isupper() and not is_spelt_out(token.raw) and not initials(block)
    if distance > (CAPITALS_DISTANCE if capitals else NAME_DISTANCE):
        return False
    smaller = [block[i:j] for i in range(len(block)) for j in range(i + 1, len(block) + 1) if j - i < len(block)]
    return all(name_distance(token.name, part) > distance for part in smaller)


def number_values(block):
    joined = "".join(t.number for t in block)
    if all(t.number or t.forms[0] == "and" for t in block):
        return {joined}
    if len(block) == 2 and block[0].number and block[0].end == block[1].start and block[1].raw in SCALE_LETTERS:
        return {scaled(block[0].number, SCALE_LETTERS[block[1].raw])}
    return set()


@lru_cache(maxsize=20000)
def readings(block):
    if all(t.number or t.forms[0] == "and" for t in block):
        block = tuple(t for t in block if t.number)
    return {" ".join(forms) for forms in product(*(t.forms for t in block))}


@lru_cache(maxsize=50000)
def same_words(a, b):
    if number_values(a) & number_values(b):
        return True
    phrase = max((len(f.split()) for t in (*a, *b) if t.raw in SYMBOLS for f in t.forms), default=0)
    if max(len(a), len(b)) > max(JOINED_WORDS, phrase):
        return False
    if len(a) + len(b) > 2 and sum(t.negative for t in a) != sum(t.negative for t in b):
        return False
    said, heard = [{re.sub(r"[ ']", "", r): r for r in readings(block)} for block in (a, b)]
    if said.keys() & heard.keys():
        return True
    return bool({sounds_of(r) for r in said.values()} & {sounds_of(r) for r in heard.values()})


def said_weakly(said, got):
    return got.forms[0] in WEAK_FORMS.get(said.forms[0], ())


def is_filler(tokens, i, text):
    token = tokens[i]
    if token.skippable:
        return True
    letter = token.raw == "A" and i > 0 and not re.search(r"[.!?:]", text[tokens[i - 1].end - 1 : token.start])
    return token.forms[0] in FILLERS and not letter


def block_sizes(tokens, i):
    run = 0
    while run < NUMBER_RUN and i + run < len(tokens) and (tokens[i + run].number or (run and tokens[i + run].forms[0] == "and")):
        run += 1
    return range(1, min(len(tokens) - i, max(run, BLOCK_WORDS)) + 1)


def moves(script, heard, i, j):
    for a in block_sizes(script, i) if i < len(script) else ():
        said = script[i : i + a]
        for b in block_sizes(heard, j) if j < len(heard) else ():
            got = heard[j : j + b]
            if (
                same_words(said, got)
                or (a == b == 1 and said_weakly(said[0], got[0]))
                or (a == 1 and said[0].name and b <= NAME_WORDS and same_name(said[0], got))
            ):
                yield a, b


def cheapest_steps(script, heard, script_skips, heard_skips):
    queue, came_from, done = [(0.0, 0, 0)], {(0, 0): (0.0, None)}, set()
    while queue:
        cost, i, j = heapq.heappop(queue)
        if (i, j) in done:
            continue
        done.add((i, j))
        if (i, j) == (len(script), len(heard)):
            break
        steps = [(JOIN_COST * (min(a, b) - 1), a, b, True) for a, b in moves(script, heard, i, j)]
        if i < len(script):
            steps.append((SKIP_COST if script_skips[i] else 1.0, 1, 0, script_skips[i]))
        if j < len(heard):
            steps.append((SKIP_COST if heard_skips[j] else 1.0, 0, 1, heard_skips[j]))
        if i < len(script) and j < len(heard):
            steps.append((1.5, 1, 1, False))
        for extra, a, b, same in steps:
            spot = (i + a, j + b)
            if spot not in came_from or cost + extra < came_from[spot][0]:
                came_from[spot] = (cost + extra, (i, j, same))
                heapq.heappush(queue, (cost + extra, *spot))
    steps, spot = [], (len(script), len(heard))
    while spot != (0, 0):
        i, j, same = came_from[spot][1]
        steps.append((script[i : spot[0]], heard[j : spot[1]], same))
        spot = (i, j)
    return steps[::-1]


def differences(script_text, heard_text, names=None):
    script_text, heard_text = without_accents(script_text), without_accents(heard_text)
    script, heard = tuple(tokenize(script_text, names)), tuple(tokenize(heard_text))
    script_skips = [is_filler(script, i, script_text) for i in range(len(script))]
    heard_skips = [is_filler(heard, j, heard_text) or heard[j].raw in CURRENCIES for j in range(len(heard))]
    changes = changed_words(cheapest_steps(script, heard, script_skips, heard_skips))
    return [(as_written(script_text, said), as_written(heard_text, got)) for said, got in changes]


def changed_words(steps):
    changed = {(side, t.start) for *sides, same in steps if not same for side, tokens in enumerate(sides) for t in tokens}
    found, between = [], None
    for *sides, same in steps:
        if not same or any((side, t.start) in changed for side, tokens in enumerate(sides) for t in tokens):
            if between is None:
                found.append(([], []))
            for side, tokens in enumerate(sides):
                found[-1][side].extend([*(between[side] if between else []), *tokens])
            between = ([], [])
        elif between is not None and all(t.forms[0] in FILLERS for tokens in sides for t in tokens):
            for side, tokens in enumerate(sides):
                between[side].extend(tokens)
        else:
            between = None
    return found


def as_written(text, tokens):
    if not tokens:
        return ""
    start, end = tokens[0].start, tokens[-1].end
    while start and not text[start - 1].isspace():
        start -= 1
    while end < len(text) and not text[end].isspace():
        end += 1
    return " ".join(text[start:end].split())


def matches(script_text, heard_text, names=None):
    return not differences(script_text, heard_text, names)
