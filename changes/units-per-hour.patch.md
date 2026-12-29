### Short units in the narration check
- A line that says "kilometres per hour" or "megabytes per second" passes the check when Whisper writes "km/h" or "MB/s". It was rejected before, so a correct line had to be reworded. A different unit, such as "Mb/s" for "megabytes per second", still fails.
- The next `make voice-process` rebuilds every session, because the check is part of it.
