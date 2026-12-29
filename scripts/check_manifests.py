import json
import re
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
newest = re.search(r"^## (.*)", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)
heading = newest[1] if newest else ""
if not re.fullmatch(re.escape(versions["plugin.json"]) + r" \(\d{4}-\d\d-\d\d\)", heading):
    errors.append(f"CHANGELOG.md: the newest heading is {heading!r}, but the plugin version is {versions['plugin.json']}")
if names != {"explainer-studio"}:
    errors.append(f"plugin names differ: {names}")
for name in skills:
    head = (ROOT / "skills" / name / "SKILL.md").read_text().split("---")[1]
    if f"name: {name}\n" not in head:
        errors.append(f"skills/{name}/SKILL.md: frontmatter name must be {name}")
for path in sorted((ROOT / ".claude/skills").glob("*/SKILL.md")):
    head = path.read_text().split("---")[1]
    if "metadata:\n  internal: true\n" not in head:
        errors.append(f"{path.relative_to(ROOT)}: maintainer skills need 'metadata: internal: true' so npx skills doesn't publish them")
for name in skills:
    if "internal: true" in (ROOT / "skills" / name / "SKILL.md").read_text().split("---")[1]:
        errors.append(f"skills/{name}/SKILL.md: published skills must not be internal; move maintainer skills to .claude/skills/")
icon = ROOT / "assets/icon.png"
if not icon.exists():
    errors.append("assets/icon.png is missing")
if errors:
    sys.exit("\n".join(errors))
internal = sorted(p.parent.name for p in (ROOT / ".claude/skills").glob("*/SKILL.md"))
print(f"manifests ok: version {next(iter(versions.values()))}, published skills {skills}, maintainer skills {internal}")
