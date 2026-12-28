import hashlib
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "voice_kit"))

import downloads  # noqa: E402

DATA = b"model weights"
SHA = hashlib.sha256(DATA).hexdigest()


@pytest.fixture
def pinned(tmp_path, monkeypatch):
    source = tmp_path / "published.bin"
    source.write_bytes(DATA)
    monkeypatch.setitem(downloads.FILES, "demo", downloads.File("models/demo.bin", source.as_uri(), SHA))
    return SimpleNamespace(root=tmp_path / "kit", source=source, target=tmp_path / "kit/models/demo.bin")


def test_a_download_with_the_right_checksum_is_kept(pinned):
    assert downloads.ensure("demo", pinned.root) == pinned.target
    assert pinned.target.read_bytes() == DATA


def test_a_download_with_the_wrong_checksum_is_refused(pinned):
    pinned.source.write_bytes(b"something else")
    with pytest.raises(SystemExit, match="checksum"):
        downloads.ensure("demo", pinned.root)
    assert list(pinned.target.parent.iterdir()) == []


def test_an_existing_file_is_checked_and_never_replaced(pinned):
    pinned.target.parent.mkdir(parents=True)
    pinned.target.write_bytes(b"mine")
    with pytest.raises(SystemExit, match="demo.bin"):
        downloads.ensure("demo", pinned.root)
    assert pinned.target.read_bytes() == b"mine"


def test_an_existing_good_file_is_not_downloaded_again(pinned):
    downloads.ensure("demo", pinned.root)
    pinned.source.unlink()
    assert downloads.ensure("demo", pinned.root) == pinned.target


def hub_with(monkeypatch, tmp_path, sha):
    asked = []

    def hf_hub_download(repo_id, filename, revision):
        asked.append((repo_id, filename, revision))
        path = tmp_path / "snapshots" / revision / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(DATA)
        return str(path)

    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(hf_hub_download=hf_hub_download))
    monkeypatch.setitem(downloads.HUB, "demo", downloads.Repo("a/b", "rev1", {"sub/x.bin": sha, "y.bin": sha}))
    return asked


def test_hub_models_come_from_their_pinned_revision(monkeypatch, tmp_path):
    asked = hub_with(monkeypatch, tmp_path, SHA)
    assert downloads.hub("demo") == tmp_path / "snapshots/rev1"
    assert asked == [("a/b", "sub/x.bin", "rev1"), ("a/b", "y.bin", "rev1")]


def test_hub_models_with_the_wrong_checksum_are_refused(monkeypatch, tmp_path):
    hub_with(monkeypatch, tmp_path, "0" * 64)
    with pytest.raises(SystemExit, match="checksum"):
        downloads.hub("demo")


def test_every_pin_has_a_full_checksum_and_a_fixed_version():
    for file in downloads.FILES.values():
        assert re.fullmatch(r"[0-9a-f]{64}", file.sha256)
        assert "/main/" not in file.url
    for repo in downloads.HUB.values():
        assert re.fullmatch(r"[0-9a-f]{40}", repo.revision)
        assert all(re.fullmatch(r"[0-9a-f]{64}", sha) for sha in repo.files.values())


def test_whisper_cpp_is_the_same_commit_natively_and_in_the_image():
    native = (ROOT / "scripts/compute.sh").read_text()
    image = (ROOT / "gpu/Dockerfile").read_text()
    for name in ("WHISPER_CPP_REF", "WHISPER_CPP_COMMIT"):
        pins = [re.search(rf"^(?:ARG )?{name}=(\S+)$", text, re.M).group(1) for text in (native, image)]
        assert pins[0] == pins[1]
    assert re.fullmatch(r"[0-9a-f]{40}", pins[0])


def test_gpu_projects_install_exactly_what_is_locked():
    installs = [line for line in (ROOT / "scripts/compute.sh").read_text().splitlines() if "uv sync --quiet" in line]
    worker = installs[:2]
    assert len(worker) == 2 and all("uv sync --quiet --locked" in line for line in worker)
