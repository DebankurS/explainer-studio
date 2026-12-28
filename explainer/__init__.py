from importlib import import_module

VOICE = ("VOICE_MINE", "VOICE_PUBLISH", "assemble", "collect", "parse_script", "tts")

__all__ = ["VOICE_MINE", "VOICE_PUBLISH", "NarratedScene", "assemble", "collect", "parse_script", "tts"]


def __getattr__(name):
    if name == "NarratedScene":
        return import_module("explainer.manim_style").NarratedScene
    if name in VOICE:
        return getattr(import_module("explainer.voice"), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
