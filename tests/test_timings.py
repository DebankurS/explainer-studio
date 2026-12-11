import json

import pytest

from explainer.timings import read_stages, report, summary, totals

ROWS = "collect\t4.10\t\t0\ngenerate\t90.00\t31\t0\nverify\t30.00\t31\t0\ncollect\t1.00\t\t1\ngenerate\t2.30\t2\t1\nverify\t8.70\t2\t1\nlevel\t6.00\t\t1\n"


def write_rows(tmp_path, rows=ROWS):
    path = tmp_path / "stages.tsv"
    path.write_text(rows)
    return path


def test_read_stages(tmp_path):
    stages = read_stages(write_rows(tmp_path))
    assert stages[0] == {"stage": "collect", "seconds": 4.1, "attempt": 0}
    assert stages[1] == {"stage": "generate", "seconds": 90.0, "attempt": 0, "lines": 31}
    assert stages[-1]["attempt"] == 1


def test_totals_sum_attempts_in_first_seen_order(tmp_path):
    t = totals(read_stages(write_rows(tmp_path)))
    assert list(t) == ["collect", "generate", "verify", "level"]
    assert t["generate"]["seconds"] == pytest.approx(92.3)
    assert t["generate"]["lines"] == 33
    assert "lines" not in t["level"]


def test_summary(tmp_path):
    line = summary(read_stages(write_rows(tmp_path)), 150.04)
    assert line == "narrate timings: collect 5.1s · generate 92.3s (33 lines) · verify 38.7s (33 lines) · level 6.0s · total 150.0s"


def test_report_appends_one_record_per_run(tmp_path, capsys):
    work = tmp_path / "work"
    (work / "demo").mkdir(parents=True)
    path = write_rows(tmp_path)
    report(path, work, "demo", "narrate", 0, 150.0, "chatterbox", "ssh")
    report(path, work, "demo", "narrate", 1, 10.0, "chatterbox", "ssh")
    records = [json.loads(line) for line in (work / "demo" / "timings.jsonl").read_text().splitlines()]
    assert len(records) == 2
    first = records[0]
    assert {k: first[k] for k in ("video", "kind", "status", "engine", "compute", "attempts", "total")} == {
        "video": "demo",
        "kind": "narrate",
        "status": 0,
        "engine": "chatterbox",
        "compute": "ssh",
        "attempts": 2,
        "total": 150.0,
    }
    assert len(first["stages"]) == 7
    assert records[1]["status"] == 1
    assert capsys.readouterr().out.count("narrate timings:") == 2


def test_report_without_work_folder_only_prints(tmp_path, capsys):
    report(write_rows(tmp_path, "render\t12.5\t\t0\n"), tmp_path / "missing", "demo", "render", 0, 13.0)
    assert capsys.readouterr().out.strip() == "render timings: render 12.5s · total 13.0s"
    assert not (tmp_path / "missing").exists()


def test_empty_run(tmp_path):
    stages = read_stages(write_rows(tmp_path, ""))
    assert stages == []
    assert summary(stages, 0.5) == "narrate timings: total 0.5s"
