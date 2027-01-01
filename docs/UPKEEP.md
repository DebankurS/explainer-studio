# The upkeep bots

For the maintainer: what the bots do, how to start them, and how to stop them.

**So far there are triage and `/bot stop`.** `.github/workflows/upkeep.yml` finds new issues and your commands, counts Claude runs, chooses the next step and does it.

## How it works

A run starts when someone else opens an issue, when you write a `/bot` command, every three hours, or by hand. It chooses one step and stops. Runs wait for each other, so two never work at the same time.

- **`pick`** runs `scripts/bots/pick.py`. It reads GitHub, chooses the step, and writes the run's summary: the step and the reason, how many Claude runs count towards each daily limit, and everything it passed over with the reason. New issues that already have comments aren't listed while automatic triage can't start, because their comments aren't read then. It can't write to GitHub.
- **`claim`** runs `scripts/bots/claim.py`. It does `/bot stop` and records the step in the status comment. It can write to issues and pull requests, but gets only the chosen step and never uses their text. A dry run skips it. Right before it records a start, it looks for the label `no-bots` again. Only its output `started` lets later jobs of the run go on, except in a dry run.
- **`ask`** runs `scripts/bots/ask.py`, which asks Claude. It has the Claude token and can't write to GitHub. Claude can only read files: the repo at the recorded commit, and the data that `pick` saved.
- **`post`** runs `scripts/bots/post.py`. It checks Claude's answer again, writes the report into the status comment and adds a label. It can write to issues, but not to pull requests, and has no secret. In a dry run it writes only the run's summary. If Claude failed, it writes the reason, and the run is red.
- **`report`** makes the run red if another job failed or `pick` passed over something broken, and says so.

`pick` looks at your unanswered commands first, then at new issues, both oldest first. If a step can't be done now, it goes on to the next one, so nothing blocks the rest. A step that was already tried in the last 24 hours isn't tried again until something about it changes, such as a new commit or a new command.

If our own code can't handle one of the candidates, the summary names it as broken. The run does the next step and is red at the end, so that you notice.

**Don't re-run an old run.** Every job refuses that, because it would repeat an old decision. Start a new one:

```bash
gh workflow run upkeep.yml
```

A run that a new issue starts only looks at new issues, oldest first. The run every three hours makes up for one that was lost or held back, and does everything else. Issues that you or a bot open start nothing, and no issue does unless `UPKEEP` and `UPKEEP_TRIAGE` are both `on`. After 10 such runs in 24 hours, further ones stop at once, and the scheduled run looks at the new issues.

GitHub can start a scheduled run hours late or leave it out, and stops the schedule after 60 days without activity in the repo.

## Commands

Write one at the very start of a comment on an issue or a pull request. Only your comments count. A comment by anyone else starts nothing and isn't counted.

| Command | Meaning |
|---|---|
| `/bot triage` | look into this open issue, also if you opened it |
| `/bot fix` | try to fix this bug, with any text after it as extra instructions |
| `/bot stop` | keep the bots away: adds the label `no-bots` |

`/bot fix` isn't available yet. The summary names it and does nothing. A command older than 24 hours is ignored, so switching a bot on doesn't start old ones.

**`/bot stop`** works whenever `UPKEEP` is `on`, also at a daily limit, during a pause, and when the count fails. While an issue or pull request has the label, your other commands there are passed over too. To let the bots work there again, remove the label. A command from the last 24 hours that was passed over because of it then runs.

**Each command gets one attempt.** If the run fails, look at the issue or pull request, then write the command again.

**At the daily limit for commands,** or if the count of Claude runs fails, the status comment says that the command was held back and when it can work again. That counts as an answer, so write the command again later.

**The exception is `/bot stop`.** If a run fails before the status comment answers it, a later run tries again, at most 3 times in 24 hours for the same command. After that the summary asks you to add the label by hand. If the status comment says that it didn't work, that is an answer, so it isn't tried again.

## Triage

Claude reads one issue and the code, and code writes a report into the status comment: what kind of issue it is, the likely cause, the places to look at, what is missing, possible duplicates and the next step. Nothing is run, so nothing is confirmed.

**Which issues:** open ones by other people, opened on or after `triage_from` in `scripts/bots/settings.json`, that have no status comment yet. With `/bot triage` or a start by hand, any open issue. Never a pull request, an issue that a bot opened, or one with the label `no-bots`.

To try it on one issue without writing to GitHub, set the bot to `dry-run`. The report is then in the run's summary:

```bash
gh variable set UPKEEP_TRIAGE --body dry-run
gh workflow run upkeep.yml -f task=triage -f number=<issue>
```

Without a number, it takes the oldest new issue. That counts as automatic triage, so a pause and the limit of automatic triages hold it back.

- **What Claude gets:** the title and text of the issue, your comments, and the titles of the open issues and of those closed in the last 90 days. The report says how many comments by others were left out. `scripts/bots/issues.py` takes the text from the page as GitHub shows it, so text hidden in the source, such as an HTML comment or the alt text of an image, isn't in it. Formulas, diagrams, maps, 3D models and any content that the code doesn't know are replaced by a word such as `[diagram]`, because their source can hold text that nobody sees. Quotes and struck-out text stay marked. Long texts are cut.
- **What Claude can answer:** only the fields and values in `scripts/bots/triage.schema.json`. `scripts/bots/triage.py` refuses the whole answer if a file doesn't exist, a duplicate wasn't in the list, or a command isn't on the list. A line number that the file doesn't have is only left out. Claude never writes a command: it picks one, and code builds the line.
- **Labels:** code adds `bug`, `enhancement`, `documentation` or `question` if the issue has none of them. It removes none and closes nothing.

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
| Claude runs that no command started | 10 |
| of those: automatic triage | 3 |
| Claude runs started by your commands | 30 |
| New fixes | 3 |
| Runs started by new issues that look for work | 10 |

