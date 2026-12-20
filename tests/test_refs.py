import csv
import importlib
import json
import sys
import types
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

VK = Path(__file__).resolve().parents[1] / "voice_kit"
sys.path.insert(0, str(VK))
sys.path.insert(0, str(VK / "engines"))

import refs  # noqa: E402

SR = 1000
CLIPS = {"a": (4, 0.1, "OK"), "b": (7, 0.2, "FREE"), "c": (12, 0.3, "OK"), "d": (2, 0.4, "CHECK")}


@pytest.fixture
def kit(tmp_path, monkeypatch):
    folder = tmp_path / "clips"
    folder.mkdir()
    with open(folder / "manifest.csv", "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["file", "status", "text", "tone", "tone_db"])
        for name, (seconds, level, status) in CLIPS.items():
            sf.write(folder / f"{name}.wav", np.full(seconds * SR, level), SR, subtype="PCM_24")
            writer.writerow([f"{name}.wav", status, f"text {name}", "ok", "0"])
    monkeypatch.setattr(refs, "ROOT", tmp_path)
    return tmp_path


def layout(path):
    audio, sr = sf.read(path)
    edges = [0, *(np.flatnonzero(np.abs(np.diff(audio)) > 0.01) + 1), len(audio)]
    return [(round(float(audio[s]), 2), (e - s) / sr) for s, e in zip(edges, edges[1:])]


def test_default_reference_keeps_order_gap_and_tail(kit):
    path, text = refs.build_ref("a+b")
    assert Path(path) == kit / "generated" / "refs" / "clips_a+b.wav"
    assert layout(path) == [(0.1, 4), (0, 0.35), (0.2, 7), (0, 1)]
    assert text == "text a text b"


def test_default_single_clip_is_used_as_recorded(kit):
    assert refs.build_ref("c") == (str(kit / "clips" / "c.wav"), "text c")


def test_capped_reference_has_no_tail_and_cuts_the_last_clip(kit):
    path, _ = refs.build_ref("a+b", tail=0, max_seconds=10)
    assert layout(path) == [(0.1, 4), (0, 0.35), (0.2, 5.65)]


def test_reference_under_the_cap_is_whole(kit):
    path, _ = refs.build_ref("a+d", tail=0, max_seconds=10)
    assert layout(path) == [(0.1, 4), (0, 0.35), (0.4, 2)]


def test_the_tail_counts_towards_the_cap(kit):
    path, _ = refs.build_ref("a+d", max_seconds=7)
    assert layout(path) == [(0.1, 4), (0, 0.35), (0.4, 2), (0, 0.65)]


def test_a_sliver_of_the_next_clip_is_left_out(kit):
    path, _ = refs.build_ref("b+a", tail=0, max_seconds=8)
    assert layout(path) == [(0.2, 7)]


def test_single_clip_is_cut_only_when_over_the_cap(kit):
    path, _ = refs.build_ref("c", tail=0, max_seconds=10)
    assert layout(path) == [(0.3, 10)]
    assert sf.info(kit / "clips" / "c.wav").duration == 12
    assert refs.build_ref("a", tail=0, max_seconds=10)[0] == str(kit / "clips" / "a.wav")


def test_likeness_puts_the_best_clip_first(kit):
    path, text = refs.build_ref("a+b", tail=0, max_seconds=10, likeness={"a": 0.8, "b": 0.9})
    assert layout(path) == [(0.2, 7), (0, 0.35), (0.1, 2.65)]
    assert text == "text b text a"


def test_capped_and_default_references_never_share_a_file(kit):
    default, _ = refs.build_ref("a+b")
    before = Path(default).read_bytes()
    capped, _ = refs.build_ref("a+b", tail=0, max_seconds=10)
    assert capped != default
    assert Path(default).read_bytes() == before


def test_clip_likeness_compares_every_clip_with_the_verified_ones(kit):
    vectors = {"a": [1, 0], "b": [2, 2], "c": [0, 3], "d": [-1, 0]}
    scores = refs.clip_likeness(lambda paths: [vectors[p.stem] for p in paths])
    assert max(scores, key=scores.get) == "b"
    assert scores["d"] < 0


def test_clip_likeness_without_verified_clips_keeps_the_given_order(kit):
    manifest = kit / "clips" / "manifest.csv"
    manifest.write_text(manifest.read_text().replace("OK", "CHECK").replace("FREE", "CHECK"))
    assert refs.clip_likeness(lambda paths: pytest.fail("nothing to compare")) == {}


class FakeEncoder:
    calls = 0

    def embeds_from_wavs(self, wavs, sample_rate):
        FakeEncoder.calls += 1
        return np.array([[1.0, 0.0] if round(float(w[0]), 1) == 0.1 else [0.5, 1.0] for w in wavs])


class FakeChatterbox:
    sr = SR
    prepared = []

    def __init__(self):
        self.ve = FakeEncoder()

    @classmethod
    def from_pretrained(cls, device):
        return cls()

    def prepare_conditionals(self, path, exaggeration):
        FakeChatterbox.prepared.append(layout(path))

    def generate(self, text, **kwargs):
        wav = types.SimpleNamespace(numpy=lambda: np.zeros(SR))
        return types.SimpleNamespace(squeeze=lambda i: types.SimpleNamespace(cpu=lambda: wav))


@pytest.fixture
def chatterbox_gen(monkeypatch):
    modules = {
        "torch": {"manual_seed": lambda seed: None},
        "librosa": {"load": lambda path, sr: sf.read(path)},
        "device": {"pick_device": lambda: "cpu"},
        "chatterbox": {},
        "chatterbox.tts": {"ChatterboxTTS": FakeChatterbox},
    }
    for name, attrs in modules.items():
        module = types.ModuleType(name)
        vars(module).update(attrs)
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.delitem(sys.modules, "chatterbox_gen", raising=False)
    monkeypatch.setattr(FakeEncoder, "calls", 0)
    monkeypatch.setattr(FakeChatterbox, "prepared", [])
    yield importlib.import_module("chatterbox_gen")
    sys.modules.pop("chatterbox_gen", None)


def run(module, folder, specs):
    items = [{"key": f"k{i}", "text": "hi", "ref": spec} for i, spec in enumerate(specs)]
    (folder / "pending.json").write_text(json.dumps(items))
    module.main(folder / "pending.json", folder / "out")


def test_chatterbox_hears_the_best_clip_first_within_its_limit(kit, chatterbox_gen):
    run(chatterbox_gen, kit, ["a+b", "a+b", "a+d"])
    assert FakeChatterbox.prepared == [[(0.2, 7), (0, 0.35), (0.1, 2.65)], [(0.4, 2), (0, 0.35), (0.1, 4)]]
    assert FakeEncoder.calls == 1


def test_chatterbox_with_one_clip_skips_the_comparison(kit, chatterbox_gen):
    run(chatterbox_gen, kit, ["a"])
    assert FakeChatterbox.prepared == [[(0.1, 4)]]
    assert FakeEncoder.calls == 0
