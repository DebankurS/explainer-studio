from device import pick_device
from downloads import base_weights, hub
from f5_tts.api import F5TTS


def load(ckpt=None, vocab=None):
    return F5TTS(
        model="F5TTS_v1_Base",
        ckpt_file=str(ckpt or base_weights()),
        vocab_file=str(vocab or ""),
        vocoder_local_path=str(hub("vocos")),
        device=pick_device(),
    )
