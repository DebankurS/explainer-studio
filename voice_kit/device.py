import functools
import os
import sys

import torch


@functools.cache
def pick_device(training=False):
    forced = os.environ.get("VK_DEVICE")
    if forced:
        return forced
    if torch.cuda.is_available():
        return "cuda"
    if torch.backends.mps.is_available():
        return "mps"
    if training:
        sys.exit("no GPU found (CUDA and MPS unavailable); refusing to train on the CPU. Set VK_DEVICE=cpu to force it.")
    print("warning: no GPU found (CUDA and MPS unavailable); running on the CPU, which is much slower", file=sys.stderr)
    return "cpu"


if __name__ == "__main__":
    device = pick_device(training="--training" in sys.argv)
    name = torch.cuda.get_device_name(0) if device == "cuda" else ""
    print(f"device: {device} {name}".rstrip())
