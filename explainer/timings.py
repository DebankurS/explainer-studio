import json
from datetime import UTC, datetime
from pathlib import Path


def read_stages(path):
    stages = []
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        name, seconds, lines, attempt = (line.split("\t") + ["", "", "", "0"])[:4]
        stage = {"stage": name, "seconds": float(seconds), "attempt": int(attempt or 0)}
        if lines:
            stage["lines"] = int(lines)
        stages.append(stage)
    return stages


def totals(stages):
    out = {}
    for s in stages:
        t = out.setdefault(s["stage"], {"seconds": 0.0})
        t["seconds"] += s["seconds"]
        if "lines" in s:
            t["lines"] = t.get("lines", 0) + s["lines"]
    return out


def summary(stages, total, kind="narrate"):
    parts = [
        f"{name} {t['seconds']:.1f}s" + (f" ({t['lines']} line{'s' * (t['lines'] != 1)})" if "lines" in t else "")
        for name, t in totals(stages).items()
    ]
    return f"{kind} timings: " + " · ".join(parts + [f"total {total:.1f}s"])


def record(stages, total, video, kind, status, engine, compute):
    return {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "video": video,
        "kind": kind,
        "status": status,
        "engine": engine or None,
        "compute": compute or None,
        "attempts": max((s["attempt"] for s in stages), default=0) + 1,
        "total": round(total, 2),
        "stages": stages,
    }


def report(path, work, video, kind, status, total, engine="", compute=""):
    stages = read_stages(path)
    print(summary(stages, total, kind))
    rec = record(stages, total, video, kind, status, engine, compute)
    folder = Path(work) / video
    if folder.is_dir():
        with (folder / "timings.jsonl").open("a") as f:
            f.write(json.dumps(rec) + "\n")
    return rec
