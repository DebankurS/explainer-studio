import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = ["plugin.json", ".claude-plugin/plugin.json", "gemini-extension.json"]

versions = {f: json.loads((ROOT / f).read_text())["version"] for f in FILES}
market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text())
versions[".claude-plugin/marketplace.json"] = market["plugins"][0]["version"]
names = {json.loads((ROOT / f).read_text())["name"] for f in FILES}
skills = sorted(p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md"))
errors = []
if len(set(versions.values())) > 1:
    errors.append(f"plugin versions differ: {versions}")
if names != {"explainer-studio"}:
    errors.append(f"plugin names differ: {names}")
for name in skills:
    head = (ROOT / "skills" / name / "SKILL.md").read_text().split("---")[1]
    if f"name: {name}\n" not in head:
        errors.append(f"skills/{name}/SKILL.md: frontmatter name must be {name}")
icon = ROOT / "assets/icon.png"
if not icon.exists():
    errors.append("assets/icon.png is missing")
if errors:
    sys.exit("\n".join(errors))
print(f"manifests ok: version {next(iter(versions.values()))}, skills {skills}")
