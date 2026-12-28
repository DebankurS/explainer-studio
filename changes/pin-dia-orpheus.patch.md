### Dia and Orpheus use fixed model versions
- The models of the experimental Dia and Orpheus engines, and the audio codecs they need, now come from fixed versions with checksums (#130). A file that doesn't match stops the run. Every model the project downloads is now pinned.
- Orpheus training leaves out the held-out sentences in `voice_kit/heldout.txt`, like F5 training. It also no longer trains on clips marked `CHECK`, whose audio doesn't match their text.
