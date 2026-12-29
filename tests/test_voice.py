import json
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from explainer import cli, voice
from explainer.checks import record_check
from explainer.voice import (
    assemble,
    captions,
    collect,
    go_back_to_takes,
    line_key,
    load_takes,
    parse_script,
    retake,
    retake_keys,
    save_takes,
    spoken_text,
    srt_time,
    tts,
    unlisted_terms,
    voice_item,
)

ROOT = Path(__file__).resolve().parents[1]
KOKORO = "kokoro:af_heart"
SR = 24000
TABLE = {
    "GPU": "GPU",
    "vLLM": {"*": "vLLM", "chatterbox": "vee el el em"},
    "Ollama": "oh lah muh",
    "KV cache": "K V cache",
}


@pytest.fixture(autouse=True)
def pronunciations(monkeypatch):
    monkeypatch.setattr(voice, "PRONUNCIATIONS", TABLE)


def write_script(tmp_path, text):
    path = tmp_path / "script.md"
    path.write_text(text)
    return path


def write_wav(path, seconds, sr=SR, value=0.1):
    sf.write(path, np.full(int(seconds * sr), value, dtype="float32"), sr, subtype="PCM_16")


def write_line(path, seconds, sr=SR):
    write_wav(path, seconds, sr)
    record_check(path)


def test_parse_example_script():
    entries = parse_script(ROOT / "examples/hello_voiceover/script.md")
    assert sum("text" in e for e in entries) == 3
    assert {"pause": 1.0} in entries


def test_parse_paragraphs_pauses_headings_comments(tmp_path):
    script = write_script(
        tmp_path,
        "# Title\n\nFirst line\ncontinues here.\n\n<!-- a comment\nover two lines -->\nSecond line.\n"
        "[pause 1.5]\n[Pause 2s]\n## Heading\nThird line.\n<!-- one-line comment -->\n",
    )
    assert parse_script(script) == [
        {"text": "First line continues here."},
        {"text": "Second line."},
        {"pause": 1.5},
        {"pause": 2.0},
        {"heading": "Heading"},
        {"text": "Third line."},
    ]


@pytest.mark.parametrize(
    "args, key",
    [
        (("Hello world.", KOKORO, 0), "0b522b1cadce"),
        (("Hello world.", KOKORO, 1), "9d68c45dac21"),
        (("Attention is all you need.", "mine:ft3:s02:default", 0), "62d39cf43a6c"),
        (("Attention is all you need.", "chatterbox:s02", 2), "190eebc9a3c0"),
    ],
)
def test_line_key_is_stable(args, key):
    assert line_key(*args) == key


def test_line_key_take_zero_matches_default():
    assert line_key("Hi.", KOKORO) == line_key("Hi.", KOKORO, 0)


@pytest.mark.parametrize(
    "spec, item",
    [
        ("kokoro:af_heart", {"engine": "kokoro", "voice": "af_heart", "speed": 1.0}),
        ("kokoro:bm_george:1.1", {"engine": "kokoro", "voice": "bm_george", "speed": 1.1}),
        ("mine:s02", {"engine": "f5", "model": "base", "ref": "s02", "preset": "default"}),
        ("mine:ft3:s02:calm", {"engine": "f5", "model": "ft3", "ref": "s02", "preset": "calm"}),
        ("chatterbox:s02", {"engine": "chatterbox", "ref": "s02"}),
    ],
)
def test_voice_item(spec, item):
    assert voice_item(spec) == item


def test_voice_item_rejects_unknown_engine():
    with pytest.raises(ValueError):
        voice_item("piper:amy")


def test_spoken_text_plain_and_per_engine():
    text = "vLLM runs on a GPU."
    assert spoken_text(text, KOKORO) == "vLLM runs on a GPU."
    assert spoken_text(text, "chatterbox:s02") == "vee el el em runs on a GPU."


def test_spoken_text_plurals_longest_first_and_word_boundaries():
    assert spoken_text("Two GPUs and Ollama.", KOKORO) == "Two GPUs and oh lah muh."
    assert spoken_text("The KV cache grows.", KOKORO) == "The K V cache grows."
    assert spoken_text("GPUX and xGPU stay.", KOKORO) == "GPUX and xGPU stay."


def test_spoken_text_star_falls_back_to_term():
    assert spoken_text("vLLM", "mine:s02", {"vLLM": {"chatterbox": "vee"}}) == "vLLM"


def test_spoken_text_empty_table():
    assert spoken_text("vLLM", KOKORO, {}) == "vLLM"


def test_unlisted_terms():
    lines = ["The GPU and two GPUs run vLLM.", "TensorRT and LoRA and fp16 and H100.", "Plain words only."]
    assert unlisted_terms(lines) == {
        "TensorRT": lines[1],
        "LoRA": lines[1],
        "fp16": lines[1],
        "H100": lines[1],
    }


