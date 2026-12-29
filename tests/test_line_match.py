import sys
from pathlib import Path

import pytest

from explainer.line_match import differences, matches
from explainer.spoken_numbers import number_words
from explainer.voice import names_in

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "voice_kit"))

import cut_clips  # noqa: E402
import verify  # noqa: E402

NOT = "This does not mean the model understands the sentence the way a person would when reading it."
ENTROPY = "With a higher temperature the entropy of the output distribution will increase and the samples get more varied."
CLIPS = "The voice model was trained for about three thousand updates on a small set of verified clips."
RATE = "The learning rate is 0.001 for the first 500 steps."
SENTENCE = "During attention, each token in the prompt looks at every other token in the sentence."
ADDED = "Attention is computed for each head and then the results are added."


def narration(script, heard):
    return not verify.problems({"text": script, "names": names_in(script)}, heard)


def training_clip(script, heard):
    return cut_clips.clip_matches(script, heard)


BOTH = pytest.mark.parametrize("check", [narration, training_clip])


@BOTH
@pytest.mark.parametrize(
    "script, heard",
    [
        (NOT, NOT.replace("not ", "")),
        (ENTROPY, ENTROPY.replace("increase", "decrease")),
        ("The model can't see the future tokens.", "The model can see the future tokens."),
        (CLIPS, CLIPS.replace("three", "two")),
        (RATE, RATE.replace("0.001", "0.01")),
        (SENTENCE, SENTENCE.replace(" in the sentence", " in the")),
        (ADDED, ADDED.replace("added", "averaged")),
    ],
    ids=["missing-not", "opposite", "cant", "number-word", "decimal", "missing-last-word", "other-last-word"],
)
def test_every_wrong_line_from_the_issue_fails(check, script, heard):
    assert check(script, script)
    assert not check(script, heard)


@BOTH
@pytest.mark.parametrize(
    "script, heard",
    [
        ("Every request checks the cache first.", "Every request checks the cash first."),
        ("A re-ranker reads each candidate.", "A reranker reads each candidate."),
        ("The reranker reads each candidate.", "The re-ranker reads each candidate."),
        ("The colour of each cell.", "The color of each cell."),
        ("It's a mixture of experts.", "It is a mixture of experts."),
        ("It is a mixture of experts.", "It's a mixture of experts."),
        ("The sum of the weights and the bias.", "Sum of weights, the bias."),
        ("Pick an item from a list.", "Pick item from list."),
    ],
)
def test_the_same_words_written_differently_pass(check, script, heard):
    assert check(script, heard)


@BOTH
def test_a_misspelt_name_passes_and_a_missing_one_fails(check):
    script = "MixTral has 8 experts per layer."
    assert check(script, "Mixed all has eight experts per layer.")
    assert not check(script, "Has eight experts per layer.")
    assert not check(script, "Transformer has eight experts per layer.")


@pytest.mark.parametrize(
    "script, heard",
    [
        ("RoPE rotates the query.", "Row P rotates the query."),
        ("Qwen uses RoPE.", "QN uses rope."),
        ("The KV cache fills up.", "The kv-cache fills up."),
        ("PagedAttention splits the memory.", "Paged attention splits the memory."),
        ("An LLM's answer.", "An LLMs answer."),
        ("T5 reads it.", "T-five reads it."),
        ("EAGLE drafts tokens.", "EGLE drafts tokens."),
        ("NVIDIA makes it.", "Invidia makes it."),
        ("GPT-3 reads it.", "GPT-3 reads it."),
        ("ReLU keeps it.", "Relu keeps it."),
        ("Prefill reads the prompt.", "Perfil reads the prompt."),
    ],
)
def test_a_listed_name_may_be_spelt_as_it_sounds(script, heard):
    assert matches(script, heard, names_in(script))


