import json
import os
import subprocess
import tempfile
from pathlib import Path

import downloads
from clip_store import file_stat, write_atomic

ROOT = Path(__file__).resolve().parent
DEEP_FILTER = ROOT / "tools" / "deep-filter"
DENOISE_ATTEMPTS = 3


def source_record(cleaned):
    return cleaned.with_name(f"{cleaned.stem}.source.json")


def made_from(cleaned, recording):
    try:
        return json.loads(source_record(cleaned).read_text(encoding="utf-8")) == {"recording": recording, "cleaned": file_stat(cleaned)}
    except (OSError, ValueError):
        return False


def run_deep_filter(src, out):
    command = [str(DEEP_FILTER), "-D", "-o", str(out), str(src)]
    try:
        subprocess.run(command, check=True, capture_output=True)
    except FileNotFoundError:
        downloads.get("deep-filter", ROOT)
        subprocess.run(command, check=True, capture_output=True)


def denoise_once(src, partial):
    with tempfile.TemporaryDirectory() as tmp:
        f32 = Path(tmp) / src.name
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-c:a", "pcm_f32le", str(f32)], check=True)
        run_deep_filter(f32, Path(tmp) / "out")
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", str(Path(tmp) / "out" / src.name), "-c:a", "pcm_s24le", str(partial)], check=True
        )


def deep_filter_failure(error):
    printed = error.stderr.decode(errors="replace").strip()
    if printed:
        return f"deep-filter exited with code {error.returncode}: {printed}"
    return f"deep-filter printed nothing and exited with code {error.returncode}"


def denoise(src, dst):
    if dst.exists() and made_from(dst, file_stat(src)):
        return
    partial = dst.with_name(f"{dst.stem}.partial.wav")
    dst.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(DENOISE_ATTEMPTS):
        recording = file_stat(src)
        try:
            denoise_once(src, partial)
        except subprocess.CalledProcessError as e:
            partial.unlink(missing_ok=True)
            if file_stat(src) != recording:
                continue
            if e.cmd[0] != str(DEEP_FILTER):
                raise
            raise SystemExit(f"{src.parent.name}/{src.name}: couldn't be denoised: {deep_filter_failure(e)}") from e
        if file_stat(src) == recording:
            os.replace(partial, dst)
            write_atomic(source_record(dst), json.dumps({"recording": recording, "cleaned": file_stat(dst)}))
            return
        partial.unlink()
    raise SystemExit(f"{src.parent.name}/{src.name}: kept changing while it was being denoised")