def pending(voice_dir):
    path = Path(voice_dir) / "pending.json"
    return json.loads(path.read_text()) if path.exists() else []


def test_tts_queues_pending_once(tmp_path):
    path, estimate = tts("Hello there friend.", KOKORO, tmp_path)
    assert path is None
    assert estimate == pytest.approx(3 / voice.WORDS_PER_SECOND)
    assert tts("Hi.", KOKORO, tmp_path)[1] == 1.0
    tts("Hello there friend.", KOKORO, tmp_path)
    item, _ = pending(tmp_path)
    assert item == {"key": line_key("Hello there friend.", KOKORO), "text": "Hello there friend.", **voice_item(KOKORO)}
    assert len(pending(tmp_path)) == 2
    assert json.loads((tmp_path / "lines.json").read_text()) == ["Hello there friend.", "Hi."]
    assert json.loads((tmp_path / "index.json").read_text())[item["key"]] == "Hello there friend."


def test_tts_respelled_line_keeps_original(tmp_path):
    tts("Ollama is local.", KOKORO, tmp_path)
    [item] = pending(tmp_path)
    assert item["text"] == "oh lah muh is local."
    assert item["line"] == "Ollama is local."
    assert item["key"] == line_key("oh lah muh is local.", KOKORO)


def test_tts_sends_the_names_in_a_line_with_the_way_they_are_spoken(tmp_path, monkeypatch):
    monkeypatch.setattr(voice, "PRONUNCIATIONS", {"KV": {"*": "KV", "chatterbox": "kay vee"}, "RoPE": "rope"})
    tts("The KV cache and FooBar.", "chatterbox:s02", tmp_path)
    [item] = pending(tmp_path)
    assert item["names"] == {"KV": "kay vee", "FooBar": "FooBar"}


def test_tts_take_sets_seed_and_key(tmp_path):
    retake(tmp_path, "second", ["First line.", "Second line."])
    tts("Second line.", KOKORO, tmp_path)
    [item] = pending(tmp_path)
    assert item["seed"] == voice.DEFAULT_SEED + 1
    assert item["key"] == line_key("Second line.", KOKORO, 1)


def test_tts_cached_line_returns_path_and_duration(tmp_path):
    key = line_key("Cached.", KOKORO)
    write_line(tmp_path / f"{key}.wav", 1.5)
    path, duration = tts("Cached.", KOKORO, tmp_path)
    assert path == str(tmp_path / f"{key}.wav")
    assert duration == pytest.approx(1.5)
    assert pending(tmp_path) == []


def test_tts_queues_a_line_whose_audio_was_never_checked(tmp_path):
    key = line_key("Unchecked.", KOKORO)
    write_wav(tmp_path / f"{key}.wav", 1.5)
    assert tts("Unchecked.", KOKORO, tmp_path) == (None, 1.0)
    assert [item["key"] for item in pending(tmp_path)] == [key]


def test_collect_counts_missing(tmp_path):
    script = write_script(tmp_path, "One.\n\n[pause 1]\n\nTwo.\n")
    voice_dir = tmp_path / "voice"
    voice_dir.mkdir()
    write_line(voice_dir / f"{line_key('One.', KOKORO)}.wav", 1.0)
    entries, missing = collect(script, KOKORO, voice_dir)
    assert missing == 1
    assert len(entries) == 3
    assert [i["text"] for i in pending(voice_dir)] == ["Two."]


def test_retake_matches_case_insensitively_and_counts(tmp_path):
    lines = ["Alpha beta.", "Gamma BETA.", "Delta."]
    assert retake(tmp_path, "beta", lines) == [("Alpha beta.", 1), ("Gamma BETA.", 1)]
    assert retake(tmp_path, "gamma", lines) == [("Gamma BETA.", 2)]
    assert retake(tmp_path, "nothing", lines) == []


def test_retake_keys_uses_original_line(tmp_path):
    items = [{"key": "a", "text": "oh lah muh.", "line": "Ollama."}, {"key": "b", "text": "Other."}]
    assert retake_keys(tmp_path, items, ["a"]) == ["Ollama."]
    assert json.loads((tmp_path / "retakes.json").read_text()) == {"Ollama.": 1}


def test_a_new_take_skips_the_takes_that_were_given_up(tmp_path):
    save_takes(tmp_path, {"One.": 3, "Two.": 1})
    go_back_to_takes(tmp_path, {"One.": 1, "Two.": 1})
    assert load_takes(tmp_path) == {"One.": 1, "Two.": 1}
    assert retake(tmp_path, ".", ["One.", "Two."]) == [("One.", 4), ("Two.", 2)]


@pytest.mark.parametrize("t, text", [(0, "00:00:00,000"), (1.2345, "00:00:01,234"), (3725.5, "01:02:05,500"), (59.9996, "00:01:00,000")])
def test_srt_time(t, text):
    assert srt_time(t) == text


