# Script playbook

For the subagent that writes a video's narration. Read `.work/<topic>/baseline.md` first: it holds the viewer, the video they agreed to, and what they know. Write the narration to `.work/<topic>/narration.md`, then report the outline in your reply. Create no scenes and run no `explainer` commands.

## Structure

- **One video, built up from first principles.** Start at the most basic gap and order the rest so that each idea rests only on what came before.
- **Held ideas** get a one-line recap where they're first used. Explaining them at length slows down someone who knows them.
- **Gaps** get most of the time. If no length was agreed, take as long as the build-up needs; otherwise stay within about 15% of it, pauses included.
- **Misconceptions** are corrected where they come up in the build-up, just before the idea that replaces them: state the belief plainly, show a case where it breaks, then teach the right idea. One about the foundation therefore opens the video. Say "it's natural to think", so the viewer isn't scolded.
- **A question to the viewer** is a judgement call by topic. Use one where predicting the answer makes the explanation land, such as a surprising result; many videos need none, and two is the most. Take it from "Questions asked" when one fits. It goes just before the part that answers it, and that part says which option is right and why the tempting one fails. When it's about a misconception, ask first, then state the belief and break it. Leave out "I don't know", and keep options short: they're shown, not spoken, and the viewer has about 3 seconds.

## Format

The voice-over format, whatever the style:

- `#` is the title and each `##` starts a chapter (YouTube needs at least 3, each 10 s or longer). A video of less than half a minute needs none.
- One paragraph per narration line: 1–4 sentences, one idea, conversational, about 150 words per minute.
- `[pause 1.5]` on its own line adds silence.
- `<!-- comments -->` aren't spoken. Put one on its own line before a paragraph to say what's on screen when that isn't obvious.
- A question to the viewer is its own paragraph, with its options in a comment before it and `[pause 3]` after it:

  ```markdown
  <!-- question: A) They are fixed after training | B) They are worked out for each sentence | C) They depend on distance -->
  Where do you think the attention weights come from?

  [pause 3]
  ```

## Wording

- **Spell symbols the way they're spoken:** "W Q", "root d k", "x squared". The voice reads text literally.
- **Write names as they're written** ("vLLM", "KV", "GPU"), not letter by letter: spaced letters sound choppy.
- **Simplify openly:** call a toy example a toy, and don't claim that every real system works that way.

## 🔍 Before you report

Check the narration against the baseline, line by line, and fix it until all of these hold: every gap has a part that teaches it, every misconception is broken before its right idea, nothing held gets more than a recap, no line uses an idea before it's introduced, every worked number is right, and it's the video the viewer agreed to.

Report the outline: for each chapter, what it covers, which gaps and misconceptions it handles, and its rough length. Then list any worked numbers the visuals must match, and the names a voice might misread.
