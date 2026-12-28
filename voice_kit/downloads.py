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


class NotReady(SystemExit):
    def __init__(self, problem, fix):
        super().__init__(f"{problem}; {fix}")
        self.problem, self.fix = problem, fix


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
    "orpheus": Repo(
        "unsloth/orpheus-3b-0.1-ft",
        "eae2b6e5e429c81b95ac42a883ac64f126583d43",
        {
            "config.json": "48720eff2b6096b5b332b87f4a2c23f1c073059c4c34571ba2a0c857487511f1",
            "generation_config.json": "7743d26d00c238b85ae33b7c4bd0064c5dc7aceb6b28aae7e70e173ba668298a",
            "model.safetensors.index.json": "38b3093cc8266199752dbd76dda1ccd5bc0702d0d6b75f25a2286536f709163a",
            "model-00001-of-00002.safetensors": "1064bbba044a8ba0f5e1c88a9f301399c958875ca0db5fb216b7c7d39c91a6ca",
            "model-00002-of-00002.safetensors": "6fac70f10fa2d2c37e06952366d43a0a4363b7e9e5fe48572b29f4a21b3479a9",
            "tokenizer.json": "fc3fecb199b4170636dbfab986d25f628157268d37b861f9cadaca60b1353bce",
            "tokenizer_config.json": "d670e34e9ea7f2e30083a94cc83f1aefc3baa4c93116616fde446322514f5894",
            "special_tokens_map.json": "f17390e64274b3117a7f99afa87eb1de93097b820842c68bd626aff53d73d7f5",
            "chat_template.jinja": "5816fce10444e03c2e9ee1ef8a4a1ea61ae7e69e438613f3b17b69d0426223a4",
        },
    ),
    "snac": Repo(
        "hubertsiuzdak/snac_24khz",
        "d73ad176a12188fcf4f360ba3bf2c2fbbe8f58ec",
        {
            "config.json": "e119b9366d4f5e73c6ca5f31137c4ff361578bbb132953a5203afe037c4012be",
            "pytorch_model.bin": "4b8164cc6606bfa627f1a784734c1e539891518f1191ed9194fe1e3b9b4bff40",
        },
    ),
    "dia": Repo(
        "nari-labs/Dia-1.6B-0626",
        "ef2795fcc29c5abe6ffc91fd33808588b49bbc66",
        {
            "config.json": "4f4e9c50e6898fa79d6fe16e9991bebef07a4d3dd6926eee5eb7f7e39c88e04f",
            "generation_config.json": "df7c1f7e4dc1c3e35811b7b2e49abd89d8a8b9599ec732eb6b0d17d678548ac4",
            "model.safetensors.index.json": "89664ffd667582a41e71c9aa1a4ba9de8187ec9dcd1e7711d97ec57d6e32dec5",
            "model-00001-of-00002.safetensors": "9cf8f82d9f87d408f5da9cc0d73a3e9c4d9ca3633a4df3be4d283277b7ff1b1a",
            "model-00002-of-00002.safetensors": "54bf3a47ac13e28ba6193659d57bc63a46875685b211b071f782c32efc834343",
            "preprocessor_config.json": "7dfa85b765a7c5b3fb3907abf43ece88cd9edcbf39402e3e32e056b3275e5433",
            "tokenizer_config.json": "6c84315ff3c5214a5846bc3c08cb23fe01146906e4abf395519316732d602e64",
            "special_tokens_map.json": "4373f3b7455d5a34196fca520de10a0af2af9d7cc05f6177b4be73a8bcfb3f74",
        },
    ),
    "dia-codec": Repo(
        "descript/dac_44khz",
        "c1bc521685adf9cfe247bc39a5ca58917eda1ac4",
        {
            "config.json": "4eb55fb9af1990b8d608184ad29b70e358589719af7ea8d3c06998f7c2264a64",
            "model.safetensors": "6128ebff483a41422b0164d079a3773b0d8d82e64c4293d775994cbf8baf913a",
        },
    ),
}


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def have(name, root=ROOT):
    file = FILES[pinned_name(name)]
    target = Path(root) / file.path
    if target.exists() and sha256(target) != file.sha256:
        raise NotReady(f"{target} doesn't match its pinned checksum", "delete it and run this again to download it")
    return target.exists()


def ensure(name, root=ROOT):
    file = FILES[name]
    target = Path(root) / file.path
    if have(name, root):
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f"{target.name}.part")
    print(f"downloading {target.name}", flush=True)
    try:
        failed = subprocess.run(["curl", "-fL", "--progress-bar", "-o", str(partial), file.url]).returncode
    except FileNotFoundError:
        raise NotReady(f"couldn't download {file.url}: curl is missing", "install curl, then run this again") from None
    if failed:
        partial.unlink(missing_ok=True)
        raise NotReady(f"couldn't download {file.url}", "check the internet connection, then run this again")
    if sha256(partial) != file.sha256:
        partial.unlink()
        raise NotReady(f"{file.url} doesn't match its pinned checksum, so it wasn't installed", "run this again")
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


def pinned_name(name):
    if name != "deep-filter":
        return name
    machine = {"amd64": "x86_64"}.get(platform.machine().lower(), platform.machine().lower())
    name = f"deep-filter-{platform.system().lower()}-{machine}"
    if name not in FILES:
        raise NotReady(f"no deep-filter build for {platform.system()}-{platform.machine()}", "process the recordings on another computer")
    return name


def get(name, root=ROOT):
    target = ensure(pinned_name(name), root)
    if name == "deep-filter":
        target.chmod(0o755)
    return target


def main(names):
    for name in names:
        get(name)
        print(f"have {name}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
