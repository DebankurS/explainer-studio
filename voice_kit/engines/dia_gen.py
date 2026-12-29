import json
import sys
import time
from pathlib import Path

import librosa
import soundfile as sf
import torch
from transformers import DacModel, DiaFeatureExtractor, DiaForConditionalGeneration, DiaProcessor, DiaTokenizer

sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "refs.py").exists())))
from device import pick_device
from downloads import hub
from refs import build_ref
from usage import save_usage

SR = 44100
TOKENS_PER_SECOND = 86
WORDS_PER_SECOND = 2.6
SAMPLING = {"guidance_scale": 3.0, "temperature": 1.8, "top_p": 0.90, "top_k": 45, "do_sample": True}


def main(items_path, out_dir):
    items = json.loads(Path(items_path).read_text())
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    device = pick_device()
    base = hub("dia")
    codec = DacModel.from_pretrained(hub("dia-codec"))
    processor = DiaProcessor(DiaFeatureExtractor.from_pretrained(base), DiaTokenizer.from_pretrained(base), codec)
    model = DiaForConditionalGeneration.from_pretrained(base, torch_dtype=torch.bfloat16).to(device).eval()
    refs, seconds = {}, {}
    for i, item in enumerate(items, 1):
        target = out / f"{item['key']}.wav"
        if target.exists():
            continue
        spec = item["ref"]
        if spec not in refs:
            ref_file, ref_text = build_ref(spec)
            refs[spec] = (librosa.load(ref_file, sr=SR, mono=True)[0], ref_text)
        ref_audio, ref_text = refs[spec]
        torch.manual_seed(item.get("seed", 42))
        inputs = processor(text=[f"[S1] {ref_text} [S1] {item['text']}"], audio=[ref_audio], padding=True, return_tensors="pt").to(device)
        prompt_len = processor.get_audio_prompt_len(inputs["decoder_attention_mask"])
        budget = int(len(item["text"].split()) / WORDS_PER_SECOND * TOKENS_PER_SECOND * 1.6) + 172
        start = time.time()
        with torch.inference_mode():
            outputs = model.generate(**inputs, max_new_tokens=budget, **SAMPLING)
        audio = processor.batch_decode(outputs, audio_prompt_len=prompt_len)[0]
        audio = audio.float().cpu().numpy() if torch.is_tensor(audio) else audio
        seconds[item["key"]] = time.time() - start
        sf.write(target, audio.squeeze(), SR, subtype="PCM_16")
        print(f"[{i}/{len(items)}] {seconds[item['key']]:.1f}s {item['text'][:70]}", flush=True)
    save_usage(out, seconds)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
