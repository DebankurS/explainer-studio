### Making a voice needs less setup and explains itself
- The denoiser is downloaded when a recording first needs it, so `make models training=1` is no longer a step before `make voice-process` or the cleaned preview in `make record`.
- `make deploy-gpu` and `make train` say which voice clips they replace before they start. Over SSH, the clips on the GPU host are replaced by the ones on your computer. On Kaggle, they become a new version of your private dataset.
- `make train-status` shows the epoch, the update, how busy the GPU is and the saved checkpoints in plain words, instead of the raw training log.
- `make session`, `make record`, `make voice-process`, `make train` and `make train-eval` end with the command to run next, and a failure says what went wrong.
- Versions, session names and clip names with spaces or symbols are refused, because they can't be used on the GPU host.
