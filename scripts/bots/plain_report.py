from check_report import finish, run_link
from reminders import SENTENCES

NO_LIST = "The job saved no list of what is due, or an unreadable one."
EMPTY_LIST = "The job failed, but its list names nothing that is due."


def render_reminders(step, repo):
    reminders = step["reminders"]
    lines = ["## Something needs the maintainer", ""]
    if reminders:
        lines += [f"- {SENTENCES[reminder['name']].format(**reminder)}" for reminder in reminders]
    else:
        lines.append(f"{NO_LIST if reminders is None else EMPTY_LIST} The log of the run says more.")
    where = f"https://github.com/{repo}/blob/{step['commit']}/docs/UPKEEP.md#weekly-checks"
    return finish([*lines, "", f"[What each reminder means]({where}). {run_link(step, repo)}"])


def render_without_claude(step, repo):
    if step["check"] == "reminders":
        return render_reminders(step, repo)
    return finish(
        [
            "## This failed, and the cause isn't known",
            "",
            f"`{step['check']}` failed, and there is no log that our code can read, so Claude wasn't asked. {run_link(step, repo)}",
        ]
    )


def render_started(step, repo, own_run):
    return finish(
        [
            f"**`{step['check']}` failed, and Claude is looking into it.** The result will replace this text. "
            "If this text stays, Claude's run was stopped, and the same failure isn't looked at again. "
            f"{run_link(step, repo)}, or [Claude's run]({own_run})."
        ]
    )


def render_passed(step, repo):
    return finish(
        [
            f"**`{step['check']}` passes again.** [See the run](https://github.com/{repo}/actions/runs/{step['item']}). "
            "The last report is in the edit history of this text."
        ]
    )
