import re

ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
SCALES = [(10**12, "trillion"), (10**9, "billion"), (10**6, "million"), (1000, "thousand")]
SCALE_WORDS = {name: size for size, name in SCALES}
SCALE_LETTERS = {"k": 1000, "K": 1000, "M": 10**6, "b": 10**9, "B": 10**9, "T": 10**12}
DIGITS = {word: n for n, word in enumerate(ONES[:10])} | {"oh": 0}
TEENS = {word: n for n, word in enumerate(ONES) if n >= 10}
TENS_WORDS = {word: 10 * n for n, word in enumerate(TENS) if n >= 2}
NUMBER_WORDS = {*DIGITS, *TEENS, *TENS_WORDS, *SCALE_WORDS}
ORDINALS = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}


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


def as_ordinal(words):
    *before, last = words
    return [*before, ORDINALS.get(last) or (last[:-1] + "ieth" if last.endswith("y") else last + "th")]


def ordinal_words(n):
    return as_ordinal(number_words(n))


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


def decade_forms(year):
    if len(year) == 2:
        tens = TENS[int(year[0])]
        return (tens[:-1] + "ies", f"{tens} seconds", f"{tens} s")
    century, decade = int(year[:2]), int(year[2])
    if decade == 0:
        return ("two thousands" if century == 20 else " ".join([*number_words(century), "hundreds"]),)
    return (" ".join([*number_words(century), "tens" if decade == 1 else TENS[decade][:-1] + "ies"]),)


def follows_number(text, start):
    before = re.search(r"(\d|[A-Za-z]+)[\s-]*$", text[:start])
    word = before[1].lower() if before else ""
    return word.isdigit() or word in NUMBER_WORDS or word == "hundred"


class NumberReader:
    def __init__(self, tokens, start, text):
        self.tokens, self.start, self.text = tokens, start, text

    def word(self, k):
        if not 0 <= k < len(self.tokens) or self.tokens[k].name:
            return None
        if k != self.start and self.is_cut_off(k):
            return None
        return self.tokens[k].number or self.tokens[k].forms[0]

    def is_cut_off(self, k):
        left, right = (k - 1, k) if k > self.start else (k, k + 1)
        return re.search(r"[,;:.!?]", self.text[self.tokens[left].end : self.tokens[right].start])

    def read(self):
        token = self.tokens[self.start]
        if token.number and not token.name:
            digits, k = token.number, self.start + 1
            if self.word(k) == "hundred":
                digits, k = scaled(digits, 100), k + 1
            return self.times_scales(digits, k)
        digits, k = self.whole_number()
        return self.with_decimals(digits, k) if self.word(k) == "point" else (digits, k)

    def times_scales(self, digits, k):
        while self.word(k) in SCALE_WORDS:
            digits, k = scaled(digits, SCALE_WORDS[self.word(k)]), k + 1
        return digits, k

    def whole_number(self):
        total, k, limit, found = 0, self.start, 10**15, False
        if self.word(k) in SCALE_WORDS:
            total = limit = SCALE_WORDS[self.word(k)]
            k, found = k + 1, True
        while True:
            value, end = self.under_thousand(k + (found and self.word(k) == "and"))
            size = SCALE_WORDS.get(self.word(end), 1)
            if value is None or size >= limit or (found and (value == 0 or limit == 1)):
                return str(total) if found else "", k
            total, limit, found, k = total + value * size, size, True, end + (size > 1)

    def with_decimals(self, digits, point):
        decimals, k = "", point + 1
        while self.word(k) in DIGITS or self.word(k) in TEENS or self.word(k) in TENS_WORDS:
            value, k = self.under_hundred(k)
            decimals += str(value)
        return self.times_scales(plain_digits(f"{digits}.{decimals}"), k) if decimals else (digits, point)

    def under_thousand(self, k):
        value, end = self.under_hundred(k)
        if value is None and self.word(k) == "hundred":
            value, end = 1, k
        if value is None or self.word(end) != "hundred":
            return value, end
        value, end = value * 100, end + 1
        rest, after = self.under_hundred(end + (self.word(end) == "and"))
        return (value + rest, after) if rest and self.word(after) != "hundred" else (value, end)

    def under_hundred(self, k):
        word, following = self.word(k), self.word(k + 1)
        if word in TEENS:
            return TEENS[word], k + 1
        if word in TENS_WORDS:
            unit = DIGITS.get(following, 0)
            return TENS_WORDS[word] + unit, k + 1 + bool(unit)
        if word in DIGITS and (word != "oh" or self.is_zero(k)):
            return DIGITS[word], k + 1
        return None, k

    def is_zero(self, oh):
        before = self.word(oh - 1)
        return before in DIGITS or before in TEENS or before in TENS_WORDS or before == "point"
