import json
import os
import re
import sys
import urllib.request
from datetime import date
from pathlib import Path

REPO = os.environ.get("GITHUB_REPOSITORY", "DebankurS/explainer-studio")
TOKEN = os.environ.get("TRAFFIC_TOKEN") or os.environ.get("GH_TOKEN", "")


def fetch(url, accept="application/vnd.github+json"):
    headers = {"Accept": accept, "User-Agent": "explainer-studio-stats"}
    if TOKEN and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {TOKEN}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
        return r.read().decode()


def api(path):
    return json.loads(fetch(f"https://api.github.com/repos/{REPO}{path}"))


def skills_sh_installs():
    try:
        text = fetch(f"https://skills.sh/{REPO.lower()}", accept="text/html")
    except OSError:
        return None
    text = re.sub(r"<[^>]+>", " ", text)
    m = re.search(r"(\d[\d,]*)\s+total installs", text)
    return int(m.group(1).replace(",", "")) if m else None


def merge_daily(store, kind, items):
    days = store.setdefault(kind, {})
    for item in items:
        days[item["timestamp"][:10]] = {"count": item["count"], "uniques": item["uniques"]}


def main(out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    daily_path = out / "traffic.json"
    store = json.loads(daily_path.read_text()) if daily_path.exists() else {}
    merge_daily(store, "clones", api("/traffic/clones")["clones"])
    merge_daily(store, "views", api("/traffic/views")["views"])
    daily_path.write_text(json.dumps(store, indent=2, sort_keys=True) + "\n")
    repo = api("")
    snapshot = {
        "date": date.today().isoformat(),
        "stars": repo["stargazers_count"],
        "forks": repo["forks_count"],
        "watchers": repo["subscribers_count"],
        "skills_sh_installs": skills_sh_installs(),
        "referrers": api("/traffic/popular/referrers"),
        "paths": api("/traffic/popular/paths"),
    }
    with (out / "snapshots.jsonl").open("a") as f:
        f.write(json.dumps(snapshot) + "\n")
    totals = {k: sum(d["count"] for d in v.values()) for k, v in store.items()}
    uniques = {k: sum(d["uniques"] for d in v.values()) for k, v in store.items()}
    print(f"since {min(store['clones'])}: clones {totals['clones']} ({uniques['clones']} daily uniques summed)")
    print(f"views {totals['views']}, stars {snapshot['stars']}, skills.sh installs {snapshot['skills_sh_installs']}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "stats")
