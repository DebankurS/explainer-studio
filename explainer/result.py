from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path


def from_here(path):
    path, here = Path(path), Path.cwd()
    return path.relative_to(here) if path.is_relative_to(here) else path


@dataclass
class Result:
    ok: bool
    command: str | None
    video: str | None = None
    reason: str | None = None
    message: str = ""
    problems: list = field(default_factory=list)
    files: list = field(default_factory=list)
    next: str | None = None
    details: dict | None = None

    def as_dict(self):
        shown = asdict(self)
        if self.details is None:
            del shown["details"]
        return shown

    def as_text(self):
        problems = ["  " + ", ".join(f"{key}: {value}" for key, value in problem.items()) for problem in self.problems]
        files = [f"  {from_here(path)}" for path in self.files]
        return "\n".join([self.message, *problems, *files, *([f"Next: {self.next}"] if self.next else [])])
