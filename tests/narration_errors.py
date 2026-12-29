import json
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from explainer.line_match import differences, matches
from explainer.line_tokens import FILLERS
from explainer.spoken_numbers import DIGITS, ONES, TEENS, TENS_WORDS, number_words
from explainer.voice import names_in

TRANSCRIPTS = Path(__file__).with_name("data") / "narration_transcripts.json"

NEGATED = re.compile(r"\b(\w+)n't\b|\b(not|never|no|nothing|neither|nor|none|without)\b", re.IGNORECASE)
AUXILIARY = re.compile(r"\b(is|are|was|can|will|would|does|do|has|have|could|should|must)\b(?! not|n't)")
DIGIT_NUMBER = re.compile(r"(?<![\w.,])\d+(?:,\d{3})*(?:\.\d+)?")
NUMBER_WORD = re.compile(rf"\b({'|'.join([*TEENS, *TENS_WORDS, *DIGITS, 'hundred', 'thousand', 'million', 'billion'])})\b", re.IGNORECASE)
OPPOSITES = [
    "increase decrease", "first last", "more less", "before after", "smaller larger", "faster slower", "high low", "same different",
    "always sometimes", "input output", "encoder decoder", "query key", "row column", "big small", "raw final", "every one", "above below",
    "left right", "up down", "start end", "true false", "longer shorter", "early late", "long short", "past future", "public private",
    "positive negative", "loses gains", "accepted rejected", "keeps drops", "adds removes", "rises falls", "hot cold", "easy hard",
    "increases decreases", "prefill decode", "queries keys", "tokens layers", "model data", "matrix vector", "memory time",
]  # fmt: skip
SWAPS = {a: b for pair in OPPOSITES for a, b in (pair.split(), pair.split()[::-1])}
EXTRA = "gradient only different slowly model twice former after".split()
WORD = re.compile(r"[A-Za-z]+(?:['’][a-z]+)?")


def swapped(text, match, new):
    new = new.capitalize() if match.group()[0].isupper() else new
    return " ".join((text[: match.start()] + new + text[match.end() :]).split())


def next_number(word):
    if word in ("hundred", "thousand", "million", "billion"):
        return {"hundred": "thousand", "thousand": "million", "million": "billion", "billion": "million"}[word]
    value = {**DIGITS, **TEENS, **TENS_WORDS}[word]
    return " ".join(number_words(value + 10 if value >= 20 else value + 1))


def negations(text):
    for m in NEGATED.finditer(text):
        base = {"ca": "can", "wo": "will"}.get((m[1] or "").lower(), m[1])
        yield swapped(text, m, base or "")
    for m in AUXILIARY.finditer(text):
        yield swapped(text, m, f"{m.group()} not")


def numbers(text):
    for m in DIGIT_NUMBER.finditer(text):
        raw = m.group()
        last = raw[-1]
        yield swapped(text, m, raw[:-1] + str((int(last) + 1) % 10))
        yield swapped(text, m, raw + "0" if "." not in raw else raw.replace(".", ".0", 1))
        yield swapped(text, m, "")
    for m in NUMBER_WORD.finditer(text):
        yield swapped(text, m, next_number(m.group().lower()))


def opposites(text):
    for m in WORD.finditer(text):
        if m.group().lower() in SWAPS:
            yield swapped(text, m, SWAPS[m.group().lower()])


def one_word(text):
    found = [m for m in WORD.finditer(text) if m.group().lower() not in FILLERS and m.group().lower() not in ONES]
    for i, m in enumerate(found):
        yield swapped(text, m, "")
        yield swapped(text, m, f"{EXTRA[i % len(EXTRA)]} {m.group()}")
        yield swapped(text, m, EXTRA[(i + 3) % len(EXTRA)])


KINDS = {"negation": negations, "number": numbers, "opposite word": opposites, "any one word": one_word}


def wrong_scripts(text, kind):
    return sorted({wrong for wrong in KINDS[kind](text) if wrong.lower() != text.lower()})


def load_transcripts():
    return json.loads(TRANSCRIPTS.read_text(encoding="utf-8"))


def rejected(row):
    return differences(row["script"], row["heard"], names_in(row["script"], row["voice"]))


def accepted_errors(row, kind, every=1):
    wrong = wrong_scripts(row["script"], kind)[::every]
    return len(wrong), [text for text in wrong if matches(text, row["heard"], names_in(text, row["voice"]))]


def measure(row):
    return row["set"], rejected(row), {kind: accepted_errors(row, kind) for kind in KINDS}


def main():
    with ProcessPoolExecutor(4) as pool:
        results = list(pool.map(measure, load_transcripts(), chunksize=8))
    for name in dict.fromkeys(group for group, _, _ in results):
        rows = [(wrong, kinds) for group, wrong, kinds in results if group == name]
        print(f"{name}: {sum(bool(wrong) for wrong, _ in rows)} of {len(rows)} correct lines rejected")
        for kind in KINDS:
            total, missed = sum(kinds[kind][0] for _, kinds in rows), [text for _, kinds in rows for text in kinds[kind][1]]
            print(f"  {kind}: {len(missed)} of {total} wrong scripts accepted {missed or ''}")


if __name__ == "__main__":
    main()
