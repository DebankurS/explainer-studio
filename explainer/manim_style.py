import sys
from contextlib import contextmanager
from pathlib import Path

from manim import FadeOut, Scene

from explainer.voice import VOICE_MINE, tts


class NarratedScene(Scene):
    VOICE = VOICE_MINE

    @property
    def voice_dir(self):
        return Path(sys.modules[type(self).__module__].__file__).resolve().parent / "voice"

    @contextmanager
    def vo(self, text, pad=0.45):
        path, duration = tts(text, self.VOICE, self.voice_dir)
        if path:
            self.add_sound(path)
        start = self.renderer.time
        yield duration
        left = duration + pad - (self.renderer.time - start)
        if left > 0.05:
            self.wait(left)

    def clear_scene(self, run_time=0.8):
        mobs = list(self.mobjects)
        if mobs:
            self.play(*[FadeOut(m) for m in mobs], run_time=run_time)
        self.clear()
