# The upkeep bots

For the maintainer: what the bots do, how to start them, and how to stop them.

**So far only `/bot stop` has an effect.** `.github/workflows/upkeep.yml` finds your commands, counts Claude runs, chooses the next step and does it. No bot can call Claude yet.

## How it works

A run starts every three hours, when you write a `/bot` command, or by hand. It chooses one step and stops. Runs wait for each other, so two never work at the same time.

- **`pick`** runs `scripts/bots/pick.py`. It reads GitHub, chooses the step, and writes the run's summary: the step and the reason, the number of Claude runs, and everything it passed over with the reason. It can't write to GitHub.
- **`claim`** runs `scripts/bots/claim.py`. It does `/bot stop` and records the step in the status comment. It can write to issues and pull requests, but gets only the chosen step and never uses their text. A dry run skips it. Right before it records a start, it looks for the label `no-bots` again. Only its output `started` lets later jobs of the run go on, except in a dry run.
- **`report`** makes the run red if another job failed or `pick` passed over something broken, and says so.

`pick` looks at your unanswered commands first, oldest first. If a step can't be done now, it goes on to the next one, so nothing blocks the rest. A step that was already tried in the last 24 hours isn't tried again until something about it changes, such as a new commit or a new command.

If our own code can't handle one of the candidates, the summary names it as broken. The run does the next step and is red at the end, so that you notice.

**Don't re-run an old run.** Every job refuses that, because it would repeat an old decision. Start a new one:

```bash
gh workflow run upkeep.yml
```

GitHub can start a scheduled run hours late or leave it out, and stops the schedule after 60 days without activity in the repo.

## Commands

Write one at the very start of a comment on an issue or a pull request. Only your comments count. A comment by anyone else starts nothing and isn't counted.

| Command | Meaning |
|---|---|
| `/bot triage` | look into this issue |
| `/bot fix` | try to fix this bug, with any text after it as extra instructions |
| `/bot stop` | keep the bots away: adds the label `no-bots` |

Only `/bot stop` is available yet. The summary names the others and does nothing. A command older than 24 hours is ignored, so switching a bot on doesn't start old ones.

**`/bot stop`** works whenever `UPKEEP` is `on`, also at the daily limit, during a pause, and when the count fails. While an issue or pull request has the label, your other commands there are passed over too. To let the bots work there again, remove the label. A command from the last 24 hours that was passed over because of it then runs.

**Each command gets one attempt.** If the run fails, look at the issue or pull request, then write the command again.

**The exception is `/bot stop`.** If a run fails before the status comment answers it, a later run tries again, at most 3 times in 24 hours for the same command. After that the summary asks you to add the label by hand. If the status comment says that it didn't work, that is an answer, so it isn't tried again.

## The status comment

The bots keep one comment on each issue or pull request and change it in place. Its first line is a hidden marker, which `scripts/bots/status.py` reads and writes:

```
<!-- upkeep {"version": 1, "kind": "status", "command": {"id": 123, "time": "2027-01-01T12:00:00Z"}, "result": "stopped"} -->
```

| Field | Content |
|---|---|
| `version` | 1 |
| `kind` | `status` |
| `command` | ID and time of the last command handled there, or `null` |
| `result` | `started`, `done`, `failed`, `held_back` or `stopped` |

- **Answered commands:** a command counts as answered if its ID isn't higher than the one in the marker. So the newest answer also covers older commands on the same issue.
- **Only markers by `github-actions[bot]` count,** and only in the first line. A copy in someone else's comment changes nothing.
- **If you delete the comment,** the bots forget what they answered there. A command from the last 24 hours that was already tried still isn't repeated, as long as its run can be read. Only `/bot stop` is, as said above.

## Switching bots on and off

Each switch is a repository variable: `off`, `dry-run` or `on`. Anything else, or no value, means `off`.

| Variable | Controls |
|---|---|
| `UPKEEP` | everything |
| `UPKEEP_TRIAGE`, `UPKEEP_CHECKS`, `UPKEEP_DOCS`, `UPKEEP_FIX`, `UPKEEP_MERGE` | one bot each |

The stricter of `UPKEEP` and the bot's own variable counts. `dry-run` writes nothing to GitHub, and does a step only when you start the run by hand.

**To stop everything at once,** switch the bots off, then cancel the run in progress:

```bash
gh variable set UPKEEP --body off
gh run list --workflow upkeep.yml
gh run cancel <run>
```

## Limits

They are in `scripts/bots/settings.json`, so changing one is a reviewed change.

| In 24 hours | At most |
|---|---|
| Claude runs of all bots | 10 |
| of those: automatic triage | 3 |
| of those: new fixes | 3 |

- **What counts:** a run whose job `ask` started or may still start, so also one that failed, was cancelled, is waiting in the queue, or was a dry run.
- **If the count fails,** because an answer from GitHub is missing, unreadable or cut off, the limit counts as reached. The run is red if it then has nothing else to do.
- **Pauses:** After 3 failed Claude runs of one bot in 24 hours, that bot pauses. If Claude couldn't sign in or the plan was used up, all bots pause for 24 hours. A Claude run that you cancel counts as a failed one. A pause holds back only what starts by itself. Your commands and a task that you start by hand still work, within the daily limit.

## Known limits

- A contributor's own workflow can use the same concurrency group, and so cancel a run. The next run finds the commands that no run had chosen yet, and a `/bot stop` without an answer. Write any other command again.
- Up to 100 runs can wait. GitHub cancels any more, and the next run finds those commands too.
- Logs, summaries and artifacts are public. They hold only fixed sentences, numbers and names made by code. The files for Claude (artifact `task`) will hold text from issues. Artifacts are deleted after a day.
