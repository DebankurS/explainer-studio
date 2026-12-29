import re
from functools import lru_cache

NAME_DISTANCE = 0.34
CAPITALS_DISTANCE = 0.1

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


@lru_cache(maxsize=1)
def espeak():
    import espeakng_loader
    from phonemizer.backend import EspeakBackend
    from phonemizer.backend.espeak.wrapper import EspeakWrapper

    EspeakWrapper.set_library(espeakng_loader.get_library_path())
    EspeakWrapper.set_data_path(espeakng_loader.get_data_path())
    return EspeakBackend("en-us", with_stress=False)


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
