# Voice Cloning Recording Script

Read this in the voice you want for the videos: calm, curious, like explaining something you find genuinely interesting to a friend. Don't perform; just talk.

## Setup

- Format: WAV, mono, 48 kHz, 24-bit. No MP3.
- Turn off any noise suppression or voice processing (Krisp, Zoom/Teams filters, macOS "Voice Isolation", NVIDIA Broadcast). The model should hear your raw voice.
- Quiet room, soft furnishings if possible. Kill fans and notifications.
- Stay a consistent distance from the mic (roughly a fist to a hand-span), use a pop filter if you have one.
- Levels: loudest peaks around -6 dB, never clipping.
- Leave about one second of silence between sentences. One continuous file is fine; it gets split automatically.
- Flubbed a line? Pause, then just say it again. Repeats get cleaned up.
- Save to `voice_kit/recordings/` as `part1.wav`, `part2.wav`, `part3.wav`.

## Part 1: Natural narration

1. How does a machine actually make sense of language? It's a surprisingly deep question.
2. Let's start with something simple, and build up from there, one piece at a time.
3. Here's the thing that took me a while to appreciate.
4. Notice what happens when we slowly rotate this arrow around.
5. At first, this might feel completely arbitrary. But stick with me.
6. And that, really, is the whole idea.
7. You might be wondering: why would anyone design it this way?
8. Take a moment to really let that sink in.
9. It's a bit like searching a library for the one book you need.
10. So, what's going on under the hood here?

## Part 2: Technical vocabulary

11. A transformer breaks the text into tokens, and turns each token into an embedding.
12. Each embedding is a vector in a very high dimensional space.
13. We multiply it by the query matrix, the key matrix, and the value matrix.
14. The dot product between a query and a key tells us how relevant they are to each other.
15. Then we divide by the square root of the key dimension, and apply a softmax.
16. The attention pattern is a grid of weights, and each column adds up to one.
17. Masking sets every entry below the diagonal to negative infinity.
18. Multi-head attention runs many of these heads in parallel.
19. After that comes a feed-forward network, also called a multilayer perceptron.
20. Gradient descent nudges the parameters, little by little, to reduce the loss.
21. Eigenvalues, eigenvectors, matrices, and linear transformations.
22. GPT-3 has about one hundred and seventy-five billion parameters.

## Part 3: Range and expression

23. Wait, really? That's it?
24. Yes! That's exactly right.
25. Hmm. Let's think about that a little more carefully.
26. Two, four, eight, sixteen, thirty-two, sixty-four.
27. The quick brown fox jumps over the lazy dog, while the curious cat watches quietly.
28. She sells sea shells by the sea shore, and the shells she sells are surely sea shells.
29. In the end, the fluffy blue creature roamed the verdant forest, completely unaware of how much math it had inspired.
30. Thanks for watching, and I'll see you in the next one.

## Optional: Free talk (strongly recommended)

Record 1 to 2 minutes of yourself just explaining something you know well, unscripted: your job, a hobby, how something works. Save it as `part4_freetalk.wav`. Unscripted speech captures your natural rhythm better than reading does, and it gets transcribed automatically.
