import argparse
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from datetime import datetime
from pathlib import Path

import numpy as np
import soundfile as sf
from take_check import PEAK_TARGET, RATE, check_file, describe

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
SESSIONS = ROOT / "sessions"
CONFIG = REPO / "config.env"
DEEP_FILTER = ROOT / "tools" / ("deep-filter.exe" if os.name == "nt" else "deep-filter")
VIRTUAL = ("zoom", "teams", "krisp", "blackhole", "loopback", "soundflower", "broadcast", "virtual", "voicemeeter")
METER_FLOOR = -60
METER_WIDTH = 40
ROOM_TONE_SECONDS = 2


def load_sounddevice():
    try:
        import sounddevice
    except OSError:
        sys.exit("PortAudio is missing. On Debian/Ubuntu: sudo apt install libportaudio2 (Fedora: portaudio).")
    return sounddevice


def config_value(key):
    if os.environ.get(key):
        return os.environ[key]
    if not CONFIG.exists():
        return ""
    for line in CONFIG.read_text().splitlines():
        if line.startswith(f"{key}="):
            value = line.split("=", 1)[1].strip()
            m = re.match(r"""^(["'])(.*?)\1\s*(#.*)?$""", value)
            if m:
                return m.group(2)
            return "" if value.startswith("#") else re.sub(r"\s+#.*$", "", value).strip()
    return ""


def save_mic(name):
    if not CONFIG.exists():
        shutil.copy(REPO / "config.example.env", CONFIG)
    lines = [line for line in CONFIG.read_text().splitlines() if not line.startswith("REC_DEVICE=")]
    CONFIG.write_text("\n".join(lines + [f"REC_DEVICE={name}"]) + "\n")
    print(f"saved REC_DEVICE={name} to config.env (change later with: make record ... mic=change)")


def input_devices(sd):
    return [(i, d) for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] > 0]


def choose_mic(sd, ask_default):
    devices = input_devices(sd)
    if not devices:
        sys.exit("no microphones found")
    default = sd.default.device[0]
    names = {i: d["name"] for i, d in devices}
    if ask_default and default in names:
        answer = input(f"Record from '{names[default]}'? [Y/n] ").strip().lower()
        if answer in ("", "y", "yes"):
            return names[default]
    print("Available microphones:")
    for n, (_, d) in enumerate(devices, 1):
        print(f"  {n}) {d['name']}")
    choice = input("Choose a number: ").strip()
    if not choice.isdigit() or not 1 <= int(choice) <= len(devices):
        sys.exit("invalid choice")
    return devices[int(choice) - 1][1]["name"]


def find_device(sd, name):
    for i, d in input_devices(sd):
        if d["name"] == name:
            return i, d
    sys.exit(f"microphone '{name}' not found; is it plugged in? (pick another with: make record ... mic=change)")


def device_notes(sd, index, info):
    notes = []
    try:
        sd.check_input_settings(device=index, samplerate=RATE, channels=1, dtype="float32")
    except Exception as e:
        sys.exit(f"'{info['name']}' can't record mono at {RATE} Hz: {e}")
    if any(v in info["name"].lower() for v in VIRTUAL):
        notes.append("this looks like a virtual or call-app device that processes audio; pick the real mic")
    if info["default_samplerate"] < 44100:
        notes.append(f"the device runs at {info['default_samplerate']:.0f} Hz (a Bluetooth headset?); use a wired mic")
    elif info["default_samplerate"] != RATE:
        notes.append(
            f"the device runs at {info['default_samplerate']:.0f} Hz and the system converts it to {RATE} Hz; set it to {RATE} Hz if you can"
        )
    return notes