@pytest.mark.parametrize(
    "script, heard",
    [
        ("The GPU does the work.", "The CPU does the work."),
        ("The LLM does the work.", "The LM does the work."),
        ("At FP16 it fits.", "At FP8 it fits."),
        ("An H100 is enough.", "An H200 is enough."),
        ("T5 reads it.", "T4 reads it."),
        ("PagedAttention splits the memory.", "Attention splits the memory."),
        ("BERT is small.", "BERT is not small."),
        ("BERT is not small.", "BERT is small."),
        ("Wasserstein is a distance.", "Wasserstein so is a distance."),
        ("Do NOT stop.", "Do stop."),
        ("Do NOT stop.", "Do now stop."),
    ],
)
def test_a_name_does_not_hide_another_mistake(script, heard):
    assert not matches(script, heard, names_in(script))


@pytest.mark.parametrize("word", ["CANNOT", "CAN'T", "DON’T"])
def test_a_negation_in_capitals_is_not_a_name(word):
    script = f"You {word} stop."
    names = names_in(script)
    assert names
    assert matches(script, f"You {word.lower()} stop.", names)
    assert not matches(script, "You can stop.", names)


@pytest.mark.parametrize(
    "script, heard", [("It has 512 KB.", "It has 512 kilobytes."), ("An H100 has eighty GB.", "An H100 has 80 gigabytes.")]
)
def test_a_unit_after_a_number_is_not_a_name(script, heard):
    names = names_in(script)
    assert names
    assert matches(script, heard, names)
    assert not matches(script, heard.replace("bytes", "watts"), names)


@pytest.mark.parametrize(
    "said, heard",
    [
        ("INCREASES", "decreases"),
        ("INCLUDES", "excludes"),
        ("SLOWER", "lower"),
        ("FIRST", "last"),
        ("ENCODER", "decoder"),
        ("MORE", "Less"),
    ],
)
def test_an_ordinary_word_in_capitals_is_not_matched_loosely(said, heard):
    script = f"This {said} here."
    assert matches(script, f"This {said.lower()} here.", names_in(script))
    assert not matches(script, f"This {heard} here.", names_in(script))


def test_a_name_must_be_listed_to_be_misspelt():
    assert not matches("Mixtral has experts.", "Mixed all has experts.", {})


@pytest.mark.parametrize(
    "script, heard",
    [
        ("one hundred and seventy five steps", "175 steps"),
        ("one seventy five steps", "175 steps"),
        ("In twenty twenty four", "In 2024"),
        ("two thousand and twenty four", "2,024"),
        ("fifteen hundred tokens", "1,500 tokens"),
        ("ten thousand tokens", "10,000 tokens"),
        ("a hundred tokens", "100 tokens"),
        ("one point five million tokens", "1.5 million tokens"),
        ("1,500,000 tokens", "1.5 million tokens"),
        ("7 billion parameters", "7B parameters"),
        ("point nine", "0.9"),
        ("zero point zero zero one", "0.001"),
        ("one, two, three", "1 2 3"),
        ("twenty, five", "25"),
        ("three hundred, four hundred", "300, 400"),
        ("eight and sixteen heads", "8, 16 heads"),
        ("ninety five percent", "95%"),
        ("the third layer", "the 3rd layer"),
        ("the nineteen nineties", "the 1990s"),
        ("the two thousands", "the 2000s"),
        ("the eighties", "the 80s"),
        ("the eighties", "the '80s"),
        ("wait twenty seconds", "wait 20s"),
        ("three and a half million parameters", "3.5 million parameters"),
        ("eighty GB", "80 gigabytes"),
        ("the nineteen hundreds", "the 1900s"),
        ("the twenty tens", "the 2010s"),
        ("open twenty-four seven", "open 24/7"),
        ("after nine eleven", "after 9/11"),
        ("eighty gigabytes", "80 GB"),
        ("one gigabyte", "1 GB"),
        ("five point one four", "5.14"),
        ("minus five", "-5"),
        ("twelve dollars", "$12"),
        ("three million dollars", "$3 million"),
        ("$5M a year", "$5 million a year"),
        ("$1.25M a year", "$1.25 million a year"),
        ("$2.5B a year", "2.5 billion dollars a year"),
        ("two times faster", "2x faster"),
        ("three quarters of it", "3/4 of it"),
        ("At this point, two models", "At this point 2 models"),
        ("two to three", "2-3"),
        ("the half mark", "the 1/2 mark"),
        ("one half of them", "1/2 of them"),
        ("one-half of them", "1/2 of them"),
        ("one and a half", "1 1/2"),
        ("two and a half years", "2.5 years"),
        ("two and a half years", "2 1/2 years"),
        ("one oh one", "101"),
        ("nineteen dollars and ninety-nine cents, plus tax", "$19.99 plus tax"),
        ("from two million to three point four million", "from 2 million to 3.4 million"),
        ("after four hundred metres, then two kilometres", "after 400m, then 2 km"),
        ("at seven fifteen in the morning", "at 7:15 in the morning"),
        ("minus twelve degrees", "-12 degrees"),
        ("Version two point oh in twenty twenty-four", "Version 2.0 in 2024"),
        ("extension four four two", "extension 442"),
        ("three hours, eight minutes, and forty seconds", "3 hours, 8 minutes and 40 seconds"),
        ("Doctor Patel and Professor Nakamura", "Dr. Patel and Prof. Nakamura"),
        ("Twenty-five, fifty, seventy-five, one hundred.", "25, 50, 75, 100."),
        ("three to one, or seventy-five percent", "3:1 or 75%"),
        ("the third of March", "the 3rd of March"),
        ("the twenty-first of April", "the 21st of April"),
        ("It equals x plus one.", "It = x + 1."),
    ],
)
def test_numbers_match_however_they_are_written(script, heard):
    assert matches(script, heard)
    assert matches(heard, script)


