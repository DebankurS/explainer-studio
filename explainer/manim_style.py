import json
import os
import sys
import textwrap
from contextlib import contextmanager
from pathlib import Path

from manim import (
    DOWN,
    LEFT,
    RIGHT,
    UP,
    DefaultSectionType,
    FadeIn,
    FadeOut,
    LaggedStart,
    MarkupText,
    MathTex,
    Scene,
    SingleStringMathTex,
    Tex,
    Text,
    VGroup,
    config,
)
from manim.utils.exceptions import EndSceneEarlyException

from explainer.checks import FINAL_RENDER, unchecked_text
from explainer.formats import SAFE_AREAS, format_of, frame_size
from explainer.ranges import LINES_REPORT, drafted_lines, past_the_end
from explainer.script import timeline_entry
from explainer.voice import VIDEO_VOICE, VOICE_MINE, saved_voice, tts, voice_dir_of
from explainer.words import estimate_words, load_words, norm

FONTS_DIR = Path(__file__).resolve().parent / "fonts"
SERIF = "TeX Gyre Pagella"
SANS = "TeX Gyre Heros"
MONO = "JetBrains Mono NL"


def register_fonts():
    import manimpango

    for font in sorted(FONTS_DIR.glob("*.[ot]tf")):
        manimpango.register_font(str(font))


register_fonts()
Text.set_default(font=SANS)
MarkupText.set_default(font=SANS)
MIN_FONT_SIZE = 24


def wrapped_text(text, width, font_size, **kwargs):
    line = Text(text, font_size=font_size, disable_ligatures=True, **kwargs)
    chars = int(len(text) * width / line.width) + 1 if line.width > width else 0
    while line.width > width and chars > 1:
        chars -= 1
        line = Text(textwrap.fill(text, chars), font_size=font_size, disable_ligatures=True, **kwargs)
    return line


class Line(float):
    def __new__(cls, duration, scene, start, words):
        line = super().__new__(cls, duration)
        line.scene, line.start, line.words = scene, start, words
        return line

    def at(self, word, n=1):
        hits = [w for w in self.words if norm(w["text"]) == norm(word)]
        if len(hits) < n:
            raise ValueError(f"{word!r} (occurrence {n}) is not in the line: {' '.join(w['text'] for w in self.words)}")
        return hits[n - 1]["start"]

    def cue(self, word, n=1):
        left = self.at(word, n) - (self.scene.renderer.time - self.start)
        if left > 0.02:
            self.scene.wait(left)


