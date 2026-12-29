import heapq
import re
from functools import lru_cache
from itertools import product

from explainer.line_tokens import CURRENCIES, FILLERS, SYMBOLS, tokenize, without_accents
from explainer.sounds import same_name, sounds_of
from explainer.spoken_numbers import SCALE_LETTERS, scaled

WEAK_FORMS = {"and": {"in"}, "at": {"it"}, "than": {"then"}, "then": {"than"}}
NAME_WORDS = 5
JOINED_WORDS = 3
BLOCK_WORDS = 6
NUMBER_RUN = 12
SKIP_COST = 0.01
JOIN_COST = 0.0001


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


def possible_steps(script, heard, script_skips, heard_skips, i, j):
    steps = [(JOIN_COST * (min(a, b) - 1), a, b, True) for a, b in moves(script, heard, i, j)]
    if i < len(script):
        steps.append((SKIP_COST if script_skips[i] else 1.0, 1, 0, script_skips[i]))
    if j < len(heard):
        steps.append((SKIP_COST if heard_skips[j] else 1.0, 0, 1, heard_skips[j]))
    if i < len(script) and j < len(heard):
        steps.append((1.5, 1, 1, False))
    return steps


def cheapest_steps(script, heard, script_skips, heard_skips):
    goal = (len(script), len(heard))
    queue, came_from, done = [(0.0, 0, 0)], {(0, 0): (0.0, None)}, set()
    while queue:
        cost, i, j = heapq.heappop(queue)
        if (i, j) == goal:
            break
        if (i, j) in done:
            continue
        done.add((i, j))
        for extra, a, b, same in possible_steps(script, heard, script_skips, heard_skips, i, j):
            spot = (i + a, j + b)
            if spot not in came_from or cost + extra < came_from[spot][0]:
                came_from[spot] = (cost + extra, (i, j, same))
                heapq.heappush(queue, (cost + extra, *spot))
    return steps_to(goal, script, heard, came_from)


def steps_to(goal, script, heard, came_from):
    steps, spot = [], goal
    while spot != (0, 0):
        i, j, same = came_from[spot][1]
        steps.append((script[i : spot[0]], heard[j : spot[1]], same))
        spot = (i, j)
    return steps[::-1]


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


def differences(script_text, heard_text, names=None):
    script_text, heard_text = without_accents(script_text), without_accents(heard_text)
    script, heard = tuple(tokenize(script_text, names)), tuple(tokenize(heard_text))
    script_skips = [is_filler(script, i, script_text) for i in range(len(script))]
    heard_skips = [is_filler(heard, j, heard_text) or heard[j].raw in CURRENCIES for j in range(len(heard))]
    changes = changed_words(cheapest_steps(script, heard, script_skips, heard_skips))
    return [(as_written(script_text, said), as_written(heard_text, got)) for said, got in changes]


def matches(script_text, heard_text, names=None):
    return not differences(script_text, heard_text, names)