@pytest.mark.parametrize(
    "script, heard",
    [
        ("175 steps", "176 steps"),
        ("fifteen steps", "fifty steps"),
        ("1.5 million", "1.5 billion"),
        ("1.5 million", "15 million"),
        ("2024", "2025"),
        ("5%", "0.5%"),
        ("minus five", "5"),
        ("one of the heads", "of the heads"),
        ("7B parameters", "7M parameters"),
        ("three quarters", "1/4"),
        ("the third layer", "the second layer"),
        ("$19.99", "$19.98"),
        ("one half", "1.5"),
        ("one half", "one and a half"),
        ("1/2", "1 1/2"),
        ("$5M", "$5 billion"),
        ("the 80s", "the 90s"),
        ("three and a half million", "3.5 billion"),
        ("the 2000s", "the 2010s"),
        ("the 1900s", "the 1910s"),
        ("open 24/7", "open 24/6"),
        ("$19.99", "$18.99"),
        ("two and a half years", "2 years"),
        ("7:15", "7:50"),
        ("80 GB", "80 MB"),
        ("400 metres", "400M"),
        ("400m", "400 million"),
        ("0.10", "0.01"),
    ],
)
def test_a_changed_number_fails(script, heard):
    assert not matches(script, heard)
    assert not matches(heard, script)


@pytest.mark.parametrize(
    "script, heard",
    [
        ("We don't normalise it.", "We do normalise it."),
        ("We never stop.", "We ever stop."),
        ("There is no recurrence.", "There is recurrence."),
        ("The result is notable.", "The result is not able."),
        ("It is now here.", "It is nowhere."),
        ("Nothing moves.", "Everything moves."),
        ("It works without a mask.", "It works with a mask."),
        ("It isn't fair.", "It is fair."),
        ("The model is trained.", "The model is untrained."),
        ("Multiply matrix A by B.", "Multiply matrix by B."),
        ("The model is fast.", ""),
    ],
)
def test_a_changed_meaning_fails_both_ways(script, heard):
    assert not matches(script, heard)
    if heard:
        assert not matches(heard, script)


@pytest.mark.parametrize(
    "script, heard",
    [
        ("We do not stop.", "We don't stop."),
        ("We cannot stop.", "We can not stop."),
        ("They'll stop, and we've won.", "They will stop and we have won."),
        ("Let's go.", "Let us go."),
        ("The weights won.", "The waits one."),
        ("Two kilometres of cable.", "Two kilometers of cable."),
        ("Divide by root d k.", "Divide by root decay."),
        ("The dataset is small.", "The data set is small."),
        ("A naïve model.", "A naive model."),
    ],
)
def test_contractions_homophones_and_joined_words_pass(script, heard):
    assert matches(script, heard)
    assert matches(heard, script)


