import argparse
import ast
import os
import re
import subprocess
import sys
from functools import cache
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
OTHER_DOCS = [
    ROOT / name
    for name in (
        "README.md",
        "CONTRIBUTING.md",
        "SECURITY.md",
        "docs/STYLES.md",
        "docs/TECH_NOTES.md",
        "docs/PR_REVIEW.md",
        "docs/UPKEEP.md",
        "voice_kit/README.md",
    )
]
TARGETS = set(re.findall(r"^([a-z][\w-]*):", (ROOT / "Makefile").read_text(), re.M))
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

MAKE_CALL = re.compile(r"\bmake ([a-z][\w-]*)")
EXPLAINER_CALL = re.compile(r"(?<![^\s(;&|])(?<!from )explainer +([a-z][\w-]*)([^;&|]*)")
EXPLAINER_ARG = re.compile(r"(?<!\S)--[a-z0-9][\w-]*")
METHOD = re.compile(r"\b(self|line)\.(\w+)")
LINK = re.compile(r"\]\(([^)#\s]*)(?:#([^)\s]+))?")
PATH = re.compile(r"^[\w.-]+(?:/[\w.-]+)+/?$")
SETTING = re.compile(r"^(?:#\s*)?([A-Z][A-Z0-9_]*)=", re.M)

EXCEPTIONS = {
    "requirements.txt": "named only to say that this repo has none",
    "gradient_descent.py": "the example video that the README makes",
    "ANTHROPIC_API_KEY": "a variable that the reviewer leaves out, so no code names it",
    "AKIA": "how AWS keys start",
}
TRACKED = [
    path
    for path in subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\0")
    if path and (ROOT / path).is_file()
]
NOT_CODE = ("tests/", "scripts/review/evals/", "scripts/check_agent_docs.py")
MADE_BY_CODE = {"csv", "jsonl", "log", "mp4", "srt", "wav"}
ENDINGS = "|".join(sorted({path.rsplit(".", 1)[1] for path in map(os.path.basename, TRACKED) if "." in path} | MADE_BY_CODE))
FILE_NAME = re.compile(rf"[\w.-]*[\w-]\.(?:{ENDINGS})")
NAMES = (
    re.compile(r"([A-Z][A-Z0-9_]+)(?:=\S*)?"),
    re.compile(r"(?:\w+\.)*(\w+)\(\)"),
)
NAME_IN_FILE = re.compile(r"((?:`[^`]+`(?:, and |, or |, | and | or ))*`[^`]+`) in `([^`]+)`")
PLACED_NAME = re.compile(r"(?:\w+\.)*([A-Za-z_][\w-]*)(?:\(\)|=\S*|: \S+)?")


def code_spans(text, in_fence):
    return [text] if in_fence else re.findall(r"`([^`]+)`", text)


@cache
def text_of(path):
    try:
        return (ROOT / path).read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return ""


@cache
def code():
    return "\n".join(text_of(path) for path in TRACKED if not path.endswith(".md") and not path.startswith(NOT_CODE))


def appears(name, text):
    return re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", text) is not None


@cache
def is_known(name):
    return any(os.path.basename(path) == name for path in TRACKED) or appears(name, code())


def check_names(span):
    names = [name for name in (word.strip(".,;:()\"'") for word in span.split()) if FILE_NAME.fullmatch(name)]
    names += [match[1] for match in (pattern.fullmatch(span) for pattern in NAMES) if match]
    return [f"{name} isn't a tracked file, and no code names it" for name in names if name not in EXCEPTIONS and not is_known(name)]


def check_places(text):
    problems = []
    for spans, path in NAME_IN_FILE.findall(text):
        wanted = "config.example.env" if path == "config.env" else path
        files = [tracked for tracked in TRACKED if tracked == wanted or tracked.endswith(f"/{wanted}")]
        names = [match[1] for match in map(PLACED_NAME.fullmatch, re.findall(r"`([^`]+)`", spans)) if match]
        problems += [f"{name} isn't in {path}" for name in names if files and not any(appears(name, text_of(file)) for file in files)]
    return problems


@cache
def headings(path):
    found, in_fence = [], False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        title = None if in_fence else re.match(r"#{1,6}\s+(.+?)(?:\s+#+)?\s*$", line)
        if title:
            words = re.sub(r"\[([^]]*)\]\([^)]*\)", r"\1", title[1]).lower()
            slug = re.sub(r"[^\w\- ]", "", words).replace(" ", "-")
            found.append(slug)
    return {f"{slug}-{found[:place].count(slug)}".removesuffix("-0") for place, slug in enumerate(found)}


def check_heading(doc, rel, heading):
    target = (doc.parent / rel).resolve() if rel else doc
    if not heading or rel.startswith("http") or target.suffix != ".md" or not target.is_file() or heading in headings(target):
        return []
    return [f"{os.path.relpath(target, ROOT)} has no heading #{heading}"]


def undescribed_settings(example, documents):
    spans = " ".join(span for text in documents for span in re.findall(r"`([^`\n]+)`", text))
    return [f"config.example.env: no document describes {name}" for name in SETTING.findall(example) if not appears(name, spans)]


def unlisted_documents(readme, tracked):
    section = re.search(r"^## Documentation\n(.*?)(?=^## |\Z)", readme, re.M | re.S)
    rows = [row for row in section[1].splitlines() if row.startswith("|")] if section else []
    listed = {rel.rstrip("/") for row in rows for rel, _ in LINK.findall(row)}
    guides = [path for path in tracked if path.startswith("docs/") and path.endswith(".md")]
    return [
        f"README.md: the table of documents has no row for {path} or its folder"
        for path in guides
        if path not in listed and os.path.dirname(path) not in listed
    ]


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
    if name in app.INTERNAL:
        return []
    if name not in app.COMMANDS:
        return [f"explainer {name!r} is not a public command"]
    return [f"explainer {name}: option {a!r} is not in its help" for a in EXPLAINER_ARG.findall(rest) if a not in EXPLAINER_OPTIONS[name]]


def check_line(doc, text, in_fence):
    problems = []
    for span in code_spans(text, in_fence):
        problems += [f"make {target} is going away: name the explainer command" for target in MAKE_CALL.findall(span) if target in TARGETS]
        for name, rest in EXPLAINER_CALL.findall(span):
            problems += check_explainer(name, rest)
        for owner, name in METHOD.findall(span):
            if not has_member(owner, name):
                problems.append(f"{owner}.{name} does not exist on {OWNERS[owner]}")
        for token in span.split():
            if PATH.match(token.strip(".,;:()")):
                problems.append(check_path(token.strip(".,;:()"), ROOT))
        if not in_fence:
            problems += check_names(span)
    if not in_fence:
        problems += check_places(text)
    for rel, heading in LINK.findall(text):
        problems.append(check_path(rel, doc.parent))
        problems += check_heading(doc, rel, heading)
    return [p for p in problems if p]


def main():
    texts = [doc.read_text(encoding="utf-8") for doc in [*DOCS, *OTHER_DOCS]]
    failures = undescribed_settings(text_of("config.example.env"), texts)
    failures += unlisted_documents(text_of("README.md"), TRACKED)
    for doc in [*DOCS, *OTHER_DOCS]:
        in_fence = False
        for number, text in enumerate(doc.read_text().splitlines(), 1):
            if text.lstrip().startswith("```"):
                in_fence = not in_fence
                continue
            failures += [f"{doc.relative_to(ROOT)}:{number}: {p}" for p in check_line(doc, text, in_fence)]
    print("\n".join(failures) or f"docs ok ({len(DOCS)} for agents, {len(OTHER_DOCS)} others)")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
