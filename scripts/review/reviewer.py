import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROMPTS = HERE / "prompts"
DATA = "pull-request"
FINDINGS = "findings.json"
PROMPT_FILES = {"review": ("review.md", "brief.md"), "security": ("security.md", "brief.md"), "verify": ("verify.md",)}


def read_settings():
    return json.loads((HERE / "settings.json").read_text())


def prompt_paths(name):
    return [PROMPTS / file for file in PROMPT_FILES[name]]


def read_prompt(name):
    return "\n".join(path.read_text() for path in prompt_paths(name))


def claude_args(choice, tools, step, folder=None):
    schema = json.dumps(json.loads(((folder or HERE) / f"{step}.schema.json").read_text()), separators=(",", ":"))
    return [
        *("--model", choice["model"]),
        *("--effort", choice["effort"]),
        *("--tools", ",".join(tools)),
        "--restricted",
        "--safe-mode",
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--no-chrome",
        *("--permission-mode", "dontAsk"),
        *("--permission-prompts", "none"),
        "--no-session-persistence",
        *("--json-schema", schema),
    ]