def test_a_word_said_weakly_may_be_heard_as_its_neighbour():
    assert matches("It has two divisors, one and itself.", "It has two divisors, one in itself.")
    assert matches("It is bigger than before.", "It is bigger then before.")
    assert not matches("The cache is in memory.", "The cache is and memory.")


def test_a_dollar_sign_whisper_adds_is_not_an_extra_word():
    assert matches("It made 5 million a year later.", "It made $5 million a year later.")
    assert not matches("It made $5 million a year later.", "It made 5 million a year later.")
    assert not matches("It made 5 million a year later.", "It made 5 million dollars a year later.")


def test_differences_show_the_words_as_written():
    script = "The model can't see 0.001 of the future tokens."
    assert differences(script, "The model can see 0.01 of the future.") == [("can't", "can"), ("0.001", "0.01"), ("tokens.", "")]
    assert differences(script, script) == []


def said_numbers():
    whole = [*range(0, 130), 200, 305, 442, 999, 1000, 1001, 1500, 2048, 10000, 26000, 100000, 175000, 1000000, 2300000, 7000000000]
    for n in whole:
        yield " ".join(number_words(n)), f"{n:,}"
        yield f"{' '.join(number_words(n))} point oh five", f"{n:,}.05"
    for year in [1100, 1905, 1947, 1999, 2010, 2024]:
        first, last = divmod(year, 100)
        rest = "hundred" if not last else ("oh " if last < 10 else "") + " ".join(number_words(last))
        yield f"{' '.join(number_words(first))} {rest}", str(year)


@pytest.mark.parametrize("line", ["{} of them", "Then, {} of them.", "It ended. {} of them", "from {}, or so", "about {}"])
def test_every_number_matches_its_digits_anywhere_in_a_line(line):
    assert [pair for pair in said_numbers() if not matches(line.format(pair[0]), line.format(pair[1]))] == []
    said = list(said_numbers())
    assert [a for (a, _), (_, b) in zip(said, said[1:]) if matches(line.format(a), line.format(b))] == []


@pytest.mark.parametrize("line", ["between {} and {} tokens", "from {} to {} tokens", "{}, {} and more", "{} or {}"])
def test_every_pair_of_numbers_matches_its_digits(line):
    numbers = [1, 2, 7, 10, 20, 24, 50, 99, 100, 102, 200, 350, 1000, 2000, 2024, 50000, 100000, 1000000]
    pairs = [(a, b) for a in numbers for b in numbers]
    said = lambda n: " ".join(number_words(n))
    assert [p for p in pairs if not matches(line.format(*map(said, p)), line.format(*(f"{n:,}" for n in p)))] == []
    assert not matches(line.format(said(100), said(200)), line.format("100", "300"))
    assert not matches(line.format(said(100), said(200)), line.format("200", "200"))


RATES = {
    "100 km/h": "a hundred kilometres per hour",
    "100 mph": "a hundred miles per hour",
    "100 m/s": "a hundred metres per second",
    "100 MB/s": "a hundred megabytes per second",
    "100 GB/s": "a hundred gigabytes per second",
    "100 Mb/s": "a hundred megabits per second",
    "100 GB/h": "a hundred gigabytes per hour",
    "100 GB/min": "a hundred gigabytes per minute",
    "100 fps": "a hundred frames per second",
    "100 tokens/s": "a hundred tokens per second",
    "100 GB": "a hundred gigabytes",
    "100 km": "a hundred kilometres",
    "100 s": "a hundred seconds",
    "90 km/h": "ninety kilometres per hour",
}


