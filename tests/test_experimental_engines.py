import csv
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

KIT = Path(__file__).resolve().parents[1] / "voice_kit"
sys.path[:0] = [str(KIT), str(KIT / "engines")]

import downloads  # noqa: E402
import heldout  # noqa: E402
import refs  # noqa: E402, F401

LOADERS = ("AutoTokenizer", "AutoModelForCausalLM", "DacModel", "DiaFeatureExtractor", "DiaTokenizer", "DiaForConditionalGeneration")


class Stopped(Exception):
    pass


@pytest.fixture
def engine(monkeypatch):
    loaded = []

    def loader(name):
        def from_pretrained(source, **_):
            loaded.append((name, str(source)))
            return MagicMock()

        return SimpleNamespace(from_pretrained=from_pretrained)

    transformers = SimpleNamespace(DiaProcessor=MagicMock(), **{name: loader(name) for name in LOADERS})
    stubs = dict(
        librosa=MagicMock(),
        torch=MagicMock(**{"cuda.is_available.return_value": False}),
        peft=MagicMock(),
        snac=SimpleNamespace(SNAC=loader("SNAC")),
        transformers=transformers,
        device=SimpleNamespace(pick_device=lambda training=False: "cpu"),
    )
    for name, stub in stubs.items():
        monkeypatch.setitem(sys.modules, name, stub)
    monkeypatch.setattr(downloads, "hub", lambda name: Path("/pinned") / name)
    for name in ("orpheus", "dia_gen"):
        monkeypatch.delitem(sys.modules, name, raising=False)

    def load(name):
        return __import__(name)

    yield SimpleNamespace(load=load, loaded=loaded)
    for name in ("orpheus", "dia_gen"):
        sys.modules.pop(name, None)


def test_orpheus_loads_only_pinned_models(engine):
    engine.load("orpheus").load(None)
    assert sorted(engine.loaded) == [
        ("AutoModelForCausalLM", "/pinned/orpheus"),
        ("AutoTokenizer", "/pinned/orpheus"),
        ("SNAC", "/pinned/snac"),
    ]


def test_dia_loads_only_pinned_models_and_its_codec(engine, tmp_path):
    (tmp_path / "items.json").write_text("[]")
    engine.load("dia_gen").main(tmp_path / "items.json", tmp_path / "out")
    assert sorted(engine.loaded) == [
        ("DacModel", "/pinned/dia-codec"),
        ("DiaFeatureExtractor", "/pinned/dia"),
        ("DiaForConditionalGeneration", "/pinned/dia"),
        ("DiaTokenizer", "/pinned/dia"),
    ]


def test_orpheus_never_trains_on_held_out_or_unverified_clips(engine, tmp_path, monkeypatch):
    rows = [("s01", "OK", "Fresh bread."), ("s02", "OK", "Measure twice."), ("f01", "FREE", "Free talk."), ("s03", "CHECK", "Other.")]
    with open(tmp_path / "manifest.csv", "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "status", "file", "text"])
        writer.writerows([id, status, f"{id}.wav", text] for id, status, text in rows)
    (tmp_path / "heldout.txt").write_text("Measure twice.\n")
    monkeypatch.setattr(heldout, "LIST", tmp_path / "heldout.txt")
    orpheus = engine.load("orpheus")
    encoded = []
    monkeypatch.setattr(orpheus, "CLIPS", tmp_path)
    monkeypatch.setattr(orpheus, "encode_audio", lambda snac, path: encoded.append(path.name) or [])
    monkeypatch.setattr(orpheus, "prompt_ids", lambda tokenizer, text: [])
    monkeypatch.setattr(orpheus, "get_peft_model", MagicMock(side_effect=Stopped))
    with pytest.raises(Stopped):
        orpheus.train(1, "run")
    assert encoded == ["s01.wav", "f01.wav"]


def test_no_engine_names_a_model_to_download_itself():
    for path in (KIT / "engines").glob("*.py"):
        source = path.read_text()
        for repo in downloads.HUB.values():
            assert repo.repo not in source, path.name


def test_orpheus_records_how_long_each_line_took(engine, tmp_path, monkeypatch):
    orpheus = engine.load("orpheus")
    monkeypatch.setattr(orpheus, "load", lambda adapter: (None, None, None))
    monkeypatch.setattr(orpheus, "speak", lambda *_: np.zeros(240))
    (tmp_path / "items.json").write_text(json.dumps([{"key": "a", "text": "Hello."}]))
    orpheus.generate(tmp_path / "items.json", tmp_path / "out", None)
    assert list(json.loads((tmp_path / "out/usage.json").read_text())["seconds"]) == ["a"]
