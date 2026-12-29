from collections import Counter

import pytest
from narration_errors import accepted_errors, load_transcripts, rejected

ROWS = load_transcripts()
REJECTED = {
    "example scripts": 2,
    "lines used for tuning": 0,
    "held-out lines": 1,
    "second held-out lines": 2,
    "held-out lines, other voices": 3,
}


def test_correct_lines_are_rejected_as_often_as_the_notes_say():
    found = Counter(row["set"] for row in ROWS if rejected(row))
    assert {name: found[name] for name in REJECTED} == REJECTED


@pytest.mark.parametrize("kind", ["negation", "number", "opposite word"])
def test_no_changed_negation_number_or_opposite_is_accepted(kind):
    results = [accepted_errors(row, kind) for row in ROWS]
    assert sum(total for total, _ in results) > 300
    assert [text for _, missed in results for text in missed] == []


def test_almost_no_other_changed_word_is_accepted():
    results = [accepted_errors(row, "any one word", every=20) for row in ROWS]
    assert sum(total for total, _ in results) > 700
    assert sum(len(missed) for _, missed in results) <= 1