@pytest.mark.parametrize("short", RATES)
def test_a_rate_matches_only_the_same_units(short):
    names = {"MB": "MB", "GB": "GB"}
    for other, spoken in RATES.items():
        same = short == other
        assert matches(f"It moves {spoken} here.", f"It moves {short} here.", names) == same, other
        assert matches(f"It moves {short} here.", f"It moves {spoken} here.", names) == same, other
        assert matches(f"It moves {short} here.", f"It moves {other} here.", names) == same, other


@pytest.mark.parametrize(
    "script, heard",
    [
        ("Speed is given in megabytes per second.", "Speed is given in MB/s."),
        ("It ran at 100 kilometers per hour.", "It ran at 100 km/h."),
        ("It costs five dollars per month.", "It costs $5/month."),
        ("It falls at 9.8 metres per second squared.", "It falls at 9.8 m/s²."),
        ("The area is x squared.", "The area is x²."),
        ("Thirty tokens per request.", "30 tokens/request."),
        ("Count the requests per GPU.", "Count the requests/GPU."),
        ("Pick a CPU or GPU.", "Pick a CPU/GPU."),
        ("The max min values.", "The max/min values."),
        ("The max and min values.", "The max/min values."),
        ("Ten requests per minute.", "10 requests/min."),
        ("Use one and or the other.", "Use one and/or the other."),
        ("The input output table.", "The input/output table."),
        ("Mbps means megabits per second, and 100 megabits per second is slow.", "Mbps means megabits per second, and 100 Mbps is slow."),
    ],
)
def test_a_slash_is_read_the_way_it_is_said(script, heard):
    assert matches(script, heard, names_in(script))
    assert matches(heard, script, names_in(heard))


@pytest.mark.parametrize(
    "script, heard",
    [
        ("100 kilometres an hour", "100 km"),
        ("100 kilometres per hour", "100 km h"),
        ("100 megabytes and a second", "100 MB/s"),
        ("100 megabytes not per second", "100 MB/s"),
        ("It costs five dollars per month.", "It costs $5/year."),
    ],
)
def test_a_rate_does_not_hide_a_changed_word(script, heard):
    assert not matches(script, heard)
    assert not matches(heard, script)


@pytest.mark.parametrize("prefix, word", [("K", "kilo"), ("M", "mega"), ("G", "giga"), ("T", "tera")])
def test_bits_and_bytes_per_second_are_told_apart(prefix, word):
    bits, bytes_ = [f"{prefix}bps", f"{prefix}b/s", f"{word}bits per second"], [f"{prefix}Bps", f"{prefix}B/s", f"{word}bytes per second"]
    for a in bits + bytes_:
        for b in bits + bytes_:
            assert matches(f"It moves 100 {a} here.", f"It moves 100 {b} here.") == ((a in bits) == (b in bits)), (a, b)


def test_a_name_may_contain_a_slash():
    assert matches("The CI/CD job failed.", "The CICD job failed.", {"CI/CD": "CI CD"})
    assert matches("The CI/CD job failed.", "The CI CD job failed.", {"CI/CD": "CI CD"})
    assert not matches("The CI/CD job failed.", "The job failed.", {"CI/CD": "CI CD"})


COMPARISONS = {
    "=": ["equals", "is equal to"],
    "≠": ["is not equal to", "does not equal", "doesn't equal", "isn't equal to"],
    "<": ["is less than", "less than"],
    ">": ["is greater than", "is more than"],
    "≤": ["is less than or equal to", "is at most"],
    "≥": ["is greater than or equal to", "is at least"],
}


@pytest.mark.parametrize("sign", COMPARISONS)
def test_a_comparison_sign_matches_only_its_own_words(sign):
    for other, phrases in COMPARISONS.items():
        assert matches(f"Here x {sign} y.", f"Here x {other} y.") == (sign == other)
        for phrase in phrases:
            assert matches(f"Here x {sign} y.", f"Here x {phrase} y.") == (sign == other), phrase
            assert matches(f"Here x {phrase} y.", f"Here x {sign} y.") == (sign == other), phrase


def test_an_added_word_is_a_difference():
    assert differences("The model is fast.", "The model is very fast.") == [("", "very")]