def script_for(session, take):
    script = session / "script.md"
    if not script.exists():
        sys.exit(f"{script} not found; create the session first: make session name={session.name}")
    text = script.read_text()
    m = re.fullmatch(r"part(\d+)", take)
    if m:
        section = re.search(rf"^## Part {m.group(1)}\b.*?$(.*?)(?=^## |\Z)", text, re.M | re.S)
        if section:
            return [line for line in section.group(1).splitlines() if re.match(r"^\d+\.\s", line)]
    elif take.startswith("freetalk"):
        for line in text.splitlines():
            if f"`{take}`" in line:
                return [line.split("): ", 1)[-1]]
    ids = re.findall(r"take id `([^`]+)`", text)
    sys.exit(f"take '{take}' isn't in {script.name}; take ids: {', '.join(ids)}")


def meter(level_db, peak_db):
    span = -METER_FLOOR
    fill = int(max(0, min(span, level_db - METER_FLOOR)) / span * METER_WIDTH)
    target = int((PEAK_TARGET - METER_FLOOR) / span * METER_WIDTH)
    bar = ["#" if i < fill else "-" for i in range(METER_WIDTH)]
    bar[target] = "|"
    return f"[{''.join(bar)}] {level_db:6.1f} dB  max {peak_db:6.1f} dB"


def capture(sd, index, out):
    blocks = queue.Queue()
    state = dict(level=-120.0, peak=-120.0, overflows=0, frames=0, nonzero=False)

    def callback(data, frames, time_info, status):
        if status.input_overflow:
            state["overflows"] += 1
        blocks.put(data[:, 0].copy())

    def writer():
        with sf.SoundFile(str(out), "w", samplerate=RATE, channels=1, subtype="PCM_24") as f:
            while (block := blocks.get()) is not None:
                f.write(block)
                peak = float(np.max(np.abs(block))) if len(block) else 0.0
                state["nonzero"] = state["nonzero"] or peak > 0
                state["level"] = 20 * np.log10(peak + 1e-9)
                state["peak"] = max(state["peak"], state["level"])
                state["frames"] += len(block)

    stop = threading.Event()

    def display():
        while not stop.wait(0.1):
            seconds = state["frames"] / RATE
            if seconds > 0.6 and not state["nonzero"]:
                print("\nthe mic is sending pure silence; press Enter to stop", file=sys.stderr)
                return
            cue = "stay silent" if seconds < ROOM_TONE_SECONDS else "speak     "
            print(f"\r{int(seconds // 60)}:{seconds % 60:04.1f} {cue} {meter(state['level'], state['peak'])}", end="", file=sys.stderr)

    thread = threading.Thread(target=writer)
    thread.start()
    shown = threading.Thread(target=display, daemon=True)
    try:
        with sd.InputStream(device=index, samplerate=RATE, channels=1, dtype="float32", blocksize=1024, callback=callback):
            shown.start()
            try:
                input()
            except (KeyboardInterrupt, EOFError):
                pass
    finally:
        stop.set()
        blocks.put(None)
        thread.join()
    print(file=sys.stderr)
    return state["overflows"]


def play(sd, audio, sr):
    print("playing (Ctrl-C stops)")
    try:
        sd.play(audio, sr)
        sd.wait()
    except KeyboardInterrupt:
        sd.stop()


def play_cleaned(sd, path, seconds=20):
    if not DEEP_FILTER.exists():
        print("the denoiser isn't installed; run: make models training=1")
        return
    audio, sr = sf.read(str(path), dtype="float32", frames=seconds * RATE)
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "preview.wav"
        sf.write(str(src), audio, sr, subtype="FLOAT")
        subprocess.run([str(DEEP_FILTER), "-D", "-o", str(Path(tmp) / "out"), str(src)], check=True, capture_output=True)
        cleaned, sr = sf.read(str(Path(tmp) / "out" / src.name), dtype="float32")
    print(f"cleaned preview of the first {seconds} s (make voice-process applies the same cleaning)")
    play(sd, cleaned, sr)


def free_name(prev, take, stamp):
    prev.mkdir(exist_ok=True)
    name, n = f"{take}.{stamp}", 1
    while (prev / f"{name}.wav").exists() or (prev / f"{name}.qc.json").exists():
        name, n = f"{take}.{stamp}-{n}", n + 1
    return prev / name


