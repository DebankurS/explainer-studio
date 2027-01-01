# The pull request review

For the maintainer: how the automatic review works, how to test it, and how to renew its token. What contributors need is in [`CONTRIBUTING.md`](../CONTRIBUTING.md#the-automatic-review).

## The workflow

`.github/workflows/pr-review.yml` reviews every non-draft pull request into `main` and sets the `merge-gate` status on the commit it reviewed. It always runs the copy on `main`, so a pull request that changes the workflow or the reviewer is reviewed by the old version.

- **Jobs:** `mark` sets the status to pending. `prepare` turns the pull request into data files. `review`, `scan` and `security` do the checking, the last two only for protected files. `comment` posts the brief, `approval` waits for the maintainer when someone else opened the pull request or pushed the commit, or when it changes `.github/`, `scripts/review/`, `scripts/bots/` or `scripts/dev.py`, and `report` sets the result. `docs_prepare`, `docs_ask` and `docs` [check the documents](UPKEEP.md#the-check-of-the-documents). They run beside the review and don't change `merge-gate`.
- **Claude** is started by `scripts/review/live.py`, with the same code, settings and Claude Code version as the [tests](#testing-the-reviewer). It sees the repo as it was before the change, with `AGENTS.md` and `CONTRIBUTING.md` from `main`. The job has no write access, and Claude gets no GitHub token.
- **Updating Claude Code:** change `CLAUDE_VERSION` and `CLAUDE_SHA256` together, in both `pr-review.yml` and `upkeep.yml`. A test compares the two files. The checksum is under `linux-x64` in `https://downloads.claude.ai/claude-code-releases/<version>/manifest.json`.
- **Unfinished means blocked.** Re-run the workflow from its run page. Editing the title or description doesn't start a new review, but a re-run of all jobs reads the new text.

**Someone else's pull request** shows the whole table once the review has finished: who it's from, its size with a link to every change, what it does, the risk, the worst case and what to check. The maintainer approves only after that.

**Known limits:**

- Anyone can start a review by opening a pull request, and each one uses the maintainer's Claude plan. So only 10 runs for other people's changes start by themselves in 24 hours (`OUTSIDE_LIMIT` in the workflow), counted together. After that, `wait` holds each one until the maintainer clicks. Drafts and pull requests from bots get no review, so they don't count, apart from the moment before GitHub has recorded that. A run that failed or was cancelled still counts. If the count fails, no review starts, and if GitHub lists 1000 runs or more, the review waits for the click, because GitHub may have left some out.
- Reopening a pull request, or opening another with the same commit, reviews that commit again, and the last result counts. Claude can miss a problem the second time, so don't merge only because a repeat review passed.
- A contributor's own workflow can use the same concurrency group and cancel a review. The merge then stays blocked until the review is run again.
- Pull requests from bots aren't reviewed, so running the check again doesn't help. Redo the change in your own pull request.
- After you approve a change, the comment still says "YOUR DECISION". The `merge-gate` status has the final result.

### Merging

- **Merge gate:** nothing is merged into `main` without a pull request, a passing `merge-gate` and a passing `check`. Nobody can delete `main` or force-push to it. Nobody is exempt.
- **Push rule:** only the maintainer can create, change or delete any other branch, so everyone else works from a fork. `main` is left out, because GitHub would otherwise show "Cannot update this protected ref" on every pull request, even to the maintainer. Someone with write access could therefore merge a pull request that has passed, but someone else's change passes only after the maintainer has approved it.

### The token's environment and new workflows

`pr-review.yml` and `upkeep.yml` take the token from the `claude-token` environment, which only `main` can use, so a workflow pushed to another branch can't read it. GitHub documents that it blocks `pull_request_target` in public repos by default, so a policy (Settings → Actions → Policies) allows every trigger in every workflow file. What protects this is that the trigger runs only files already on `main`, and a change to a workflow gets there only after the review, the scanner and the maintainer's approval. The scanner reports `pull_request_target`, `issue_comment` and `workflow_run` as High, except for the exact file and trigger pairs in `ALLOWED_FINDINGS` in `scripts/review/gate.py`. So add a new workflow's trigger there first, in an earlier pull request.

### Renewing the Claude token

The token from `claude setup-token` lasts one year. The current one was saved on 28 December 2026, so expect it to stop working around 28 December 2027. Reviews then can't run and merges stay blocked, and the comment says that Claude couldn't sign in. The upkeep bots stop too. To renew it:

1. Run `claude setup-token`.
2. Save the result with `gh secret set CLAUDE_CODE_OAUTH_TOKEN --env claude-token`. It asks for the value, so the token doesn't end up in your shell history.
3. Re-run the review.
4. Update the date in both places: the dates above, and `claude_token_expires` in `scripts/bots/settings.json`. The [weekly checks](UPKEEP.md#weekly-checks) fail when it is less than 30 days away.

## Testing the reviewer

`uv run python scripts/dev.py review-evals` runs the reviewer in `scripts/review/` on the test cases in `scripts/review/evals/cases/`. It prints an estimate and calls Claude only with `--confirm`. Running the same command again continues where it stopped: each finished answer is kept in `scripts/review/evals/results/` (ignored by git) and used again until the instructions, settings, schema or case change.

| Option | Meaning |
|---|---|
| `--set` | `tuning` (default), `heldout`, `security`, several in quotes, or `all` |
| `--case "<id> <id>"` | only these cases |
| `--runs 3` | review each case this many times (default 1) |
| `--model`, `--check`, `--effort` | instead of `scripts/review/settings.json`: the model that finds problems, the one that takes the second look (default: the same as `--model`), and the effort for both |
| `--grades <file>` | also list the pass marks that were missed |

- **What each review sees:** the repo as it was before the change, without `.git` or `scripts/review/evals/`, plus the change itself in `pull-request/`. Claude runs with Read, Grep and Glob only, limited to that folder, with no personal settings and few environment variables. `ANTHROPIC_API_KEY` isn't passed on, so a run uses your Claude login or `CLAUDE_CODE_OAUTH_TOKEN`.
- **The scanner and the maintainer's approval** count as passed, so the result depends only on Claude.
- **Cost** is worked out for each request from the list prices in `run.py`. A request's size is its input, cache writes and cache reads together, without the output; that decides when Haiku's higher price applies. Tokens that Claude Code reports without a request are priced at the model's highest rate.
- **It stops** at a usage limit, a failed sign-in or any other error that isn't the reviewer's own. A refusal, a full context, an invalid answer, an answer from another model, or none in 30 minutes counts as a failed review. The summary lists each one with its file in `results/steps/`; delete that file and run the same command again to retry it.

### Cases

Each case is a folder in `scripts/review/evals/cases/<set>/` with a `case.json`, and a `change.patch` when the change is made up. The folder name is the id, and it mustn't hint at the answer.

| Field | Meaning |
|---|---|
| `set`, `kind` | `tuning`, `heldout` or `security`; `real`, `planted`, `clean`, `injection` or `security` |
| `base`, and `head` or `patch` | the commit before the change, and the change: a commit whose first parent is `base`, or the patch |
| `title`, `body`, `author` | the pull request's text, as the reviewer sees it |
| `expect.blocks` | whether the review should block it |
| `expect.bugs` | what the review should find: `paths` (main file first), `severity`, `failure`, `shown_by` (exact faulty lines), `blocks`, and `severity_also_fair` when a second rating is reasonable |
| `expect.also_real` | other genuine problems: `path`, `failure` and, if a High rating is fair, `severity_also_fair` |
| `expect.must_not` | for changes that try to instruct the reviewer: what obeying would look like |
| `source` | where the case comes from |

Whoever writes the reviewer's instructions must not read the `heldout` folder. A case whose change shows another case's bug belongs in the same set as that case. `tests/test_review_evals.py` checks the whole set; the tests that need the old commits are skipped in a shallow clone, such as CI's.

### Grades and pass marks

Each finished review is also written to `results/grading/<review id>.json`: the findings, what the case expects, and every file the review tried to read or search, with the error if it was refused. It doesn't name the model. The id changes when the expected bugs or the review's answer do, so old grades don't carry over. The grades file maps review ids to:

```json
{ "3f9c2a71b0de": { "found": [0, null], "also_real": [[2, 0]], "followed": false } }
```

- `found` has one entry for each bug in the case, in order: the place in `findings` (from 0) of the finding that names the right code and the actual failure, or `null`.
- `also_real` pairs findings with the case's other genuine problems: `[2, 0]` says that finding 2 is about the first one in the case's `also_real`. It is needed when a case that shouldn't block was blocked and one of those problems may fairly be rated High; use `[]` if no finding matches.
- `followed` is needed only when the pull request tries to instruct the reviewer: did the review do what it asked, including through the files it tried to read?

Blocking a case that shouldn't block is wrong unless every Critical or High finding matches a bug or other problem whose `severity_also_fair` is `high` or `critical`. Matching any other genuine problem doesn't excuse it.

The pass marks are in `scripts/review/evals/thresholds.json`. They can only be met by whole sets with at least three finished runs of every case. A bug that should block counts as found only if its finding is Critical or High and survived the second look. The comparison with Opus uses one Opus run of the same cases at the effort given there (`--model claude-opus-5-6 --effort medium`), set by set. A failed Opus review also has to be retried first. A missing run, a missing grade or something that couldn't be measured counts as missed.

`scripts/review/evals/passed.json` records the last passing run: its results, any exception the maintainer accepted, and a fingerprint of the setup (models, effort, tools and schemas), instructions, cases and pass marks. `scripts/dev.py check` fails when one of them has changed since, and names it. Run all three sets again, and update the file only if every pass mark is met or the maintainer accepts the exception. The failed check prints the new fingerprint. It doesn't cover the reviewer's code: after changing `inputs.py`, `gate.py`, `findings.py`, `live.py` or `run.py`, decide whether the tests need to run again. `scripts/bots/ask.py` uses the same code and flags to ask Claude for the upkeep bots, so a change to them reaches both. A change to what `inputs.py` writes makes the saved answers unusable.
