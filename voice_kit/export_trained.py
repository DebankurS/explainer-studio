import os
import sys
from pathlib import Path

import torch

DATASET = os.environ.get("VK_DATASET", "mine")
CKPTS = Path(__file__).resolve().parent / "ckpts" / DATASET


def export(update):
    src = CKPTS / f"model_{update}.pt"
    dst = CKPTS / f"trained_{update}.pt"
    ck = torch.load(src, map_location="cpu", weights_only=False)
    weights = {f"ema_model.{k}": v.half() for k, v in ck["model_state_dict"].items()}
    torch.save({"ema_model_state_dict": weights}, dst)
    print(f"{DATASET}/{src.name} -> {dst.name} ({dst.stat().st_size / 1e9:.2f} GB)", flush=True)


if __name__ == "__main__":
    for u in sys.argv[1:]:
        export(int(u))
