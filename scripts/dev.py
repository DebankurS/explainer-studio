import argparse
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
PARALLEL = ["--numprocesses=auto", "--maxprocesses=4", "--dist=worksteal"]


def shell_scripts():
    return [path.relative_to(ROOT).as_posix() for folder in ("scripts", "voice_kit") for path in sorted((ROOT / folder).glob("*.sh"))]


def checks():
    uv = ["uv", "run"]
    return [
        ("lint", [[*uv, "ruff", "check", "."]]),
        ("format", [[*uv, "ruff", "format", "--check", "."]]),
        ("imports", [[*uv, "python", "-c", "import explainer, explainer.app, explainer.cli, explainer.manim_style"]]),
        ("shell syntax", [["bash", "-n", script] for script in shell_scripts()]),
        ("ShellCheck", [[*uv, "shellcheck", "-S", "warning", *shell_scripts()]]),
        ("tests", [[*uv, "pytest", "-q", *PARALLEL, "tests"]]),
        ("plugin manifests", [[*uv, "python", "scripts/check_manifests.py"]]),
        ("change notes", [[*uv, "python", "scripts/release.py", "check"]]),
        ("agent docs", [[*uv, "python", "scripts/check_agent_docs.py"]]),
    ]


def run(command):
    program = shutil.which(command[0])
    if program is None:
        print(f"{command[0]} isn't installed", file=sys.stderr, flush=True)
        return 1
    return subprocess.run([program, *command[1:]], cwd=ROOT).returncode


def check():
    failures, skipped, total = [], [], 0
    for name, commands in checks():
        if commands[0][0] == "bash" and not shutil.which("bash"):
            skipped.append(f"skipped {name}: bash isn't installed")
            continue
        total += 1
        print(f"== {name}", flush=True)
        failed = [shlex.join(command) for command in commands if run(command)]
        if failed:
            failures.append(f"- {name}: {'; '.join(failed)}")
    result = f"{len(failures)} of {total} checks failed:" if failures else f"all {total} checks passed"
    print("", *skipped, result, *failures, sep="\n")
    return 1 if failures else 0


def python(script, *args, options=()):
    return subprocess.run([sys.executable, *options, str(SCRIPTS / script), *args]).returncode


def main():
    parser = argparse.ArgumentParser(prog="dev.py", description="Tasks for people who work on this repo.")
    tasks = parser.add_subparsers(dest="task", metavar="<task>", required=True)
    tasks.add_parser("check", help="run every code check and list the ones that failed")
    tasks.add_parser("format", help="format the Python code")
    release = tasks.add_parser("release", help="work out the next version from changes/ and open the pull request that releases it")
    release.add_argument("version", nargs="?", metavar="1.0.0", help="only for the step from 0.x to 1.0.0")
    release.add_argument("--dry-run", action="store_true", help="show the version and the changelog text, and change nothing")
    tasks.add_parser(
        "review-evals", add_help=False, help="test the pull request reviewer: prints an estimate, and calls Claude only with --confirm"
    )
    args, rest = parser.parse_known_args()
    if args.task == "review-evals":
        return python("review/evals/run.py", *rest)
    if rest:
        parser.error(f"{args.task} doesn't take {' '.join(rest)}")
    if args.task == "release":
        return python("release.py", "release", *filter(None, [args.version]), *["--dry-run"] * args.dry_run, options=("-S", "-P"))
    return check() if args.task == "check" else run(["uv", "run", "ruff", "format", "."])


if __name__ == "__main__":
    sys.exit(main())