def sibling(base, suffix):
    return base.parent / f"{base.name}{suffix}"


def archive_take(session, take, prev):
    wav, qc = session / f"{take}.wav", session / f"{take}.qc.json"
    if not wav.exists():
        return
    base = free_name(prev, take, datetime.fromtimestamp(wav.stat().st_mtime).strftime("%Y%m%d-%H%M%S"))
    wav.rename(sibling(base, ".wav"))
    if qc.exists():
        qc.rename(sibling(base, ".qc.json"))


def write_report(path, report, extra=None):
    path.write_text(json.dumps({**report, **(extra or {})}, indent=2) + "\n")


def check_only(session, take, as_json):
    path = session / f"{take}.wav"
    if not path.exists():
        sys.exit(f"{path} not found")
    report = check_file(path)
    write_report(session / f"{take}.qc.json", report)
    print(json.dumps(report, indent=2) if as_json else describe(report))
    return 1 if report["verdict"] == "block" else 0


def record_loop(sd, session, take, mic, index, notes):
    prev = session / "prev"
    lines = script_for(session, take)
    while True:
        print(f"\nRecording {session.name}/{take}.wav from '{mic}'. Read:\n")
        for line in lines:
            print(f"  {line}")
        for note in notes:
            print(f"note: {note}")
        input(f"\nPress Enter to start. Stay silent {ROOM_TONE_SECONDS} s, speak (peaks near {PEAK_TARGET} dB), then press Enter to stop.")
        started = datetime.now().strftime("%Y%m%d-%H%M%S")
        base = free_name(prev, take, started)
        raw = sibling(base, ".wav")
        overflows = capture(sd, index, raw)
        report = check_file(raw, overflows)
        meta = dict(device=mic, recorded=started)
        print(describe(report))
        if report["verdict"] == "block":
            write_report(sibling(base, ".qc.json"), report, meta)
            print(f"not kept as the take; the audio stays in {raw.relative_to(REPO)}")
            choice = input("[r] record again  [p] play  [Enter] quit: ").strip().lower()
            while choice == "p":
                play(sd, *sf.read(str(raw), dtype="float32"))
                choice = input("[r] record again  [Enter] quit: ").strip().lower()
            if choice == "r":
                continue
            return 1
        final = session / f"{take}.wav"
        archive_take(session, take, prev)
        raw.rename(final)
        write_report(session / f"{take}.qc.json", report, meta)
        print(f"saved {final.relative_to(REPO)}")
        while True:
            choice = input("[Enter] done  [p] play  [c] play cleaned preview  [r] record again: ").strip().lower()
            if choice == "p":
                play(sd, *sf.read(str(final), dtype="float32"))
            elif choice == "c":
                play_cleaned(sd, final)
            elif choice == "r":
                break
            else:
                return 0


def main():
    parser = argparse.ArgumentParser(description="Record one take of a voice session, with quality checks")
    parser.add_argument("session", help="session folder, e.g. 02_general")
    parser.add_argument("take", help="take id from the session's script.md, e.g. part1 or freetalk_story")
    parser.add_argument("--choose-mic", action="store_true", help="pick the microphone again")
    parser.add_argument("--check", action="store_true", help="check the existing take instead of recording")
    parser.add_argument("--json", action="store_true", help="with --check, print the report as JSON")
    args = parser.parse_args()

    session = SESSIONS / args.session
    if args.check:
        return check_only(session, args.take, args.json)
    if not sys.stdin.isatty():
        sys.exit("recording needs an interactive terminal; to check an existing take, add --check")
    script_for(session, args.take)
    sd = load_sounddevice()
    mic = config_value("REC_DEVICE")
    if not mic or args.choose_mic:
        mic = choose_mic(sd, ask_default=not args.choose_mic)
        save_mic(mic)
    index, info = find_device(sd, mic)
    return record_loop(sd, session, args.take, mic, index, device_notes(sd, index, info))


if __name__ == "__main__":
    sys.exit(main())
