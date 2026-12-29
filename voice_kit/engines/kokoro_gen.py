import json
import multiprocessing
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from usage import save_usage

MODELS = Path(__file__).resolve().parents[1] / "models" / "kokoro"
LANGS = {"a": "en-us", "b": "en-gb"}
THREADS = 2
MAX_WORKERS = 4
BUDGET = 0.8

_kokoro = None


def auto_workers(cpus):
    return max(1, min(MAX_WORKERS, int(BUDGET * (cpus or 1)) // THREADS))


def jobs(env=os.environ, cpus=None):
    value = (env.get("KOKORO_JOBS") or "").strip()
    if value.isdigit() and int(value) > 0:
        return int(value)
    return auto_workers(cpus if cpus is not None else os.cpu_count())


def make_kokoro():
    import onnxruntime as rt
    from kokoro_onnx import Kokoro
    from kokoro_onnx.session import resolve_providers

    options = rt.SessionOptions()
    options.intra_op_num_threads = THREADS
    session = rt.InferenceSession(str(MODELS / "kokoro-v1.0.onnx"), sess_options=options, providers=resolve_providers())
    return Kokoro.from_session(session, str(MODELS / "voices-v1.0.bin"))


def _start(make):
    global _kokoro
    _kokoro = make()


def _speak(item, out):
    import soundfile as sf

    voice = item["voice"]
    start = time.time()
    samples, sr = _kokoro.create(item["text"], voice=voice, speed=float(item.get("speed", 1.0)), lang=LANGS.get(voice[0], "en-us"))
    spent = time.time() - start
    sf.write(Path(out) / f"{item['key']}.wav", samples, sr, subtype="PCM_16")
    return item["key"], spent


def generate(items, out_dir, jobs, make_kokoro):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    total = len(items)
    pending = [item for item in items if not (out / f"{item['key']}.wav").exists()]
    done = total - len(pending)
    for i in range(1, done + 1):
        print(f"PROGRESS generate {i} {total}", flush=True)
    if not pending:
        return
    seconds = {}
    workers = min(jobs, len(pending))
    if workers <= 1:
        _start(make_kokoro)
        for item in pending:
            key, seconds[key] = _speak(item, out)
            done += 1
            print(f"PROGRESS generate {done} {total}", flush=True)
        save_usage(out, seconds)
        return
    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(workers, mp_context=context, initializer=_start, initargs=(make_kokoro,)) as pool:
        for future in as_completed([pool.submit(_speak, item, str(out)) for item in pending]):
            key, seconds[key] = future.result()
            done += 1
            print(f"PROGRESS generate {done} {total}", flush=True)
    save_usage(out, seconds)


def main(items_path, out_dir):
    if not (MODELS / "kokoro-v1.0.onnx").exists():
        sys.exit("Kokoro model missing: run `make models` first")
    items = json.loads(Path(items_path).read_text())
    generate(items, out_dir, jobs(), make_kokoro)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
