import sys
from importlib import import_module
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

docs = import_module("check_agent_docs")


def problems(text, in_fence=False):
    return docs.check_line(ROOT / "AGENTS.md", text, in_fence)


@pytest.mark.parametrize(
    "text",
    [
        "Run `explainer sheet <topic>`.",
        "Run `uv run explainer sheet <topic> --json`.",
        "`explainer --help`, the explainer studio, `make install`, `from explainer import tts`",
        "`explainer/voice.py`",
        "Run `explainer voice train <version> --epochs 5`, then `explainer voice status`.",
        "`explainer voice --help`",
        "`explainer setup --gpu`",
        "`explainer finish <topic> --4k`",
    ],
)
def test_real_commands_pass(text):
    assert problems(text) == []


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("`explainer bogus x`", "'bogus'"),
        ("`explainer collect x`", "'collect'"),
        ("`explainer render x --8k`", "'--8k'"),
        ("`explainer sheet x --bogus`", "'--bogus'"),
        ("`explainer voice bogus`", "'voice bogus'"),
        ("`explainer voice status --epochs 5`", "'--epochs'"),
        ("`explainer sheet x --every 5`", "'--every'"),
        ("`explainer sheet x --json && explainer bogus`", "'bogus'"),
        ("`make draft video=x`", "make draft is going away"),
    ],
)
def test_wrong_commands_are_reported(text, problem):
    found = problems(text)
    assert len(found) == 1 and problem in found[0]


def test_fenced_commands_are_checked():
    assert problems("explainer bogus", in_fence=True)


@pytest.mark.parametrize("fields", [import_module("explainer.command").Command, docs.app.Result])
def test_type_hints_are_not_evaluated_so_an_older_python3_can_run_the_check(fields):
    assert all(isinstance(hint, str) for hint in fields.__annotations__.values())


@pytest.mark.parametrize(
    "text",
    [
        "`timeline.json`, `config.env`, `voiceover.wav`, `dev.py`",
        "`CHECK_VERSION`, `EXPLAINER_REMOTE=yes`",
        "`tts()`, `self.vo()`, `useSafeArea()`",
        "cleanup.sh and OLD_LIMIT without backticks",
        "`requirements.txt`",
        "`bash compute.sh --all`, `cp timeline.json captions.json`, `<name>.srt`",
        "`notes/kubernetes-intro.md`, `explainer play my_folder/2_part`",
    ],
)
def test_names_that_exist_pass(text):
    assert problems(text) == []


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("`cleanup.sh`", "cleanup.sh"),
        ("`bash cleanup.sh`", "cleanup.sh"),
        ("`cleanup.sh --all`", "cleanup.sh"),
        ("`cp timeline.json 'old.json'.`", "old.json"),
        ("`time.json`", "time.json"),
        ("`OLD_LIMIT`", "OLD_LIMIT"),
        ("`EXPLAINER_REMOT=yes`", "EXPLAINER_REMOT"),
        ("`speak_every_line()`", "speak_every_line"),
        ("`self.tts_all()`", "tts_all"),
    ],
)
def test_names_that_are_gone_are_reported(text, name):
    assert any(f"{name} isn't a tracked file" in problem for problem in problems(text))


def test_a_name_that_only_a_test_or_a_document_holds_is_gone():
    assert "test_names_that_are_gone_are_reported" in (ROOT / "tests/test_check_agent_docs.py").read_text()
    assert problems("`test_names_that_are_gone_are_reported()`")


def test_the_exceptions_are_few_have_a_reason_and_are_all_needed():
    assert len(docs.EXCEPTIONS) <= 5 and all(docs.EXCEPTIONS.values())
    documents = "\n".join(path.read_text() for path in [*docs.DOCS, *docs.OTHER_DOCS])
    for name in docs.EXCEPTIONS:
        assert not docs.is_known(name) and f"`{name}`" in documents, f"{name} no longer needs an exception"


