import argparse
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PACKS = ROOT / "scripts"
SESSIONS = ROOT / "sessions"


def pack_sentences(name):
    path = PACKS / f"{name}.md"
    if not path.exists():
        available = ", ".join(sorted(p.stem for p in PACKS.glob("*.md") if p.stem != "freetalk"))
        sys.exit(f"unknown pack {name!r}; available: {available}")
    lines = path.read_text().splitlines()
    title = lines[0].lstrip("# ").strip()
    sentences = [m.group(1) for line in lines if (m := re.match(r"^\d+\.\s+(.*)$", line))]
    return title, sentences


def freetalk_prompts():
    prompts, current = {}, None
    for line in (PACKS / "freetalk.md").read_text().splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
        elif current and line.strip() and current not in prompts:
            prompts[current] = line.strip()
    return prompts


def main():
    parser = argparse.ArgumentParser(description="Assemble a recording session script from packs")
    parser.add_argument("name", help="session folder name, e.g. 02_general")
    parser.add_argument("--packs", default="core numbers", help="space-separated scripted packs")
    parser.add_argument("--talk", type=int, default=5, help="number of free-talk prompts")
    parser.add_argument("--prompts", default="", help="specific free-talk prompt ids, space-separated")
    parser.add_argument("--seed", type=int, default=None, help="seed for prompt selection")
    args = parser.parse_args()

    target = SESSIONS / args.name
    if (target / "script.md").exists():
        sys.exit(f"{target / 'script.md'} already exists")
    prompts = freetalk_prompts()
    chosen = args.prompts.split() if args.prompts else random.Random(args.seed).sample(sorted(prompts), min(args.talk, len(prompts)))
    unknown = [p for p in chosen if p not in prompts]
    if unknown:
        sys.exit(f"unknown prompt(s) {unknown}; available: {', '.join(sorted(prompts))}")

    out = [
        f"# Session {args.name}",
        "",
        "Free talk is the heart of this session; the short scripted parts fill in sounds and number formats.",
        "",
        "Setup (keep it identical across sessions):",
        "- Same mic, a hand-span or more away (15–20 cm), angled slightly off-axis, away from walls and corners, using the mic's low-cut if it has one, and input level with peaks around -12 dB.",
        "- Record with `explainer voice record "
        + args.name
        + " <id>`. From another app, save mono, 48 kHz, 24-bit WAV and check it by adding `--check`.",
        "- Scripted parts: 2 seconds of silence first, about 1 second between sentences. Don't read the numbers. Repeat any flubbed line.",
        "",
    ]
    n = 1
    for i, pack in enumerate(args.packs.split(), 1):
        title, sentences = pack_sentences(pack)
        out += [f"## Part {i}: {title}", "", f"Record as `part{i}.wav` (take id `part{i}`).", ""]
        for s in sentences:
            out.append(f"{n}. {s}")
            n += 1
        out.append("")
    out += ["## Free talk", "", "1–2 minutes per prompt, unscripted. Pauses and restarts are fine.", ""]
    for p in chosen:
        out += [f"- **{p}** → `freetalk_{p}.wav` (take id `freetalk_{p}`): {prompts[p]}"]
    target.mkdir(parents=True, exist_ok=True)
    (target / "script.md").write_text("\n".join(out) + "\n")
    minutes = (n - 1) * 5 / 60
    print(
        f"created {target / 'script.md'}: {n - 1} sentences (~{minutes:.0f} min) + {len(chosen)} free-talk prompts (~{len(chosen) * 1.5:.0f} min)"
    )


if __name__ == "__main__":
    main()
