### Narration is checked word by word
- `make narrate` and `make voiceover` could accept a line with a wrong word, such as a missing "not" or a different number, because the check compared letters (#127). It now compares every word. Words that sound the same but are written differently still pass, and so does a missing "the", "a", "an", "of" or "and".
- With Kokoro, a line that fails is tried twice more at slightly different speeds before the run stops. GPU voices still get two new takes.
- A line that still fails is shown with the words that differ and what to do.
- `make voice-process` uses the same check. It no longer rejects "reranker" for "re-ranker", and no longer accepts a missing "not" or an opposite word.
- **After updating:** run `make deploy-gpu` once if you narrate on a GPU machine; until then, narration there stops without saving anything. Videos still in `.work/` are narrated again once. Takes you chose with `make redo` keep their number.
- The next `make voice-process` rebuilds every session, without denoising unchanged recordings again. Some clips that were `OK` may become `CHECK`, and some that were `CHECK` may become `OK`.
