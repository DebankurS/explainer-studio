import json
import sys
from pathlib import Path


def peak_gpu_mib():
    torch = sys.modules.get("torch")
    if torch is None:
        return 0
    return round(torch.cuda.max_memory_reserved() / 2**20) if torch.cuda.is_available() else None


def save_usage(out_dir, seconds):
    usage = {"seconds": {key: round(spent, 3) for key, spent in seconds.items()}, "peak_gpu_mib": peak_gpu_mib()}
    (Path(out_dir) / "usage.json").write_text(json.dumps(usage))
