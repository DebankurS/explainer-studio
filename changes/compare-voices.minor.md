### Compare voices on one scale
- `uv run explainer voice eval --voices <voice> <voice>...` compares any voices, such as an F5 checkpoint, Chatterbox and Kokoro, on the same sentences and prints one table (#114). Similarity and the new mel match run from 0 (other speakers) to 100 (your own recordings), next to pitch, tone, word check, speed and GPU memory.
- F5 and Chatterbox read every sentence three times. Voices that differ by no more than their takes do are reported as ties. The scores only make a shortlist, and you choose by ear.
- It needs a GPU worker over SSH or on this computer. Run `make deploy-gpu` once first, because it now also installs Kokoro there (about 350 MB).
- `explainer voice eval <version>` and `make train-eval` work as before.