class NarratedScene(Scene):
    VOICE = VOICE_MINE
    CHECK_LAYOUT = True

    def __init__(self, *args, **kwargs):
        config.frame_width, config.frame_height = frame_size(config.pixel_width, config.pixel_height)
        self._narration_log, self._chapter_log, self._unchecked, self._voices = [], [], [], []
        self._drafted = drafted_lines()
        self._skipping = bool(self._drafted)
        self._skip_started = False
        super().__init__(*args, **kwargs)

    @property
    def voice_dir(self):
        return voice_dir_of(Path(sys.modules[type(self).__module__].__file__).resolve().parent)

    def _line_voice(self):
        own_classes = type(self).__mro__[: type(self).__mro__.index(NarratedScene)]
        if any("VOICE" in vars(chooser) for chooser in (self, *own_classes)):
            return self.VOICE
        return os.environ.get(VIDEO_VOICE) or saved_voice(self.voice_dir.parent) or self.VOICE

    def chapter(self, title):
        self._chapter_log.append({"title": title, "start": round(self.renderer.time, 3)})

    def play(self, *args, **kwargs):
        if self._skipping and not self._skip_started:
            self._skip_started = True
            self.next_section()
        super().play(*args, **kwargs)

    def next_section(self, name="unnamed", section_type=DefaultSectionType.NORMAL, skip_animations=False):
        super().next_section(name, section_type, skip_animations or self._skipping)

    def tear_down(self):
        super().tear_down()
        if os.environ.get(LINES_REPORT):
            lines = [{**line, "voice": voice} for line, voice in zip(self._narration_log, self._voices)]
            Path(os.environ[LINES_REPORT]).write_text(json.dumps(lines), encoding="utf-8")
        if self._unchecked:
            narrate = f"Run explainer narrate {self.voice_dir.parent.name}, then render again."
            print(f"{unchecked_text(self._unchecked)}\n{narrate}", file=sys.stderr)
            sys.exit(1)
        if self._drafted:
            if self._drafted[1] > len(self._narration_log):
                print(past_the_end(*self._drafted, len(self._narration_log)), file=sys.stderr)
                sys.exit(1)
            return
        work = self.voice_dir.parent
        work.mkdir(parents=True, exist_ok=True)
        (work / "timeline.json").write_text(json.dumps(self._narration_log, indent=1))
        (work / "chapters.json").write_text(json.dumps(self._chapter_log, indent=1))

    @contextmanager
    def vo(self, text, pad=0.45):
        number = len(self._narration_log) + 1
        if self._drafted and number == self._drafted[0]:
            self._skipping = False
            self.next_section()
        voice = self._line_voice()
        self._voices.append(voice)
        path, duration = tts(text, voice, self.voice_dir)
        if path is None and not self._drafted and os.environ.get(FINAL_RENDER):
            self._unchecked.append((number, text))
            if not self._skipping:
                self._skipping = self._skip_started = True
                self.next_section()
        if path and not self._drafted:
            self.add_sound(path)
        words = (load_words(path) if path else None) or estimate_words(text, duration)
        start = self.renderer.time
        self._narration_log.append(timeline_entry(number, start, duration, text, path, words))
        yield Line(duration, self, start, words)
        if self.CHECK_LAYOUT and not self._skipping:
            self.check_layout(text)
        left = duration + pad - (self.renderer.time - start)
        if left > 0.05:
            self.wait(left)
        if self._drafted and number == self._drafted[1]:
            raise EndSceneEarlyException

    def ask(self, question, options, think=3.0):
        area = SAFE_AREAS[format_of(config.pixel_width, config.pixel_height)]
        width = min(config.frame_width - area["left"] - area["right"], 11)
        rows = []
        for letter, option in zip("ABCDEF", options, strict=False):
            label = Text(letter, font_size=36, weight="BOLD", disable_ligatures=True)
            rows.append(VGroup(label, wrapped_text(option, width - 0.8, 36)).arrange(RIGHT, buff=0.4, aligned_edge=UP))
        card = VGroup(wrapped_text(question, width, 48, weight="BOLD"), *rows).arrange(DOWN, buff=0.5, aligned_edge=LEFT)
        card.move_to([(area["left"] - area["right"]) / 2, (area["bottom"] - area["top"]) / 2, 0])
        with self.vo(question, pad=think):
            self.play(FadeIn(card[0]), run_time=0.6)
            self.play(LaggedStart(*[FadeIn(row, shift=0.2 * UP) for row in rows], lag_ratio=0.3), run_time=0.9)
            self.add(card)
        return card

    def clear_scene(self, run_time=0.8):
        mobs = list(self.mobjects)
        if mobs:
            self.play(*[FadeOut(m) for m in mobs], run_time=run_time)
        self.clear()

    def check_layout(self, line):
        reported = self.__dict__.setdefault("_layout_reported", set())
        fmt = format_of(config.pixel_width, config.pixel_height)
        area = SAFE_AREAS[fmt]
        right, top = config.frame_width / 2 - area["right"], config.frame_height / 2 - area["top"]
        left, bottom = area["left"] - config.frame_width / 2, area["bottom"] - config.frame_height / 2
        outside, small = [], []
        for item in self.mobjects:
            for mob in item.get_family():
                if not isinstance(mob, Text | MathTex | Tex | SingleStringMathTex) or id(mob) in reported:
                    continue
                if not any(m.has_points() and (m.get_fill_opacity() > 0 or m.get_stroke_opacity() > 0) for m in mob.get_family()):
                    continue
                label = repr(str(getattr(mob, "original_text", None) or getattr(mob, "tex_string", None) or type(mob).__name__)[:30])
                over = max(mob.get_right()[0] - right, left - mob.get_left()[0], mob.get_top()[1] - top, bottom - mob.get_bottom()[1])
                if over > 0.01:
                    outside.append(f"{label} by {over:.2f}")
                if mob.font_size < MIN_FONT_SIZE - 0.5:
                    small.append((mob.font_size, label))
                if over > 0.01 or mob.font_size < MIN_FONT_SIZE - 0.5:
                    reported.update(id(m) for m in mob.get_family())
        problems = []
        if outside:
            problems.append(
                f"outside the {fmt} safe area: {', '.join(outside[:3])}" + (f" (+{len(outside) - 3} more)" if len(outside) > 3 else "")
            )
        if small:
            size, label = min(small)
            problems.append(f"{len(small)} text(s) below font_size {MIN_FONT_SIZE} (smallest {size:.0f}: {label})")
        if problems:
            print(f"layout [{line[:45]!r}]: " + "; ".join(problems), file=sys.stderr)
