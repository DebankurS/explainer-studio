from manim import *

from explainer import NarratedScene


class SceneName(NarratedScene):
    def construct(self):
        self.intro()
        self.clear_scene()
        self.main_idea()
        self.clear_scene()
        self.outro()

    def intro(self):
        self.chapter("Intro")
        title = Text("TITLE", font_size=72, disable_ligatures=True)
        with self.vo("One sentence that sets up the question this video answers."):
            self.play(Write(title), run_time=2)

    def main_idea(self):
        self.chapter("Main idea")
        circle = Circle(radius=1.5, color=BLUE)
        with self.vo("Explain the core idea here, one short sentence per narration block."):
            self.play(Create(circle), run_time=2)

    def outro(self):
        self.chapter("Outro")
        summary = Text("The takeaway,\nin a few words.", font_size=44, disable_ligatures=True)
        with self.vo("End with the single thing you want the viewer to remember."):
            self.play(FadeIn(summary, shift=0.3 * UP), run_time=1.5)
