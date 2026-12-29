### Clearer `make models`
- If one download fails, `make models` still gets the others, then lists every problem with its fix. It also says so when `curl` is missing.
- `make check` only checks the code now. It no longer prints the compute backend and the WSL2 graphics card; `scripts/compute.sh info` shows the backend.