def narrated(tmp_path, script_text, durations, takes=None):
    script = write_script(tmp_path, script_text)
    voice_dir = tmp_path / "voice"
    voice_dir.mkdir()
    if takes:
        (voice_dir / "retakes.json").write_text(json.dumps(takes))
    for entry, seconds in zip([e for e in parse_script(script) if "text" in e], durations):
        take = (takes or {}).get(entry["text"], 0)
        write_line(voice_dir / f"{line_key(spoken_text(entry['text'], KOKORO), KOKORO, take)}.wav", seconds)
    return script, voice_dir


def test_assemble_timeline_and_outputs(tmp_path):
    script, voice_dir = narrated(tmp_path, "One two.\n\n[pause 1.5]\n\nThree four five.\n", [1.0, 2.0])
    out, lines, total = assemble(script, KOKORO, voice_dir, tmp_path / "out", gap=0.6, lead=0.5)
    timeline = json.loads((out / "timeline.json").read_text())
    assert lines == 2
    assert [(e["start"], e["end"]) for e in timeline] == [(0.5, 1.5), (3.6, 5.6)]
    assert total == pytest.approx(0.5 + 1.0 + 0.6 + 1.5 + 2.0 + 0.6)
    assert sf.info(str(out / "voiceover.wav")).duration == pytest.approx(total, abs=1e-3)
    assert timeline[1]["words"][0]["start"] == 3.6
    assert timeline[1]["words"][-1]["end"] == 5.6
    srt = (out / "subtitles.srt").read_text()
    assert "1\n00:00:00,500 --> 00:00:01,500\nOne two.\n" in srt
    assert "2\n00:00:03,600 --> 00:00:05,600\nThree four five.\n" in srt
    cap = json.loads((out / "captions.json").read_text())
    assert [c["text"] for c in cap] == ["One", " two.", "Three", " four", " five."]
    assert [c.get("pageBreakAfter", False) for c in cap] == [False, True, False, False, True]


def test_assemble_uses_take_and_word_file(tmp_path):
    script, voice_dir = narrated(tmp_path, "Hello again.\n", [1.0], takes={"Hello again.": 2})
    key = line_key("Hello again.", KOKORO, 2)
    words = [{"text": "Hello", "start": 0.1, "end": 0.4}, {"text": "again.", "start": 0.5, "end": 0.9}]
    (voice_dir / f"{key}.words.json").write_text(json.dumps(words))
    out, _, _ = assemble(script, KOKORO, voice_dir, tmp_path / "out", lead=0.5)
    [entry] = json.loads((out / "timeline.json").read_text())
    assert entry["file"] == f"{key}.wav"
    assert entry["words"] == [{"text": "Hello", "start": 0.6, "end": 0.9}, {"text": "again.", "start": 1.0, "end": 1.4}]


def test_assemble_missing_audio(tmp_path):
    script = write_script(tmp_path, "Not narrated.\n")
    (tmp_path / "voice").mkdir()
    with pytest.raises(FileNotFoundError):
        assemble(script, KOKORO, tmp_path / "voice", tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_assemble_names_every_line_without_checked_audio(tmp_path):
    script, voice_dir = narrated(tmp_path, "One.\n\n[pause 1]\n\nTwo.\n\nThree.\n", [1.0, 1.0, 1.0])
    for text in ("Two.", "Three."):
        (voice_dir / f"{line_key(text, KOKORO)}.check.json").unlink()
    with pytest.raises(FileNotFoundError) as refused:
        assemble(script, KOKORO, voice_dir, tmp_path / "out")
    message = str(refused.value)
    assert "line 2: Two." in message and "line 3: Three." in message and "One." not in message


def test_assemble_command_refuses_in_plain_words(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(voice, "WORK", tmp_path / "work")
    folder = tmp_path / "topic"
    folder.mkdir()
    assert cli.main(["assemble", str(write_script(folder, "Not narrated.\n"))]) == 1
    err = capsys.readouterr().err
    assert "line 1: Not narrated." in err and "make voiceover video=topic" in err


def test_assemble_rejects_mixed_rates(tmp_path):
    script, voice_dir = narrated(tmp_path, "One.\n\nTwo.\n", [1.0, 1.0])
    write_wav(voice_dir / f"{line_key('Two.', KOKORO)}.wav", 1.0, sr=22050)
    with pytest.raises(ValueError, match="mixed sample rates"):
        assemble(script, KOKORO, voice_dir, tmp_path / "out")


def test_assemble_needs_a_line(tmp_path):
    script = write_script(tmp_path, "[pause 1]\n")
    (tmp_path / "voice").mkdir()
    with pytest.raises(ValueError, match="no narration lines"):
        assemble(script, KOKORO, tmp_path / "voice", tmp_path / "out")


def test_captions_empty_line_skips_page_break():
    assert captions([{"words": []}]) == []
