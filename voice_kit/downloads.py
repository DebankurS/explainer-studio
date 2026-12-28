import hashlib
import platform
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent
KOKORO = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
DEEP_FILTER = "https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/deep-filter-0.5.6"
F5_REVISION = "84e5a410d9cead4de2f847e7c9369a6440bdfaca"
WHISPER_REVISION = "5359861c739e955e79d9a303bcbc70fb988958b1"


class File(NamedTuple):
    path: str
    url: str
    sha256: str


class Repo(NamedTuple):
    repo: str
    revision: str
    files: dict


FILES = {
    "whisper": File(
        "models/ggml-large-v3-turbo.bin",
        f"https://huggingface.co/ggerganov/whisper.cpp/resolve/{WHISPER_REVISION}/ggml-large-v3-turbo.bin",
        "1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69",
    ),
    "f5-vocab": File(
        "train_data/Emilia_ZH_EN_pinyin/vocab.txt",
        f"https://huggingface.co/SWivid/F5-TTS/resolve/{F5_REVISION}/F5TTS_v1_Base/vocab.txt",
        "2a05f992e00af9b0bd3800a8d23e78d520dbd705284ed2eedb5f4bd29398fa3c",
    ),
    "kokoro": File(
        "models/kokoro/kokoro-v1.0.onnx",
        f"{KOKORO}/kokoro-v1.0.onnx",
        "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5",
    ),
    "kokoro-voices": File(
        "models/kokoro/voices-v1.0.bin",
        f"{KOKORO}/voices-v1.0.bin",
        "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
    ),
    "deep-filter-darwin-arm64": File(
        "tools/deep-filter",
        f"{DEEP_FILTER}-aarch64-apple-darwin",
        "4601e7f4e4c03e59a4c5b5000216ef3add3e808799cfccd95e14e83ea4611081",
    ),
    "deep-filter-darwin-x86_64": File(
        "tools/deep-filter",
        f"{DEEP_FILTER}-x86_64-apple-darwin",
        "d3be84003acb7c23e738ad7f70a158ec779a8d233a82e7fa3e717d112eb5b50f",
    ),
    "deep-filter-linux-x86_64": File(
        "tools/deep-filter",
        f"{DEEP_FILTER}-x86_64-unknown-linux-musl",
        "70775e251eee44c0f2451a1e833326cf8bcbbe304d3e7cd12851e6fce72ef7da",
    ),
    "deep-filter-linux-aarch64": File(
        "tools/deep-filter",
        f"{DEEP_FILTER}-aarch64-unknown-linux-gnu",
        "14e02a1c0028f3ca0bdf83b62b3336e56ba0556894ef295a95e8573f06557166",
    ),
}

F5_BASE = "F5TTS_v1_Base/model_1250000.safetensors"
HUB = {
    "f5-base": Repo("SWivid/F5-TTS", F5_REVISION, {F5_BASE: "670900fd14e6c458b95da6e9ed317cdb20dbaf7a1c02ac06a05475a9d32b6a38"}),
    "vocos": Repo(
        "charactr/vocos-mel-24khz",
        "0feb3fdd929bcd6649e0e7c5a688cf7dd012ef21",
        {
            "config.yaml": "da9033922f969a47f0c160010226919e59f27761fd5066f3828d46de6650b0fc",
            "pytorch_model.bin": "97ec976ad1fd67a33ab2682d29c0ac7df85234fae875aefcc5fb215681a91b2a",
        },
    ),
    "chatterbox": Repo(
        "ResembleAI/chatterbox",
        "5bb1f6ee58e50c3b8d408bc82a6d3740c2db6e18",
        {
            "ve.safetensors": "f0921cab452fa278bc25cd23ffd59d36f816d7dc5181dd1bef9751a7fb61f63c",
            "t3_cfg.safetensors": "914cb1696f47527fe8852ca8f1fe1fa63cb34f76f9c715e84e067b744dd0da81",
            "s3gen.safetensors": "2b78103c654207393955e4900aac14a12de8ef25f4b09424f1ef91941f161d4e",
            "tokenizer.json": "d71e3a44eabb1784df9a68e9f95b251ecbf1a7af6a9f50835856b2ca9d8c14a5",
            "conds.pt": "6552d70568833628ba019c6b03459e77fe71ca197d5c560cef9411bee9d87f4e",
        },
    ),
}


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def ensure(name, root=ROOT):
    file = FILES[name]
    target = Path(root) / file.path
    if target.exists():
        if sha256(target) != file.sha256:
            sys.exit(f"{target} doesn't match its pinned checksum; delete it and run this again to download it")
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f"{target.name}.part")
    print(f"downloading {target.name}", flush=True)
    if subprocess.run(["curl", "-fL", "--progress-bar", "-o", str(partial), file.url]).returncode:
        partial.unlink(missing_ok=True)
        sys.exit(f"couldn't download {file.url}")
    if sha256(partial) != file.sha256:
        partial.unlink()
        sys.exit(f"{file.url} doesn't match its pinned checksum; nothing was installed")
    partial.replace(target)
    return target


def hub(name):
    from huggingface_hub import hf_hub_download

    repo = HUB[name]
    folder = None
    for filename, expected in repo.files.items():
        path = Path(hf_hub_download(repo_id=repo.repo, filename=filename, revision=repo.revision))
        if sha256(path) != expected:
            sys.exit(f"{path} doesn't match its pinned checksum; delete it and run this again to download it")
        folder = path.parents[filename.count("/")]
    return folder


def base_weights():
    return hub("f5-base") / F5_BASE


def deep_filter():
    machine = {"amd64": "x86_64"}.get(platform.machine().lower(), platform.machine().lower())
    name = f"deep-filter-{platform.system().lower()}-{machine}"
    if name not in FILES:
        sys.exit(f"no deep-filter build for {platform.system()}-{platform.machine()}")
    ensure(name).chmod(0o755)


def main(names):
    for name in names:
        if name == "deep-filter":
            deep_filter()
        else:
            ensure(name)
        print(f"have {name}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
