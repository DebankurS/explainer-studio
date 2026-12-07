---
name: record-voice-session
description: |
  Record a voice session for a custom voice model with explainer-studio: create the session, hand the recorder to the user, review each take's quality report, process the takes into training clips, and check before syncing to the GPU host or uploading to Kaggle. Trigger when the user wants to record their voice, a new voice session or take, re-record a part, or asks about `make record`, `make session`, `.qc.json` reports, or blocked takes.
---

# Record a voice session

You need an [explainer-studio](https://github.com/DebankurS/explainer-studio) checkout (`voice_kit/record.py` and `AGENTS.md` at the repo root), set up with `make setup` and `make models training=1`.

Read `docs/agents/voice-model.md` and follow "Recording a session with the user". Its 🔍 gates are the quality bar: a take is done when its report passes and matches the session's other takes.
