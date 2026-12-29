### Narration is checked for pauses, pace and endings
- A line could have the right words and still sound wrong. `make narrate` and `make voiceover` now also look for a long pause inside a sentence, speech that is far too fast or slow, a last word that is cut off, and sound after the last word (#64).
- With an F5 or Chatterbox voice, such a line gets a new take by itself, within the same number of tries as a line with wrong words. If it still may not sound right, its latest take with the right words is kept.
- With Kokoro, you only see a warning, because Kokoro says the same text the same way every time.
- The lines to listen to are listed at the end, with what was measured and how to fix them. They never stop the narration. `make voiceover` and `make finish` then keep the working files, so you can still fix them. Once you're happy, run `make voiceover` again, or `make render`, to delete them.
- **After updating:** run `make deploy-gpu` once if you narrate on a GPU machine. Only new audio gets this check: it never makes a finished line again.
