### Draft a Remotion video before narrating it
- `make draft` and `make studio` no longer need `make voiceover` first (#163). Lines without audio get silence and an estimated length, as in Manim drafts. `make render` still refuses them.
- A Remotion draft always follows the current `script.md`. After you edit a line, the draft shows the new text, and `make render` asks you to narrate it first.
- `make draft` says which lines have an estimated length and which names have no pronunciation entry yet, for both styles.
