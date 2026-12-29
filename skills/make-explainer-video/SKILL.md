---
name: make-explainer-video
description: |
  Make a narrated explainer video with explainer-studio: plan a script, build Manim or Remotion visuals or a voice-over track, generate and verify narration, and render. Trigger when the user asks to make, script, narrate, or render an explainer or tutorial video, or mentions explainer-studio, NarratedScene, `explainer narrate`, or `explainer finish`.
---

# Make an explainer video

You need an [explainer-studio](https://github.com/DebankurS/explainer-studio) checkout (`explainer/voice.py` and `AGENTS.md` at the repo root). If you aren't in one, your whole reply is one question: may you clone it here and set it up? Who the video is for, what it covers and how it looks are agreed after setup, in the conversation `AGENTS.md` starts with.

```bash
git clone https://github.com/DebankurS/explainer-studio.git && cd explainer-studio && uv run explainer setup
```

The default Kokoro voice runs on the CPU, so no GPU is needed to get started.

Then read `AGENTS.md` and follow "Make a video about X" through to the hand-over. It points you to the playbook for the chosen style in `docs/agents/`. Its 🔍 gates are the quality bar: the video is finished when the last gate passes.
