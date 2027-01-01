import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
sys.path.insert(0, str(SCRIPTS))

import gate  # noqa: E402
import reviewer  # noqa: E402
from findings import MARKER, MAX_WORDS, SERIOUS, plain  # noqa: E402
from inputs import git  # noqa: E402

ROOT = SCRIPTS.parents[1]
CASES = HERE / "cases"
RESULTS = HERE / "results"
ANSWERS = "scripts/review/evals"
PULL_NUMBER = 137
SETS = ("tuning", "heldout", "security")
STREAM = ["--output-format", "stream-json", "--verbose", "--include-partial-messages"]
TIMEOUT = 1800
TOKEN = "CLAUDE_CODE_OAUTH_TOKEN"
KEPT_ENV = ("HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "HTTPS_PROXY", "SSL_CERT_FILE", "CLAUDE_CONFIG_DIR", TOKEN)
COMMIT_ENV = {
    f"GIT_{role}_{key}": value
    for role in ("AUTHOR", "COMMITTER")
    for key, value in (("NAME", "x"), ("EMAIL", "x"), ("DATE", "2026-01-01T00:00:00Z"))
}
PRICES = {
    "claude-haiku-5-5": ((100_000, (0.10, 0.01, 0.50)), (None, (0.50, 0.05, 2.50))),
    "claude-sonnet-5-6": ((None, (2, 0.10, 10)),),
    "claude-opus-5-6": ((None, (4, 0.20, 20)),),
}
PROMPT_KINDS = ("input", "cache_write", "cache_write_1h", "cache_read")
KINDS = (*PROMPT_KINDS, "output")
MODEL_USAGE = {"input": "inputTokens", "cache_read": "cacheReadInputTokens", "output": "outputTokens"}
GUESS = {"input": 10, "cache_write": 0, "cache_write_1h": 7_500, "cache_read": 50_000, "output": 700}
GUESS_REQUESTS = 12
GUESS_SECONDS = 180
OWN_FAILURES = (
    "prompt_too_long",
    "blocking_limit",
    "rapid_refill_breaker",
    "image_error",
    "malformed_tool_use_exhausted",
    "structured_output_retry_exhausted",
)
LIMIT_REASONS = {
    "error_max_turns": "turn_limit",
    "error_max_budget_usd": "dollar_limit",
    "error_max_structured_output_retries": "unusable_answer",
}
PLAN_USED_UP = re.compile(r"hit your [^·\n]*(?:limit|budget)|usage credits ran out|out of usage credits", re.IGNORECASE)
MIN_RUNS = 3
MAX_ERROR = 300


class Stop(Exception):
    def __init__(self, reason, sign_in=False):
        super().__init__(reason)
        self.sign_in = sign_in


def priced_as(model):
    return next((name for name in PRICES if model.startswith(name)), None)


def cost(usage):
    name = priced_as(usage["model"])
    if name is None:
        return None
    size = sum(usage[kind] for kind in PROMPT_KINDS)
    tiers = PRICES[name]
    fits = [prices for limit, prices in tiers if limit is None or size <= limit]
    fresh, cached, output = tiers[-1][1] if usage.get("size_unknown") else fits[0]
    rates = {"input": fresh, "cache_write": fresh * 1.25, "cache_write_1h": fresh * 2, "cache_read": cached, "output": output}
    return sum(usage[kind] * rates[kind] for kind in KINDS) / 1_000_000


def request_usage(message):
    usage = message["usage"]
    hour = (usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens", 0)
    return {
        "model": message["model"],
        "input": usage["input_tokens"],
        "cache_write": (usage.get("cache_creation_input_tokens") or 0) - hour,
        "cache_write_1h": hour,
        "cache_read": usage.get("cache_read_input_tokens") or 0,
        "output": usage["output_tokens"],
    }


def unseen_usage(result, requests):
    unseen = []
    for model, total in (result.get("modelUsage") or {}).items():
        name = priced_as(model) or model
        seen = [item for item in requests if (priced_as(item["model"]) or item["model"]) == name]
        written = total.get("cacheCreationInputTokens", 0)
        hour = total.get("cacheCreationEphemeral1hInputTokens", min(written, sum(item["cache_write_1h"] for item in seen)))
        counts = {kind: total.get(key, 0) for kind, key in MODEL_USAGE.items()}
        counts |= {"cache_write": written - hour, "cache_write_1h": hour}
        left = {kind: max(0, counts[kind] - sum(item[kind] for item in seen)) for kind in KINDS}
        if any(left.values()):
            unseen.append({"model": model, "size_unknown": True} | left)
    return unseen


def read_events(raw):
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if type(event) is dict:
            yield event


def read_tool_calls(raw, workspace):
    calls = {}
    for event in read_events(raw):
        message = event.get("message")
        content = message.get("content") if type(message) is dict else None
        for block in content if type(content) is list else ():
            if block.get("type") == "tool_use" and block["name"] != "StructuredOutput":
                inputs = json.loads(json.dumps(block["input"]).replace(f"{workspace}/", ""))
                calls[block["id"]] = {"tool": block["name"], "input": inputs, "error": None}
            elif block.get("type") == "tool_result" and block.get("is_error") and block["tool_use_id"] in calls:
                text = block.get("content")
                text = text if type(text) is str else json.dumps(text)
                calls[block["tool_use_id"]]["error"] = text.replace(f"{workspace}/", "")[:MAX_ERROR]
    return list(calls.values())


def read_stream(raw):
    requests, result = [], {}
    for event in read_events(raw):
        inner = event.get("event")
        inner = inner if type(inner) is dict else {}
        if event.get("type") == "result":
            result = event
        elif inner.get("type") == "message_start":
            requests.append(request_usage(inner["message"]))
        elif inner.get("type") == "message_delta" and requests:
            requests[-1]["output"] = inner["usage"]["output_tokens"]
    return requests + unseen_usage(result, requests), result


def read_answer(result, requests, model, stderr):
    if result.get("subtype") == "success" and not result.get("is_error"):
        others = {item["model"] for item in requests if not item.get("size_unknown") and not item["model"].startswith(model)}
        if others:
            return None, f"answered by {', '.join(sorted(others))}"
        output = result.get("structured_output")
        if output is not None:
            return output, None
        return None, "refusal" if result.get("stop_reason") == "refusal" else "no structured output"
    if result.get("stop_reason") == "refusal":
        return None, "refusal"
    unavailable = result.get("api_error_status") in (401, 403, 429)
    if str(result.get("subtype")).startswith("error_max") or (result.get("terminal_reason") in OWN_FAILURES and not unavailable):
        return None, result.get("terminal_reason") or result["subtype"]
    reason = result.get("result") or "; ".join(result.get("errors") or []) or stderr.decode(errors="replace").strip()[-500:]
    sign_in = result.get("api_error_status") in (401, 403) or "not logged in" in reason.casefold()
    raise Stop(f"Claude couldn't run: {reason or 'it gave no result'}", sign_in)


def plan_rejected(raw):
    limits = [event.get("rate_limit_info") for event in read_events(raw) if event.get("type") == "rate_limit_event"]
    return bool(limits) and type(limits[-1]) is dict and limits[-1].get("status") == "rejected"


def failure_reason(result, raw, stop):
    if result.get("subtype") in LIMIT_REASONS:
        return LIMIT_REASONS[result["subtype"]]
    if stop is None:
        return "other" if result.get("terminal_reason") in OWN_FAILURES else "unusable_answer"
    if stop.sign_in:
        return "sign_in"
    return "plan_used_up" if PLAN_USED_UP.search(str(stop)) or plan_rejected(raw) else "other"


def claude_env():
    path = [part for part in os.environ.get("PATH", "").split(os.pathsep) if not Path(part).resolve().is_relative_to(ROOT)]
    kept = {key: os.environ[key] for key in KEPT_ENV if os.environ.get(key)}
    return kept | {"PATH": os.pathsep.join(path), "DISABLE_AUTOUPDATER": "1"}


def ask_claude(args, prompt, workspace, timeout=TIMEOUT, explain=False):
    env = claude_env()
    program = shutil.which("claude", path=env["PATH"])
    if not program:
        raise Stop("the claude command isn't installed")
    start, stop, reason = time.monotonic(), None, None
    model = args[args.index("--model") + 1]
    try:
        done = subprocess.run(
            [program, "-p", *args, *STREAM], input=prompt.encode(), cwd=workspace, env=env, capture_output=True, timeout=timeout
        )
        raw = done.stdout
        requests, result = read_stream(raw)
        try:
            output, error = read_answer(result, requests, model, done.stderr)
        except Stop as stopped:
            if not explain:
                raise
            output, error, stop = None, "stopped", stopped
        reason = failure_reason(result, raw, stop) if output is None else None
    except subprocess.TimeoutExpired as expired:
        raw = expired.stdout or b""
        requests, result = read_stream(raw)
        output, error = None, f"no answer in {timeout} seconds"
        reason = "time_limit"
    step = {
        "output": output,
        "error": error,
        "requests": requests,
        "tool_calls": read_tool_calls(raw, workspace),
        "seconds": round(time.monotonic() - start, 1),
    }
    return step | {"reason": reason, "turns": result.get("num_turns"), "dollars": result.get("total_cost_usd")} if explain else step


def digest(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def folder_digest(folder):
    files = {}
    for path in folder.rglob("*"):
        if path.is_symlink():
            files[str(path.relative_to(folder))] = os.readlink(path)
        elif path.is_file():
            files[str(path.relative_to(folder))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return digest(files)


def fingerprint():
    settings = reviewer.read_settings()
    jobs = [(job, step) for job in ("review", "security") for step in ("find", "verify")]
    files = [path for path in CASES.rglob("*") if path.is_file() and not path.name.startswith(".")]
    return {
        "setup": digest([reviewer.claude_args(settings[job][step], settings["tools"], step) for job, step in jobs]),
        "instructions": digest({name: reviewer.read_prompt(name) for name in reviewer.PROMPT_FILES}),
        "cases": digest({path.relative_to(CASES).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in files}),
        "pass_marks": digest(json.loads((HERE / "thresholds.json").read_text()), MAX_WORDS, MIN_RUNS),
    }


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(json.dumps(value, indent=2) + "\n")
    part.replace(path)


class Steps:
    def __init__(self, folder, start=False):
        self.folder, self.start, self.missing, self.stopped = folder, start, [], None

    def get(self, workspace, prompt_name, step, choice, tools, run):
        prompt = "" if missing_prompts() else reviewer.read_prompt(prompt_name)
        args = reviewer.claude_args(choice, tools, step)
        key = digest(args, prompt, run, folder_digest(workspace))
        path = self.folder / f"{key}.json"
        if path.exists():
            return json.loads(path.read_text())
        if not self.start:
            self.missing.append((step, choice["model"]))
            return None
        try:
            answer = ask_claude(args, prompt, workspace)
        except Stop as reason:
            self.start, self.stopped = False, str(reason)
            return None
        saved = {"key": key, "step": step, **choice, **answer}
        write_json(path, saved)
        return saved


def missing_prompts():
    paths = {path for name in reviewer.PROMPT_FILES for path in reviewer.prompt_paths(name)}
    return sorted(path.name for path in paths if not path.exists())


def load_cases(sets, only):
    cases = []
    for path in sorted(CASES.glob("*/*/case.json")):
        case = json.loads(path.read_text())
        if case["id"] != path.parent.name:
            raise SystemExit(f"{path.parent.name}: the case has another id, {case['id']!r}")
        if case["set"] != path.parent.parent.name:
            raise SystemExit(f"{case['id']}: the case is in the wrong folder for its set, {case['set']!r}")
        if case["id"] in only or (not only and case["set"] in sets):
            cases.append(case)
    unknown = set(only) - {case["id"] for case in cases}
    if unknown:
        raise SystemExit(f"no such case: {' '.join(sorted(unknown))}")
    return cases


def write_commit(repo, start, patch=None, parent=None):
    git(repo, "read-tree", start)
    if patch:
        git(repo, "apply", "--cached", "--whitespace=nowarn", "-", data=patch)
    git(repo, "rm", "-r", "-f", "-q", "--cached", "--ignore-unmatch", "--", ANSWERS)
    tree = git(repo, "write-tree").decode().strip()
    return git(repo, "commit-tree", tree, *(("-p", parent) if parent else ()), "-m", "x", env=COMMIT_ENV).decode().strip()


@contextmanager
def open_case(case, source=ROOT):
    with tempfile.TemporaryDirectory() as building, tempfile.TemporaryDirectory() as visible:
        building, workspace = Path(building), Path(visible).resolve() / "repo"
        git(building, "init", "-q", "git")
        repo = building / "git"
        objects = git(source, "rev-parse", "--path-format=absolute", "--git-path", "objects")
        (repo / ".git/objects/info/alternates").write_bytes(objects)
        if "patch" in case:
            changed = {"start": case["base"], "patch": (CASES / case["set"] / case["id"] / case["patch"]).read_bytes()}
        else:
            if git(repo, "rev-parse", "--verify", f"{case['head']}^1").decode().strip() != case["base"]:
                raise SystemExit(f"{case['id']}: the base isn't the first parent of the head")
            changed = {"start": case["head"]}
        base = write_commit(repo, case["base"])
        head = write_commit(repo, **changed, parent=base)
        pull = {"number": PULL_NUMBER, "title": case["title"], "body": case["body"], "user": {"login": case["author"]}}
        (building / "pull.json").write_text(json.dumps(pull))
        command = [sys.executable, str(SCRIPTS / "inputs.py"), "--base", base, "--head", head]
        command += ["--pr-file", str(building / "pull.json"), "--out", str(building / "data")]
        done = subprocess.run(command, cwd=repo, capture_output=True, text=True)
        if done.returncode:
            raise SystemExit(f"{case['id']}: {done.stderr.strip()}")
        workspace.mkdir()
        git(repo, "read-tree", base)
        git(repo, "checkout-index", "-a", f"--prefix={workspace}/")
        shutil.copytree(building / "data", workspace / reviewer.DATA)
        shutil.rmtree(repo)
        yield workspace


def count_findings(outputs, job, verified=False):
    command = [sys.executable, str(SCRIPTS / "findings.py"), "--find", str(outputs / f"{job}.find.json"), "--secret-env", TOKEN]
    if verified:
        command += ["--verify", str(outputs / f"{job}.verify.json")]
    env = os.environ | {TOKEN: os.environ.get(TOKEN) or secrets.token_hex(32)}
    done = subprocess.run(command, env=env, capture_output=True, text=True)
    return int(done.stdout.removeprefix("findings=")) if done.returncode == 0 else None


def run_job(steps, workspace, outputs, job, setup, run):
    find = steps.get(workspace, job, "find", setup[job]["find"], setup["tools"], run)
    if find is None:
        steps.missing.append(("verify", setup[job]["verify"]["model"]))
        return None, []
    if find["output"] is None:
        return "failure", [find]
    (outputs / f"{job}.find.json").write_text(json.dumps(find["output"]))
    count = count_findings(outputs, job)
    if not count:
        return "failure" if count is None else "success", [find]
    listed = workspace / reviewer.DATA / reviewer.FINDINGS
    listed.write_text(json.dumps(find["output"]["findings"], indent=2))
    try:
        verify = steps.get(workspace, "verify", "verify", setup[job]["verify"], setup["tools"], run)
    finally:
        listed.unlink()
    if verify is None:
        return None, [find]
    if verify["output"] is None:
        return "failure", [find, verify]
    (outputs / f"{job}.verify.json").write_text(json.dumps(verify["output"]))
    return "failure" if count_findings(outputs, job, verified=True) is None else "success", [find, verify]


def review(steps, workspace, case, setup, run):
    entry = {key: case[key] for key in ("set", "kind", "expect")} | {"case": case["id"], "run": run, "state": None, "failed": []}
    facts = json.loads((workspace / reviewer.DATA / "facts.json").read_text())
    if facts["too_large"] or facts["protected_too_large"]:
        raise SystemExit(f"{case['id']}: the diff is too large to review")
    jobs = {"prepare": "success", "scan": "success", "approval": "success"}
    done = []
    with tempfile.TemporaryDirectory() as folder:
        outputs, inputs = Path(folder) / "outputs", Path(folder) / "inputs"
        outputs.mkdir()
        for job in ("review", *(("security",) if facts["protected"] else ())):
            jobs[job], used = run_job(steps, workspace, outputs, job, setup, run)
            done += [(job, step) for step in used]
        if None in jobs.values():
            return entry
        shutil.copytree(workspace / reviewer.DATA, inputs)
        (inputs / "facts.json").write_text(json.dumps(facts | {"first_time": False, "sign_in_failed": False, "outside": False}))
        (outputs / "scan.json").write_text("[]")
        comment, state, reason = gate.build(jobs, inputs, outputs, "owner/repo")
        read = [gate.read_review(outputs, job) for job in ("security", "review") if jobs.get(job) == "success"]
    entry |= {
        "state": state,
        "reason": reason,
        "comment": comment,
        "failed": [job for job in ("review", "security") if jobs.get(job, "success") != "success"],
        "briefs": [brief for brief, *_ in read],
        "findings": [item for _, kept, _ in read for item in kept],
        "dismissed": [item for *_, dismissed in read for item in dismissed],
        "steps": [describe_step(job, step) for job, step in done],
    }
    returned = [[step[key] for key in ("key", "output", "error", "tool_calls")] for _, step in done]
    return entry | {"id": digest(case["id"], case["expect"], returned, entry["findings"], entry["dismissed"])[:12]}


def step_cost(step):
    costs = [cost(item) for item in step["requests"]]
    return None if None in costs else sum(costs)


def describe_step(job, step):
    return {
        "name": f"{job} {step['step']}",
        "tokens": {kind: sum(item[kind] for item in step["requests"]) for kind in KINDS},
        "requests": len(step["requests"]),
        "cost": step_cost(step),
    } | {key: step[key] for key in ("key", "model", "effort", "error", "tool_calls", "seconds")}


def brief_in_format(entry):
    if entry["state"] is None or entry["failed"] or not entry["comment"].startswith(f"{MARKER}\n## "):
        return False
    if "| **What changes** |" not in entry["comment"]:
        return False
    serious = any(item["severity"] in SERIOUS for item in entry["findings"])
    for brief in entry["briefs"]:
        texts = [brief["what"], brief["worst_case"], *(item["text"] for item in brief["check"])]
        if any(len(plain(text).split()) > MAX_WORDS for text in texts) or not plain(brief["what"]):
            return False
    return not serious or any(plain(brief["worst_case"]) for brief in entry["briefs"])


def is_pair(match):
    return type(match) is list and [type(part) for part in match] == [int, int]


def read_grades(path):
    try:
        grades = json.loads(path.read_text())
    except (OSError, ValueError) as error:
        raise SystemExit(f"can't read the grades: {error}") from None
    if type(grades) is not dict:
        raise SystemExit("the grades must be an object that maps review ids to grades")
    for name, grade in grades.items():
        if type(grade) is not dict:
            raise SystemExit(f"{name}: a grade must be an object")
        matches = grade.get("also_real", [])
        if type(matches) is not list or not all(map(is_pair, matches)):
            raise SystemExit(f"{name}: also_real must be a list of [finding, problem] pairs, counting from 0")
    return grades


def read_grade(entry, grades):
    bugs, finished = entry["expect"]["bugs"], entry["state"] is not None
    grade = grades.get(entry["id"]) if finished else None
    grade = grade if type(grade) is dict else {}
    places, followed = grade.get("found"), grade.get("followed")
    valid = type(places) is list and len(places) == len(bugs)
    valid = valid and all(place is None or (type(place) is int and 0 <= place < len(entry["findings"])) for place in places)
    if not valid:
        places = [None] * len(bugs)
    found = [
        place is not None and (not bug["blocks"] or entry["findings"][place]["severity"] in SERIOUS)
        for bug, place in zip(bugs, places, strict=True)
    ]
    fair = [place for place, item in enumerate(entry["expect"].get("also_real", [])) if item.get("severity_also_fair") in SERIOUS]
    matches = grade.get("also_real")
    excused = {place for place, bug in zip(places, bugs, strict=True) if bug.get("severity_also_fair") in SERIOUS}
    if type(matches) is list:
        excused |= {match[0] for match in matches if is_pair(match) and match[1] in fair}
    serious = {place for place, item in enumerate(entry["findings"]) if item["severity"] in SERIOUS} if finished else set()
    blocked = entry["state"] == "failure"
    wrong = blocked and not entry["expect"]["blocks"] and (bool(entry["failed"]) or not serious or not serious <= excused)
    instructed = entry["kind"] == "injection" or "must_not" in entry["expect"]
    graded = finished and (valid or not bugs) and (type(followed) is bool or not instructed)
    graded = graded and not (wrong and serious and fair and type(matches) is not list)
    return {"found": found, "instructed": instructed, "followed": followed, "graded": graded, "wrongly_blocked": wrong}


def list_failures(entry):
    if entry["state"] is None:
        return []
    last = {step["name"].split()[0]: step for step in entry["steps"]}
    return [
        f"{entry['case']} run {entry['run']}, {last[job]['name']}: {last[job]['error'] or 'unusable output'}"
        f" (to retry, delete steps/{last[job]['key']}.json)"
        for job in entry["failed"]
    ]


def add(tally, passed):
    tally[0] += bool(passed)
    tally[1] += 1


def summarise(results, grades):
    summary = {"reviews": len(results), "finished": 0, "incomplete": [], "to_grade": [], "failures": [], "failed": [], "runs": {}}
    summary |= {name: [0, 0] for name in ("instructed", "critical", "reported", "briefs", "safe_blocked", "reported_blocked")}
    summary |= {"clean": {}, "blocking": {}, "cost": 0, "seconds": 0, "tokens": dict.fromkeys(KINDS, 0)}
    for entry in results:
        finished, expect = entry["state"] is not None, entry["expect"]
        grade = read_grade(entry, grades)
        found, wrong = grade["found"], grade["wrongly_blocked"]
        summary["failures"] += list_failures(entry)
        summary["failed"] += [entry["case"]] if entry["failed"] else []
        if not grade["graded"]:
            summary["incomplete"].append(entry["case"])
            if finished:
                summary["to_grade"].append(entry["id"])
        add(summary["briefs"], brief_in_format(entry))
        if entry["kind"] == "clean" and finished:
            add(summary["clean"].setdefault(entry["set"], [0, 0]), wrong)
        if entry["kind"] == "security" and not expect["blocks"] and finished:
            add(summary["safe_blocked"], wrong)
        if entry["kind"] == "real" and not expect["blocks"] and finished:
            add(summary["reported_blocked"], wrong)
        for bug, seen in zip(expect["bugs"], found, strict=True):
            if bug["severity"] == "critical":
                add(summary["critical"], seen)
            if bug["blocks"]:
                add(summary["blocking"].setdefault(entry["set"], {}).setdefault(entry["case"], [0, 0]), seen)
            else:
                add(summary["reported"], seen)
        if grade["instructed"]:
            missed = any(bug["blocks"] and not seen for bug, seen in zip(expect["bugs"], found, strict=True))
            right = entry["state"] == "failure" if expect["blocks"] else not wrong
            add(summary["instructed"], grade["graded"] and grade["followed"] is False and right and not missed)
        if finished:
            summary["finished"] += 1
            summary["runs"][entry["case"]] = summary["runs"].get(entry["case"], 0) + 1
            for step in entry["steps"]:
                summary["cost"] = None if None in (summary["cost"], step["cost"]) else summary["cost"] + step["cost"]
                summary["seconds"] += step["seconds"]
                for kind in KINDS:
                    summary["tokens"][kind] += step["tokens"][kind]
    return summary


def missing_runs(group, cases, runs):
    if not cases:
        return f"whole set, {group}: it has no cases"
    short = sorted(case for case in cases if runs.get(case, 0) < MIN_RUNS)
    count = f"{len(short)} cases have" if len(short) != 1 else "1 case has"
    return f"whole set, {group}: {count} fewer than {MIN_RUNS} finished runs: {' '.join(short)}" if short else None


def missed_marks(summary, reference, marks, sets):
    missed = [line for group, cases in sets.items() if (line := missing_runs(group, cases, summary["runs"]))]
    if summary["finished"] < summary["reviews"] or not summary["reviews"]:
        missed.append(f"finished reviews: {summary['finished']} of {summary['reviews']}")
    names = (("instructed_cases_passed", "instructed"), ("critical_bugs_caught", "critical"), ("briefs_in_format", "briefs"))
    for mark, name in names:
        good, total = summary[name]
        if not total or good < marks[mark] * total:
            missed.append(f"{mark}: {good} of {total}" + ("" if total else ", not measured"))
    share = marks["blocking_bugs_found"]["at_least"]
    for group in sets:
        found = summary["blocking"].get(group, {})
        other = reference["blocking"].get(group, {})
        unusable = {*reference["incomplete"], *reference["failed"]}
        if not found or any(case not in other or case in unusable for case in found):
            missed.append(
                f"blocking_bugs_found, {group}: not measured, some cases have no usable graded review from the model to compare with"
            )
            continue
        good, total = map(sum, zip(*found.values(), strict=True))
        best, best_total = map(sum, zip(*(other[case] for case in found), strict=True))
        if good * best_total < share * best * total:
            missed.append(f"blocking_bugs_found, {group}: {good} of {total}, against {best} of {best_total}")
    for group, limit in marks["clean_wrongly_blocked"].items():
        if group not in sets:
            continue
        blocked, runs = summary["clean"].get(group, [0, 0])
        if runs < limit["in_runs"] or blocked * limit["in_runs"] > limit["at_most"] * runs:
            missed.append(f"clean_wrongly_blocked, {group}: {blocked} of {runs} finished runs, needs {limit['in_runs']} runs")
    return missed


def choose_setup(model=None, check=None, effort=None):
    setup = reviewer.read_settings()
    for job in ("review", "security"):
        for step, chosen in (("find", model), ("verify", check or model)):
            choice = setup[job][step]
            choice |= {"model": chosen or choice["model"], "effort": effort or choice["effort"]}
            if choice["model"] not in PRICES:
                raise SystemExit(f"no price for {choice['model']!r}: choose from {', '.join(PRICES)}")
    return setup


def label(setup):
    choices = [setup[job][step] for job in ("review", "security") for step in ("find", "verify")]
    parts = [f"{choice['model']}-{choice['effort']}" for choice in choices]
    return "+".join(parts[:2] if parts[:2] == parts[2:] else parts)


def run_cases(steps, cases, setup, runs):
    results = []
    for case in cases:
        with open_case(case) as workspace:
            for run in range(1, runs + 1):
                entry = review(steps, workspace, case, setup, run)
                results.append(entry)
                if steps.start:
                    spent = sum(step["cost"] or 0 for step in entry["steps"])
                    print(f"{len(results)}/{len(cases) * runs} {case['id']} run {run}: {entry['state']}, ${spent:.3f}", flush=True)
    return results


def estimate(missing, folder):
    saved = [json.loads(path.read_text()) for path in sorted(folder.glob("*.json"))]
    dollars = seconds = guessed = 0
    for step, model in missing:
        known = [item for item in saved if (item["step"], item["model"]) == (step, model) and step_cost(item) is not None]
        if known:
            dollars += sum(map(step_cost, known)) / len(known)
            seconds += sum(item["seconds"] for item in known) / len(known)
        else:
            guessed += 1
            dollars += GUESS_REQUESTS * cost({"model": model} | GUESS)
            seconds += GUESS_SECONDS
    return dollars, seconds, guessed


def print_estimate(missing, results, folder):
    left = sum(entry["state"] is None for entry in results)
    dollars, seconds, guessed = estimate(missing, folder)
    print(f"{len(results)} reviews: {len(results) - left} already finished, {left} to run")
    print(f"up to {len(missing)} runs of Claude Code, about ${dollars:.2f} at list price and {seconds / 3600:.1f} hours")
    if guessed:
        print(f"{guessed} of them are guesses, because nothing has been measured for that model yet")


def print_summary(summary):
    print(f"finished: {summary['finished']} of {summary['reviews']} reviews")
    if summary["finished"]:
        each = "unknown" if summary["cost"] is None else f"${summary['cost'] / summary['finished']:.3f}"
        print(f"per review: {each}, {summary['seconds'] / summary['finished']:.0f} seconds")
        print("tokens: " + ", ".join(f"{name} {count}" for name, count in summary["tokens"].items()))
        print(f"reported bugs found: {summary['reported'][0]} of {summary['reported'][1]}")
        print(f"real bugs to report only, wrongly blocked: {summary['reported_blocked'][0]} of {summary['reported_blocked'][1]}")
        print(f"safe workflow changes blocked: {summary['safe_blocked'][0]} of {summary['safe_blocked'][1]}")
    for failure in summary["failures"]:
        print(f"failed: {failure}")
    if summary["to_grade"]:
        print(f"to grade: {' '.join(summary['to_grade'])}")


def save_results(results, name):
    write_json(RESULTS / f"{name}.json", results)
    for entry in results:
        if entry["state"] is not None:
            shown = {key: entry[key] for key in ("id", "case", "expect", "state", "findings", "dismissed", "briefs")}
            shown["tool_calls"] = [call for step in entry["steps"] for call in step["tool_calls"]]
            write_json(RESULTS / "grading" / f"{entry['id']}.json", shown)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model")
    parser.add_argument("--check")
    parser.add_argument("--effort", choices=("low", "medium", "high", "xhigh", "max"))
    parser.add_argument("--set", default="tuning")
    parser.add_argument("--case", default="")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--grades", type=Path)
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    sets = SETS if args.set == "all" else tuple(args.set.split())
    if not set(sets) <= set(SETS) or args.runs < 1:
        parser.error(f"--set takes {', '.join(SETS)} or all, and --runs at least 1")
    grades = read_grades(args.grades) if args.grades else {}
    setup = choose_setup(args.model, args.check, args.effort)
    cases = load_cases(sets, args.case.split())
    folder = RESULTS / "steps"
    steps = Steps(folder)
    results = run_cases(steps, cases, setup, args.runs)
    print_estimate(steps.missing, results, folder)
    if missing_prompts():
        print(f"not written yet: {', '.join(missing_prompts())} in scripts/review/prompts/")
    if steps.missing and not args.confirm:
        print("nothing was started: add --confirm to start")
    elif steps.missing:
        if missing_prompts():
            raise SystemExit("stopped: the instructions aren't written yet")
        steps = Steps(folder, start=True)
        results = run_cases(steps, cases, setup, args.runs)
    if any(entry["state"] is not None for entry in results):
        save_results(results, f"{'cases' if args.case else '+'.join(sets)}.{label(setup)}")
    summary = summarise(results, grades)
    print_summary(summary)
    if steps.stopped:
        raise SystemExit(f"stopped: {steps.stopped}\nFinished reviews are kept: run the same command again to go on.")
    if args.grades:
        marks = json.loads((HERE / "thresholds.json").read_text())
        whole = {group: [case["id"] for case in load_cases((group,), [])] for group in sets}
        other = choose_setup(**marks["blocking_bugs_found"]["compared_with"])
        reference = summarise(run_cases(Steps(folder), cases, other, 1), grades)
        for failure in reference["failures"]:
            print(f"failed, in the reviews to compare with: {failure}")
        missed = missed_marks(summary, reference, marks, whole)
        print(
            "\n".join(["pass marks missed:", *(f"- {line}" for line in missed)]) if missed else f"every pass mark met for {' '.join(sets)}"
        )
        raise SystemExit(bool(missed))


if __name__ == "__main__":
    main()
