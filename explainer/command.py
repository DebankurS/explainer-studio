from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass

from explainer.result import Result


class WrongUsage(Exception):
    def __init__(self, command, message, next_step, reason="wrong_usage"):
        super().__init__(message)
        self.result = Result(False, command, reason=reason, message=message, next=next_step)


@dataclass(frozen=True)
class Command:
    summary: str
    add_options: Callable
    run: Callable
    example: str = " gradient_descent"


def person_present():
    return sys.stdin.isatty() and sys.stderr.isatty()


def ask(question, option, args, example=None, choices=""):
    answer = ""
    if person_present() and not args.json:
        print(question, end=" ", file=sys.stderr, flush=True)
        try:
            answer = input().strip()
        except EOFError:
            print(file=sys.stderr)
    if not answer:
        example = example or f"explainer {args.command} {option}"
        raise WrongUsage(args.command, f"{option} is missing.{choices}", example, "missing_option")
    return answer
