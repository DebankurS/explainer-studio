from manim import *

from explainer.manim_style import SERIF

config.pixel_width = 1600
config.pixel_height = 480
config.frame_width = 16
config.frame_height = 4.8
config.background_color = "#0b0b0f"


class Banner(Scene):
    def construct(self):
        title = Text("explainer-studio", font=SERIF, font_size=96, disable_ligatures=True)
        tagline = Text("narrated explainer videos, in your own voice", font=SERIF, font_size=34, color=GREY_B, disable_ligatures=True)
        steps = VGroup(
            Text("script", font=SERIF, font_size=30, color=YELLOW),
            MathTex(r"\rightarrow", color=GREY_C),
            Text("your voice", font=SERIF, font_size=30, color=TEAL_C),
            MathTex(r"\rightarrow", color=GREY_C),
            Text("any visual style", font=SERIF, font_size=30, color=RED_C),
        ).arrange(RIGHT, buff=0.3)
        VGroup(title, tagline, steps).arrange(DOWN, buff=0.35).move_to(RIGHT * 1.4)
        origin = LEFT * 6.1 + DOWN * 0.6
        q = Arrow(origin, origin + RIGHT * 1.9 + UP * 0.9, buff=0, color=YELLOW, stroke_width=6)
        k = Arrow(origin, origin + RIGHT * 1.3 + UP * 1.6, buff=0, color=TEAL_C, stroke_width=6)
        v = Arrow(origin, origin + RIGHT * 0.4 + UP * 1.9, buff=0, color=RED_C, stroke_width=6)
        axes = VGroup(Line(origin + LEFT * 0.4, origin + RIGHT * 2.1), Line(origin + DOWN * 0.4, origin + UP * 2.2)).set_stroke(GREY_D, 2)
        self.add(axes, v, k, q, title, tagline, steps)
