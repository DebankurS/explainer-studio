### `make new` can be repeated after a failure
- If `make new` fails or is stopped partway, for example while installing the Remotion packages, it leaves nothing behind, and you can run the same command again. Before, it said that the video already existed.
- When npm can't install the packages, `make new` shows what npm reported and what to run next.
- It now ends with the one command to run next, instead of a list.
