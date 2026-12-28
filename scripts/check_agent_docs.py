import argparse
import ast
import os
import re
import subprocess
import sys
from importlib import import_module
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
app = import_module("explainer.app")
DOCS = [
    ROOT / "AGENTS.md",
    *sorted((ROOT / "docs/agents").glob("*.md")),
    *sorted((ROOT / "skills").glob("*/SKILL.md")),
    *sorted((ROOT / ".claude/skills").glob("*/SKILL.md")),
]
MAKEFILE = (ROOT / "Makefile").read_text()
TARGETS = set(re.findall(r"^([a-z][\w-]*):", MAKEFILE, re.M))
MAKE_VARS = set(re.findall(r"\$\(([a-z]\w*)\)", MAKEFILE))
TOP_LEVEL = {p.name for p in ROOT.iterdir()}
CLASSES = {
    node.name: {item.name for item in node.body if isinstance(item, ast.FunctionDef)}
    | {t.id for item in node.body if isinstance(item, ast.Assign) for t in item.targets if isinstance(t, ast.Name)}
    for node in ast.parse((ROOT / "explainer/manim_style.py").read_text()).body
    if isinstance(node, ast.ClassDef)
}
EXPLAINER_OPTIONS = {
    name: {option for action in parser._actions if action.help != argparse.SUPPRESS for option in action.option_strings}
    for name, parser in app.build_parser()[1].items()
}
OWNERS = {"self": "NarratedScene", "line": "Line"}

MAKE_CALL = re.compile(r"\bmake ([a-z][\w-]*)((?: +[a-z]\w*=(?:\"[^\"]*\"|\S+))*)")
MAKE_ARG = re.compile(r"([a-z]\w*)=")
EXPLAINER_CALL = re.compile(r"(?<![^\s(;&|])explainer +([a-z][\w-]*)([^;&|]*)")
EXPLAINER_ARG = re.compile(r"(?<!\S)--[a-z][\w-]*")
METHOD = re.compile(r"\b(self|line)\.(\w+)")
LINK = re.compile(r"\]\(([^)#\s]+)")
PATH = re.compile(r"^[\w.-]+(?:/[\w.-]+)+/?$")


def code_spans(text, in_fence):
    return [text] if in_fence else re.findall(r"`([^`]+)`", text)


def scene_has(name):
    try:
        from manim import Scene
    except ImportError:
        return True
    return hasattr(Scene, name)


def has_member(owner, name):
    return name in CLASSES[OWNERS[owner]] or (owner == "self" and scene_has(name))


def ignored(path):
    return subprocess.run(["git", "check-ignore", "-q", str(path)], cwd=ROOT).returncode == 0


def check_path(rel, base):
    if "<" in rel or rel.startswith(("http", "mailto")):
        return None
    target = (base / rel).resolve()
    if base == ROOT and rel.split("/")[0] not in TOP_LEVEL:
        return None
    if target.exists() or ignored(os.path.relpath(target, ROOT) + ("/" if rel.endswith("/") else "")):
        return None
    return f"path {rel} does not exist"


def check_explainer(name, rest):
    if name == "voice":
        step = rest.split()[0] if rest.split() else "--help"
        if step == "--help":
            return []
        name = f"voice {step}"
    if name not in app.COMMANDS:
        return [f"explainer {name!r} is not a public command"]
    if app.COMMANDS[name].use_instead:
        return [f"explainer {name} is not ready yet"]
    return [f"explainer {name}: option {a!r} is not in its help" for a in EXPLAINER_ARG.findall(rest) if a not in EXPLAINER_OPTIONS[name]]


def check_line(doc, text, in_fence):
    problems = []
    for span in code_spans(text, in_fence):
        for target, args in MAKE_CALL.findall(span):
            if target not in TARGETS:
                problems.append(f"make target {target!r} is not in the Makefile")
                continue
            problems += [
                f"make {target}: argument {a!r} is never read by the Makefile" for a in MAKE_ARG.findall(args) if a not in MAKE_VARS
            ]
        for name, rest in EXPLAINER_CALL.findall(span):
            problems += check_explainer(name, rest)
        for owner, name in METHOD.findall(span):
            if not has_member(owner, name):
                problems.append(f"{owner}.{name} does not exist on {OWNERS[owner]}")
        for token in span.split():
            if PATH.match(token.strip(".,;:()")):
                problems.append(check_path(token.strip(".,;:()"), ROOT))
    for rel in LINK.findall(text):
        problems.append(check_path(rel, doc.parent))
    return [p for p in problems if p]


def main():
    failures = []
    for doc in DOCS:
        in_fence = False
        for number, text in enumerate(doc.read_text().splitlines(), 1):
            if text.lstrip().startswith("```"):
                in_fence = not in_fence
                continue
            failures += [f"{doc.relative_to(ROOT)}:{number}: {p}" for p in check_line(doc, text, in_fence)]
    print("\n".join(failures) or f"agent docs ok ({len(DOCS)} files)")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
