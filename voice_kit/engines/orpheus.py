import json
import random
import sys
import time
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf
import torch
from peft import LoraConfig, PeftModel, get_peft_model
from snac import SNAC
from transformers import AutoModelForCausalLM, AutoTokenizer

VOICE_NAME = "mine"
ROOT = next(p for p in Path(__file__).resolve().parents if (p / "refs.py").exists())
sys.path.insert(0, str(ROOT))
from device import pick_device
from downloads import hub
from training import training_clips
from usage import save_usage

DEVICE = pick_device()
CLIPS = ROOT / "clips"
ADAPTERS = ROOT / "ckpts" / "orpheus"

END_OF_TEXT = 128009
START_OF_SPEECH = 128257
END_OF_SPEECH = 128258
START_OF_HUMAN = 128259
END_OF_HUMAN = 128260
START_OF_AI = 128261
END_OF_AI = 128262
AUDIO_OFFSET = 128266


def snac_model():
    return SNAC.from_pretrained(str(hub("snac"))).eval().to(DEVICE)


def encode_audio(snac, path):
    wav, _ = librosa.load(path, sr=24000, mono=True)
    x = torch.from_numpy(wav).float().view(1, 1, -1).to(DEVICE)
    with torch.inference_mode():
        codes = snac.encode(x)
    out = []
    for i in range(codes[0].shape[1]):
        out += [
            codes[0][0][i].item() + AUDIO_OFFSET,
            codes[1][0][2 * i].item() + AUDIO_OFFSET + 4096,
            codes[2][0][4 * i].item() + AUDIO_OFFSET + 2 * 4096,
            codes[2][0][4 * i + 1].item() + AUDIO_OFFSET + 3 * 4096,
            codes[1][0][2 * i + 1].item() + AUDIO_OFFSET + 4 * 4096,
            codes[2][0][4 * i + 2].item() + AUDIO_OFFSET + 5 * 4096,
            codes[2][0][4 * i + 3].item() + AUDIO_OFFSET + 6 * 4096,
        ]
    return out


def decode_audio(snac, tokens):
    codes = [t - AUDIO_OFFSET for t in tokens]
    codes = codes[: len(codes) // 7 * 7]
    l1, l2, l3 = [], [], []
    for i in range(len(codes) // 7):
        c = codes[7 * i : 7 * i + 7]
        l1.append(c[0])
        l2 += [c[1] - 4096, c[4] - 4 * 4096]
        l3 += [c[2] - 2 * 4096, c[3] - 3 * 4096, c[5] - 5 * 4096, c[6] - 6 * 4096]
    layers = [torch.tensor(l, device=DEVICE).clamp(0, 4095).unsqueeze(0) for l in (l1, l2, l3)]
    with torch.inference_mode():
        return snac.decode(layers).squeeze().float().cpu().numpy()


def prompt_ids(tokenizer, text):
    return [START_OF_HUMAN] + tokenizer.encode(f"{VOICE_NAME}: {text}", add_special_tokens=True) + [END_OF_TEXT, END_OF_HUMAN]


def train(epochs, run):
    rows, held = training_clips(CLIPS)
    print(f"{len(rows)} clips; {len(held)} held out for evaluation", flush=True)
    base = hub("orpheus")
    tokenizer = AutoTokenizer.from_pretrained(base)
    snac = snac_model()
    samples = []
    for r in rows:
        codes = encode_audio(snac, CLIPS / r["file"])
        ids = prompt_ids(tokenizer, r["text"]) + [START_OF_AI, START_OF_SPEECH] + codes + [END_OF_SPEECH, END_OF_AI]
        samples.append(ids)
    del snac
    if DEVICE == "cuda":
        torch.cuda.empty_cache()
    print(f"{len(samples)} samples, longest {max(map(len, samples))} tokens", flush=True)

    model = AutoModelForCausalLM.from_pretrained(base, torch_dtype=torch.bfloat16, device_map=DEVICE, attn_implementation="sdpa")
    model.gradient_checkpointing_enable()
    model.enable_input_require_grads()
    model = get_peft_model(
        model,
        LoraConfig(
            r=64,
            lora_alpha=64,
            lora_dropout=0.0,
            bias="none",
            task_type="CAUSAL_LM",
            target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        ),
    )
    model.print_trainable_parameters()
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=2e-4, weight_decay=0.01)
    accum = 4
    total = epochs * len(samples) // accum
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / 5) * max(0.0, 1 - s / max(1, total)))
    out = ADAPTERS / run
    model.train()
    step = 0
    for epoch in range(1, epochs + 1):
        random.seed(epoch)
        order = random.sample(samples, len(samples))
        losses = []
        start = time.time()
        for i, ids in enumerate(order, 1):
            x = torch.tensor([ids], device=DEVICE)
            loss = model(input_ids=x, labels=x).loss / accum
            loss.backward()
            losses.append(loss.item() * accum)
            if i % accum == 0 or i == len(order):
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                opt.step()
                sched.step()
                opt.zero_grad()
                step += 1
        print(f"epoch {epoch}/{epochs} loss {np.mean(losses):.4f} ({time.time() - start:.0f}s, step {step})", flush=True)
        if epoch % 5 == 0 or epoch == epochs:
            model.save_pretrained(out / f"epoch{epoch}")
    print(f"saved adapters to {out}", flush=True)


def load(adapter):
    base = hub("orpheus")
    tokenizer = AutoTokenizer.from_pretrained(base)
    model = AutoModelForCausalLM.from_pretrained(base, torch_dtype=torch.bfloat16, device_map=DEVICE, attn_implementation="sdpa")
    if adapter:
        model = PeftModel.from_pretrained(model, str(ADAPTERS / adapter)).merge_and_unload()
    return tokenizer, model.eval(), snac_model()


def speak(tokenizer, model, snac, text, seed=42):
    torch.manual_seed(seed)
    x = torch.tensor([prompt_ids(tokenizer, text)], device=DEVICE)
    with torch.inference_mode():
        out = model.generate(
            input_ids=x,
            attention_mask=torch.ones_like(x),
            max_new_tokens=2400,
            do_sample=True,
            temperature=0.6,
            top_p=0.95,
            repetition_penalty=1.1,
            eos_token_id=END_OF_SPEECH,
            pad_token_id=END_OF_SPEECH,
        )[0].tolist()
    gen = out[x.shape[1] :]
    if START_OF_SPEECH in gen:
        gen = gen[len(gen) - gen[::-1].index(START_OF_SPEECH) :]
    gen = [t for t in gen if t >= AUDIO_OFFSET]
    return decode_audio(snac, gen)


def generate(items_path, out_dir, adapter):
    items = json.loads(Path(items_path).read_text())
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    tokenizer, model, snac = load(adapter)
    seconds = {}
    for i, item in enumerate(items, 1):
        target = out / f"{item['key']}.wav"
        if target.exists():
            continue
        start = time.time()
        wav = speak(tokenizer, model, snac, item["text"], item.get("seed", 42))
        seconds[item["key"]] = time.time() - start
        sf.write(target, wav, 24000, subtype="PCM_16")
        print(f"[{i}/{len(items)}] {seconds[item['key']]:.1f}s {item['text'][:70]}", flush=True)
    save_usage(out, seconds)


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "train":
        DEVICE = pick_device(training=True)
        train(int(sys.argv[2]), sys.argv[3])
    elif cmd == "gen":
        generate(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else None)
