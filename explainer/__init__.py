from explainer.voice import VOICE_MINE, VOICE_PUBLISH, assemble, collect, parse_script, tts

__all__ = ["VOICE_MINE", "VOICE_PUBLISH", "NarratedScene", "assemble", "collect", "parse_script", "tts"]


def __getattr__(name):
    if name == "NarratedScene":
        from explainer.manim_style import NarratedScene

        return NarratedScene
    raise AttributeError(name)