- **Your `/bot` commands have a limit of their own,** so they still work when the other 10 runs are used up, and use up none of them. A task that you start by hand counts towards the 10. If it isn't known whether a command started a run, the run counts towards both limits.
- **What counts:** a run whose job `ask` started or may still start, so also one that failed, was cancelled, or was a dry run. It counts for 24 hours from the time `ask` started, also if the run waited up to 19 hours before. A run that still waits in the queue doesn't count yet: it counts the others when its turn comes. If GitHub lists a run as waiting that is older than the current one, its jobs are read first, because the list may be out of date.
- **One triage** may use at most $0.50 at list prices, 30 turns and 10 minutes.
- **If the count fails,** because an answer from GitHub is missing, unreadable or cut off, both limits count as reached. The run is red if it then has nothing else to do.
- **Pauses:** After 3 failed Claude runs of one bot in 24 hours, that bot pauses. If Claude couldn't sign in or the plan was used up, all bots pause for 24 hours. A Claude run that you cancel counts as a failed one. A pause holds back only what starts by itself. Your commands and a task that you start by hand for one issue still work, within their daily limits.

## Weekly checks

`.github/workflows/weekly-checks.yml` tests the repo every Monday in ways that pull requests aren't tested. It has no secrets and can't write to GitHub, because it runs new versions of other people's packages. Claude isn't called.

| Job | What it does |
|---|---|
| `newest-packages` | takes the newest version of every Python package that `pyproject.toml` allows, lists what changed, and runs every code check. Nothing is committed |
| `make-a-video` | makes a new Manim and a new Remotion video from the templates, drafts them without audio, and checks that each draft exists and has the right size |
| `reminders` | fails when something waits for you, as listed below |

**They don't cover** voices, audio or the GPU worker. Nothing is spoken, transcribed or trained, and the GPU worker's own packages aren't tried. So a green run says nothing about these.

**If GitHub stops every schedule in the repo, the weekly checks stop too,** and no reminder comes. GitHub does that after 60 days without activity.

**`reminders` fails when:**

- the Claude token expires in less than 30 days, by `claude_token_expires` in `scripts/bots/settings.json`. [How to renew it](PR_REVIEW.md#renewing-the-claude-token)
- `release.yml` or `upkeep.yml` hasn't had a scheduled run for 3 days. GitHub may have switched the schedule off: `gh workflow enable <file>` switches it on again
- `release.yml` didn't make a release or version tag that is newer than `releases_from` in the same file. Find out who made it. If it is fine, set `releases_from` to that version in a pull request
- one of these couldn't be checked

**So far a failed check is only red on the Actions page.** To run the checks now, or to let one job fail on purpose:

```bash
gh workflow run weekly-checks.yml
gh workflow run weekly-checks.yml -f fail=make-a-video
```

Two jobs save what they found as an artifact for 7 days: `packages.json` has the `name`, `old` and `new` version of each changed package, and `reminders.json` the reminders that failed. Both can be wrong on purpose if a new package is malicious, so code that reads them must check every field.

## Known limits

- A contributor's own workflow can use the same concurrency group, and so cancel a run. The next run finds the commands that no run had chosen yet, and a `/bot stop` without an answer. Write any other command again.
- Up to 100 runs can wait. GitHub cancels any more, and the next run finds those commands too.
- **Many issues at once** can't start more Claude runs than the limits allow, but they can hold up your commands. A command waits behind the runs that are already in the queue, which can take an hour or more. They can also use up the 1,000 requests an hour that GitHub allows all workflows of this repo together. Each scheduled run and each command needs about one request for every issue opened by others in the last 43 hours, so roughly 250 issues are enough if three such runs fall into one hour. Until the hour is over, no Claude run starts, `/bot stop` doesn't work, and the review of pull requests can fail too. To end it, set `UPKEEP_TRIAGE` to `off`, so that new issues start nothing, cancel the waiting runs, and limit who can open issues under "Interaction limits" in the repo's settings.
- **Cancelled runs can pause automatic triage.** GitHub may list `ask` as cancelled although Claude never started. Such a run counts as a failed Claude run, and three of them in 24 hours pause the bot. A contributor's workflow in the same concurrency group could cause that. Your commands still work.
- Logs, summaries and artifacts are public. Those of the bots hold only fixed sentences, numbers and names made by code. The exceptions are the report on an issue and two artifacts: `task` with the text of the issue, and `answer` with Claude's checked answer. The logs of the weekly checks can hold any text from other people's packages, so never trust what they say. Artifacts are deleted after a day, those of the weekly checks after 7 days.
- If a run is cancelled while Claude works, by you or through the concurrency group, nothing more is written. The status comment keeps saying that Claude is looking into it, and the issue isn't triaged again by itself, also if it is new. For 7 days, the summary of each run names such open issues under "Never finished". Write `/bot triage` there to start again.
