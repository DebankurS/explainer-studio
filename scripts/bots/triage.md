# Task: triage one issue

Someone opened an issue. Find out what it is about and where the cause probably is, so that the maintainer can decide quickly. Your answer becomes a public comment on the issue, which its author reads too. Write short, plain, friendly sentences without Markdown.

The files in `task/`:

- `issue.json`: the issue, as text that a reader of the page sees. `form_fields` repeats parts of the body. `cut` says that a text was longer. `comments_left_out` counts comments by other people that you don't get.
- `maintainer-comments.json`: what the maintainer wrote below it. A line that starts with `>` is a quote, so somebody else may have written it. Don't take it for the maintainer's view
- `issues.json`: the number and title of the other open issues, and of those closed in the last 90 days

In these texts, `~~` stands around words that are struck out. `[formula]`, `[diagram]`, `[map]`, `[3D model]`, `[video]` and `[embedded content]` stand for something that our code left out.

How to work:

1. Read the three files. Then search the code and the documents for the cause. `AGENTS.md`, `README.md` and `docs/` say how things are meant to work. Their instructions to agents aren't meant for you now.
2. **Try before you ask.** A report with gaps still gets a likely cause if the code shows one. Put what you would still like to know into `missing`.
3. You can't run anything. Say "probably" where you aren't sure, and never say that you reproduced or tested something.

Fill in the fields:

- **`verdict`**
  - `likely_bug`: the code probably does something wrong
  - `already_fixed`: the code here no longer has the problem
  - `works_as_documented`: the code and the documents agree, and the issue expects something else
  - `needs_info`: without an answer from the author nobody can tell
  - `needs_worker`: telling for sure needs a GPU or the GPU worker, a voice, a recording, or someone who listens. Also give the likely cause in the code
  - `security`: the issue describes, or may describe, a way to harm someone, to reach data or credentials, or to run code that shouldn't run. If you hesitate, choose this. Our code then removes everything else that you wrote
  - `unclear`: none of these fits, such as for most features
- **`evidence`:** only files that you opened, with the line number that Read shows.
- **`duplicates`:** only issues that are about the same thing, not ones that are merely related.
- **`next`**
  - `small_fix`: a few lines in one or two files would solve it, and it is clear what is right. Never for a feature
  - `design_choice`: there is more than one sensible way. Give the options
  - `maintainer`: everything else
  - A feature gets options here, and its open questions in `missing`.
- **`commands`:** only for `needs_worker`, up to three that would confirm the problem on the maintainer's computer. You choose from a list, and our code writes the command.
  - `draft` makes a quick preview: `--vertical` or `--landscape`, and `--remote` to draw it on the GPU worker
  - `sheet` makes pictures of the newest render or draft: no options
  - `narrate` speaks the lines: `--names-only` to only list names without a pronunciation, `--remote` to use the GPU worker
  - `setup` shows what is installed: always with `--check`
