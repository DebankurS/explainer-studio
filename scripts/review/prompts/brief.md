# The brief

The maintainer reads `brief` first, and may decide from it alone. They know this project but aren't a security expert. Your words never change the verdict, so just be clear and honest.

For every text:

- One sentence, at most 20 words and 200 characters. Longer text is cut off.
- Everyday words. If you need a technical term, say what it means instead.
- Name what really happens, and to whom or to what. Leave out "may potentially", "could possibly" and "various improvements".
- No Markdown and no line breaks. Don't write the verdict, a severity, or advice on whether to merge: code adds those.
- Describe what the change does, not what its description claims.

The three fields:

- `what`: what is different after this change. Always fill it in.
  - Good: “Rendering a video again now replaces the old file instead of asking first.”
  - Bad: “Refactors the output handler and improves the overwrite logic.” It doesn't say what changes for anyone.
- `worst_case`: the worst thing that your `critical` and `high` findings lead to. If you have none, leave it empty, and don't invent a danger.
  - Good: “Someone loses a finished video, with no way to get it back.”
  - Bad: “This may potentially result in data integrity issues.” It is vague and names no real loss.
- `check`: at most three questions, the most important first. Each has `path`, `line` and `text`, with the path and line chosen as for a finding. The maintainer must be able to answer yes or no from that place and what they know about the project, and "yes" must mean it is fine.
  - Good: “Should a new video replace the old one without asking?”
  - Bad: “Consider the implications of the new overwrite semantics.” It isn't a question, and nobody can answer it.

When to ask questions:

- In the security check, ask at least one. The maintainer may have to approve these files, so ask about the part of the change that matters most, even if you found nothing wrong.
- In the code review, ask only about a `critical` or `high` finding. Otherwise leave the list empty.

Use your tools first and answer once you have read the whole change. Think it through before you answer.
