import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from explainer import app, cli
from explainer.result import Result

HEAVY = ("numpy", "soundfile", "scipy", "manim", "kokoro_onnx")


def run(capsys, *argv):
    code = app.main(list(argv))
    out, err = capsys.readouterr()
    return code, out, err


def help_of(capsys, *argv):
    with pytest.raises(SystemExit) as stop:
        app.main([*argv, "--help"])
    assert stop.value.code == 0
    return capsys.readouterr().out


@pytest.fixture
def sheet(monkeypatch):
    def use(answer):
        def fake(video, every=None, file=None):
            if isinstance(answer, BaseException):
                raise answer
            print("progress")
            return answer

        monkeypatch.setattr("explainer.sheet.sheet", fake)

    return use


GOOD = Result(True, "sheet", "topic", message="Made 1 sheet.", files=["/tmp/sheet_01.png"], next="Look at it.")
BAD = Result(False, "sheet", "topic", reason="no_video_file", message="Nothing yet.", next="make draft video=topic")


def test_help_starts_with_the_everyday_path(capsys):
    text = help_of(capsys)
    places = [text.index(f"explainer {name} gradient_descent") for name in ("new", "draft", "finish", "sheet")]
    assert places == sorted(places)
    assert not [step for step in app.INTERNAL if re.search(rf"\b{step}\b", text)]


@pytest.mark.parametrize("name", app.COMMANDS)
def test_each_command_has_its_own_help(capsys, name):
    text = help_of(capsys, name)
    assert f"usage: explainer {name}" in text
    assert "--json" in text


def test_options_only_make_uses_are_not_shown(capsys):
    text = help_of(capsys, "sheet") + help_of(capsys, "setup")
    assert not [option for option in ("--every", "--file", "--training", "--models-only") if option in text]
    assert "--check" in text


def test_setup_takes_no_video(capsys):
    assert "example: explainer setup\n" in help_of(capsys, "setup")
    assert "explainer setup gradient_descent" not in help_of(capsys)
    assert run(capsys, "setup", "topic")[0] == 2


def test_help_loads_no_large_packages():
    code = f"import sys\nfrom explainer.app import main\ntry: main(['--help'])\nexcept SystemExit: pass\nprint([m for m in {HEAVY} if m in sys.modules])"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert result.stdout.splitlines()[-1] == "[]"


def test_success_prints_the_result(capsys, sheet):
    sheet(GOOD)
    code, out, err = run(capsys, "sheet", "topic")
    assert code == 0
    assert out.splitlines() == ["Made 1 sheet.", "  /tmp/sheet_01.png", "Next: Look at it."]
    assert err == "progress\n"


def test_failure_exits_1_and_goes_to_standard_error(capsys, sheet):
    sheet(BAD)
    code, out, err = run(capsys, "sheet", "topic")
    assert (code, out) == (1, "")
    assert "Nothing yet." in err and "Next: make draft video=topic" in err


def test_text_shortens_paths_below_the_current_folder(capsys, sheet, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    sheet(Result(True, "sheet", "topic", message="Done.", files=[str(tmp_path / "a" / "b.png"), "/elsewhere/c.png"]))
    assert run(capsys, "sheet", "topic")[1].splitlines()[1:] == [f"  {Path('a/b.png')}", "  /elsewhere/c.png"]
    assert json.loads(run(capsys, "sheet", "topic", "--json")[1])["files"][0] == str(tmp_path / "a" / "b.png")


@pytest.mark.parametrize(("answer", "code"), [(GOOD, 0), (BAD, 1)])
def test_json_is_the_only_thing_on_standard_output(capsys, sheet, answer, code):
    sheet(answer)
    got, out, err = run(capsys, "sheet", "topic", "--json")
    assert got == code
    assert json.loads(out) == answer.as_dict()
    assert list(json.loads(out)) == ["ok", "command", "video", "reason", "message", "problems", "files", "next"]
    assert err == "progress\n"


def test_json_can_come_first(capsys, sheet):
    sheet(GOOD)
    assert json.loads(run(capsys, "--json", "sheet", "topic")[1])["ok"]


@pytest.mark.parametrize(
    "argv",
    [
        ["sheet", "topic", "--bogus"],
        ["bogus"],
        [],
        ["sheet", "topic", "--every", "0"],
        ["sheet", "a", "b"],
        ["new", "a", "b"],
        ["draft", "a", "b"],
    ],
)
def test_wrong_usage_exits_2(capsys, argv):
    code, out, err = run(capsys, *argv)
    assert (code, out) == (2, "")
    assert "Next: explainer" in err
    code, out, err = run(capsys, *argv, "--json")
    result = json.loads(out)
    assert (code, err) == (2, "")
    assert (result["ok"], result["reason"]) == (False, "wrong_usage")
    assert result["next"].startswith("explainer")


@pytest.mark.parametrize("extra", [[], ["--json"]])
def test_without_a_person_a_missing_name_stops_the_command(extra):
    command = [sys.executable, "-c", "import sys; from explainer.app import main; sys.exit(main())", "sheet", *extra]
    result = subprocess.run(command, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30)
    assert result.returncode == 2
    assert "<name>" in (result.stdout if extra else result.stderr)
    if extra:
        assert json.loads(result.stdout)["reason"] == "missing_option"


def test_a_person_is_asked_for_the_missing_name(capsys, monkeypatch, sheet):
    sheet(GOOD)
    monkeypatch.setattr(app, "person_present", lambda: True)
    monkeypatch.setattr("builtins.input", lambda: "topic")
    code, out, err = run(capsys, "sheet")
    assert code == 0
    assert "Which video?" in err and "Which video?" not in out


@pytest.mark.parametrize("answer", ["", EOFError()])
def test_no_answer_is_a_missing_name(capsys, monkeypatch, answer):
    def reply():
        if answer:
            raise answer
        return ""

    monkeypatch.setattr(app, "person_present", lambda: True)
    monkeypatch.setattr("builtins.input", reply)
    assert run(capsys, "sheet")[0] == 2


def test_json_never_asks(capsys, monkeypatch):
    monkeypatch.setattr(app, "person_present", lambda: True)
    monkeypatch.setattr("builtins.input", lambda: pytest.fail("asked"))
    assert run(capsys, "sheet", "--json")[0] == 2


@pytest.mark.parametrize(("error", "reason"), [(RuntimeError("boom"), "unexpected_error"), (KeyboardInterrupt(), "stopped")])
def test_a_crash_is_still_one_result(capsys, sheet, error, reason):
    sheet(error)
    code, out, err = run(capsys, "sheet", "topic", "--json")
    assert code == 1
    assert json.loads(out)["reason"] == reason
    assert ("boom" in err) == (reason == "unexpected_error")


@pytest.mark.parametrize(
    ("argv", "target"),
    [
        (["draft", "topic"], "make draft video=topic"),
        (["finish", "one", "two"], 'make finish video="one two"'),
        (["draft"], "make draft video=<name>"),
    ],
)
def test_commands_that_are_not_ready_name_the_make_target(capsys, argv, target):
    code, out, _ = run(capsys, *argv, "--json")
    result = json.loads(out)
    assert (code, result["reason"], result["next"]) == (1, "not_ready", target)


def test_internal_steps_still_work(capsys):
    assert run(capsys, "format-args", "topic", "--format", "vertical")[1].startswith("name=topic.vertical ")


def test_every_internal_step_is_passed_on(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    steps = re.search(r"\{([^}]+)\}", capsys.readouterr().out).group(1)
    assert set(steps.split(",")) == set(app.INTERNAL)
