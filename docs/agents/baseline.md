# Baseline playbook

A conversation before anything is written, so that the person can picture the video and you know what it has to teach. It's done when they have said yes to your description of the whole video and `.work/<topic>/baseline.md` is saved.

**How to talk.** Assume the person has never made a video and doesn't know there are different ways to make one.

- One question per message. Wait for the answer, and let it shape the next question. Skip whatever they've already told you.
- Everyday words, with something from their topic in every question. Describe what they would see and hear.
- Manim, Remotion and other tool names stay out of the conversation until the person uses one or asks.

## 1. Who it's for

Ask whether the video is for them, for someone else, or for anyone who finds it.

## 2. How it should explain

Ask how they'd like it explained. Offer two options invented for this topic (three at most), recommend one with the reason, and invite their own words. For "how attention works":

> What would help this click for you?
> 1. **Watch one real sentence go through it.** You'd see each word turn into numbers and follow them one step at a time. I'd go with this: a real example is easier to follow.
> 2. **See the big picture first.** A drawing starts as one box and grows as I explain each part, with very little maths.
>
> Pick one, or tell me what you have in mind.

Then keep going, one question at a time, until you could describe the video from its first picture to its last: what's on screen, the tone, the pace, the length, and whether it's for a phone held upright. Ask only where the answer would change the video; otherwise propose, and let them correct you. If an answer is vague ("make it fun"), reply with a concrete picture of what that would look like.

## 3. What they already know

For a video that's for them, say you have 4 to 6 quick questions so that it skips what they know, and that they can rate themselves from 1 to 5 instead. Use a rating only when they choose it: people judge their own knowledge poorly.

- Ask one multiple-choice question per message, on what the topic builds on and on the beliefs people commonly get wrong about it. Choose the next one from the last answer.
- Each has one right option, at least one that states a common false belief, and "I don't know". Vary where the right one sits.
- Take each answer without marking it; the video does the teaching.
- Finish with one open question: what do they want to be able to do or explain afterwards?

| Answer | Counts as |
|---|---|
| the right option | held |
| the option stating a false belief | misconception |
| any other wrong option, or "I don't know" | gap |

When the viewer is someone else or the public, or the person skips the questions, work out the likely level yourself, with the topic's best-known false belief. Tell them your assumption in a sentence or two and ask what's off.

## 4. Play it back

Describe the whole video in plain words: how it opens, what they'd see as it builds up, how it ends, and how long it is. Ask whether that's what they pictured. Change it and play it back again until they say yes.

Then choose the style from the table in `AGENTS.md` yourself. One video uses one style, so pick the one that can draw everything you described.

## 5. Save it

Write `.work/<topic>/baseline.md`. The script writer sees this file and none of the conversation, so it must hold everything they need.

```markdown
# Baseline: <topic>

Viewer: <who> (asked | rated themselves | assumed)
Goal: <what they want to be able to do or explain>
Style: manim | remotion | voiceover
Format: landscape | vertical | none, for a voice-over
Length: <what was agreed, or "as long as the build-up needs">

## The video they agreed to
<the description they said yes to, with the tone and pace>

## Held
- <idea>

## Gaps, most basic first
- <idea>

## Misconceptions
- Believes: <false belief>. Actually: <right idea>. Comes up with: <the gap it belongs to>

## Questions asked
- <question, its options, the right one, and their answer>
```

It describes a real person, so it stays in `.work/`, which git ignores and a successful final render deletes.
