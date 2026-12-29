import difflib
import re

from explainer.spoken_numbers import ONES, TENS, as_ordinal

SCALES = [(10**9, "billion"), (10**6, "million"), (1000, "thousand")]
ABBREVIATIONS = {"dr": "doctor", "prof": "professor", "mr": "mister", "vs": "versus", "oh": "zero"}
SPELLINGS = {"meter": "metre", "meters": "metres", "kilometer": "kilometre", "kilometers": "kilometres"}
SPOKEN_FORMS = [
    (r"\$(\d+)\.(\d\d)\b", r"\1 dollars and \2 cents"),
    (r"\$(\d+)", r"\1 dollars"),
    (r"(\d)\s*%", r"\1 percent"),
    (r"\b(\d{1,2}):(\d{2})\b", r"\1 \2"),
    (r"\b(\d+):(\d+)\b", r"\1 to \2"),
    (r"(?<![\w.])-(?=\d)", "minus "),
    (r"\+", " plus "),
    (r"(\d)\s*km\b", r"\1 kilometres"),
    (r"(\d)\s*m\b", r"\1 metres"),
]


def number_words(n):
    if n < 20:
        return [ONES[n]]
    if n < 100:
        return [TENS[n // 10]] + (number_words(n % 10) if n % 10 else [])
    if n < 1000:
        rest = n % 100
        return [ONES[n // 100], "hundred"] + (["and"] + number_words(rest) if rest else [])
    for size, name in SCALES:
        if n >= size:
            rest = n % size
            return number_words(n // size) + [name] + (number_words(rest) if rest else [])
    return [str(n)]


def year_words(n):
    century, rest = divmod(n, 100)
    return number_words(century) + (["zero"] if rest < 10 else []) + number_words(rest)


def is_year(n):
    return 1100 <= n <= 2099 and n % 100 and not 2000 <= n <= 2009


def spell_out(word):
    ordinal = re.fullmatch(r"(\d+)(st|nd|rd|th)", word)
    if ordinal:
        return as_ordinal(number_words(int(ordinal.group(1))))
    if word.isdigit():
        n = int(word)
        return year_words(n) if len(word) == 4 and is_year(n) else number_words(n)
    word = ABBREVIATIONS.get(word, word)
    return [SPELLINGS.get(word, word)]


def norm_words(text):
    text = text.lower().replace("’", "'")
    text = re.sub(r"(?<=\d),(?=\d{3})", "", text)
    for pattern, spoken in SPOKEN_FORMS:
        text = re.sub(pattern, spoken, text)
    text = re.sub(r"(\d+)\.(\d+)", lambda m: m.group(1) + " point " + " ".join(m.group(2)), text)
    text = re.sub(r"[^a-z0-9' -]+", " ", text).replace("-", " ")
    words = [word.strip("'") for word in text.split()]
    return [spoken for word in words if word for spoken in spell_out(word)]


def similarity(a_words, b_words):
    return difflib.SequenceMatcher(None, "".join(a_words), "".join(b_words), autojunk=False).ratio()