@pytest.mark.parametrize(
    "text",
    [
        "`CHECK_VERSION` in `explainer/checks.py`",
        "`EVERYDAY` or `OTHERS` in `explainer/video_commands.py`",
        "`parts()` in `voice_kit/made_by.py`",
        "`CPU_JOBS` in `worker_queue.py`",
        "`GPU_HOST` in `config.env`",
        "`explainer move`, `playlists()` and `parts()` in `results.py`",
    ],
)
def test_a_name_in_the_file_that_holds_it_passes(text):
    assert problems(text) == []


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("`CHECK_VERSION` in `explainer/formats.py`", "CHECK_VERSION isn't in explainer/formats.py"),
        ("`CPU_JOBS` or `EVERYDAY` in `explainer/video_commands.py`", "CPU_JOBS isn't in explainer/video_commands.py"),
        ("`run_scene()` in `results.py`", "run_scene isn't in results.py"),
        ("`CHECK_VERSION` in `config.env`", "CHECK_VERSION isn't in config.env"),
    ],
)
def test_a_name_that_moved_to_another_file_is_reported(text, problem):
    assert problems(text) == [problem]


@pytest.mark.parametrize(
    "link", ["#rules", "CONTRIBUTING.md#releases", "docs/STYLES.md#vertical-and-4k", "docs/STYLES.md", "https://example.com/#x"]
)
def test_links_to_headings_that_exist_pass(link):
    assert problems(f"[text]({link})") == []


@pytest.mark.parametrize("link", ["#ruls", "CONTRIBUTING.md#release", "docs/STYLES.md#Vertical-and-4K"])
def test_links_to_headings_that_are_gone_are_reported(link):
    (problem,) = problems(f"[text]({link})")
    assert f"has no heading #{link.split('#')[1]}" in problem


def test_headings_get_the_addresses_that_github_gives_them(tmp_path):
    page = tmp_path / "page.md"
    page.write_text(
        "# The `explainer` shortcut\n## Set-up, [now](x.md)!\n## Same\n## Same\n## Same ##\n```bash\n# not a heading\n```\n## 🔍 Look\n"
    )
    assert docs.headings(page) == {"the-explainer-shortcut", "set-up-now", "same", "same-1", "same-2", "-look"}


def test_every_setting_has_to_be_described():
    example = "GPU_HOST=\n# KOKORO_JOBS=\nREC_DEVICE=\n"
    described = ["Set `GPU_HOST=<name>`.", "`KOKORO_JOBS` sets the number, `REC_DEVICE` the mic."]
    assert docs.undescribed_settings(example, described) == []
    found = docs.undescribed_settings(example, ["Set `GPU_HOST=<name>` and REC_DEVICE.", "`MY_KOKORO_JOBS`"])
    assert [problem.split()[-1] for problem in found] == ["KOKORO_JOBS", "REC_DEVICE"]


def test_every_guide_needs_a_row_in_the_readme():
    readme = "[x](docs/OTHER.md)\n## Documentation\n\n| [`docs/A.md`](docs/A.md) | a |\n| [`docs/agents/`](docs/agents/) | b |\n\n## Next\n| [c](docs/C.md) |\n"
    assert docs.unlisted_documents(readme, ["docs/A.md", "docs/agents/new.md", "docs/image.png", "voice_kit/README.md"]) == []
    found = docs.unlisted_documents(readme, ["docs/OTHER.md", "docs/C.md", "docs/more/new.md"])
    assert [problem.split()[-4] for problem in found] == ["docs/OTHER.md", "docs/C.md", "docs/more/new.md"]


def test_the_whole_check_passes_and_fails_with_the_file_and_line(tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit) as done:
        docs.main()
    assert done.value.code == 0
    page = tmp_path / "page.md"
    page.write_text("fine\n\nRun `cleanup.sh`.\n")
    monkeypatch.setattr(docs, "ROOT", tmp_path)
    monkeypatch.setattr(docs, "DOCS", [page])
    monkeypatch.setattr(docs, "OTHER_DOCS", [])
    monkeypatch.setattr(docs, "undescribed_settings", lambda *_: ["config.example.env: no document describes X"])
    monkeypatch.setattr(docs, "unlisted_documents", lambda *_: ["README.md: no row for docs/X.md"])
    with pytest.raises(SystemExit) as done:
        docs.main()
    shown = capsys.readouterr().out
    assert (
        done.value.code == 1
        and "page.md:3: cleanup.sh isn't" in shown
        and "no document describes X" in shown
        and "no row for docs/X.md" in shown
    )
