import numpy as np
from manim import *

from explainer import NarratedScene
from explainer.manim_style import SERIF

FONT = SERIF
Q_COL = YELLOW
K_COL = TEAL_C
V_COL = RED_C
E_COL = BLUE_C
OUT_COL = PURPLE_B
DARK = ManimColor("#141414")
WORDS = ["a", "fluffy", "blue", "creature", "roamed", "the", "forest"]

SCORES = np.array(
    [
        [1.0, 0.3, 0.2, -1.5, -1.0, -0.5, -1.0],
        [0.8, 1.0, 0.6, 3.4, -0.5, -0.8, 0.0],
        [-0.3, 0.6, 1.2, 3.5, -0.6, -0.5, -0.3],
        [0.5, 0.2, 0.9, 1.2, 2.8, 0.5, 0.3],
        [0.2, 1.1, -0.4, 0.6, 1.5, 1.6, 1.4],
        [1.3, -0.2, 0.4, 0.1, 0.8, 1.3, 1.1],
        [0.6, 0.9, 1.6, 0.4, 2.0, 0.7, 1.5],
    ]
)


def causal_softmax(scores):
    n = scores.shape[0]
    weights = np.zeros_like(scores)
    for j in range(n):
        col = scores[: j + 1, j]
        e = np.exp(col - col.max())
        weights[: j + 1, j] = e / e.sum()
    return weights


WEIGHTS = causal_softmax(SCORES)


def txt(s, size=30, color=WHITE):
    return Text(s, font=FONT, font_size=size, color=color, disable_ligatures=True)


def rand_vals(seed, n):
    rng = np.random.default_rng(seed)
    return np.tanh(rng.normal(size=n) * 1.3)


def emb_vals(i):
    return rand_vals(100 + i, 8)


def q_vals(i):
    return rand_vals(200 + i, 4)


def k_vals(i):
    return rand_vals(300 + i, 4)


def v_vals(i):
    return rand_vals(400 + i, 8)


def vec_mob(values, color, cell=0.2):
    cells = VGroup()
    for v in values:
        sq = Square(cell)
        sq.set_stroke(BLACK, 1)
        sq.set_fill(interpolate_color(DARK, ManimColor(color), 0.15 + 0.85 * min(1.0, abs(float(v)))), 1)
        cells.add(sq)
    cells.arrange(DOWN, buff=0)
    frame = SurroundingRectangle(cells, buff=0.04, corner_radius=0.05).set_stroke(color, 2)
    return VGroup(cells, frame)


def matrix_mob(rows, cols, cell=0.28, seed=0):
    rng = np.random.default_rng(seed)
    vals = rng.uniform(-1, 1, (rows, cols))
    cells = VGroup()
    for v in vals.flatten():
        sq = Square(cell).set_stroke(BLACK, 1)
        sq.set_fill(interpolate_color(DARK, BLUE_D if v > 0 else MAROON_D, 0.2 + 0.8 * abs(v)), 1)
        cells.add(sq)
    cells.arrange_in_grid(rows, cols, buff=0)
    return VGroup(cells, brackets(cells))


def brackets(mob, color=GREY_B, buff=0.08, w=0.12):
    l = mob.get_left()[0] - buff
    r = mob.get_right()[0] + buff
    t = mob.get_top()[1] + buff
    b = mob.get_bottom()[1] - buff
    lb = VMobject().set_points_as_corners([[l + w, t, 0], [l, t, 0], [l, b, 0], [l + w, b, 0]])
    rb = VMobject().set_points_as_corners([[r - w, t, 0], [r, t, 0], [r, b, 0], [r - w, b, 0]])
    return VGroup(lb, rb).set_stroke(color, 2)


def bubble(text, anchor, direction=UP, color=WHITE, size=24, buff=0.45, shift=ORIGIN):
    t = txt(text, size)
    box = RoundedRectangle(width=t.width + 0.5, height=t.height + 0.4, corner_radius=0.15)
    box.set_stroke(color, 2).set_fill(BLACK, 0.9)
    t.move_to(box)
    body = VGroup(box, t).next_to(anchor, direction, buff=buff).shift(shift)
    tail = Line(anchor.get_edge_center(direction), box.get_edge_center(-direction)).set_stroke(color, 2)
    return VGroup(tail, body)


def token_row(y=2.7, size=30, gap=0.45):
    full = Text(" ".join(WORDS), font=FONT, font_size=size, disable_ligatures=True).move_to([0, y, 0])
    words = VGroup()
    step = 1 if len(full) == len(" ".join(WORDS)) else 0
    k = 0
    for w in WORDS:
        words.add(VGroup(*full[k : k + len(w)]))
        k += len(w) + step
    boxes = VGroup()
    for word in words:
        box = RoundedRectangle(width=max(word.width + 0.35, 0.9), height=0.7, corner_radius=0.1)
        box.set_stroke(GREY_B, 1.5).set_fill(GREY_E, 0.5)
        boxes.add(box)
    boxes.arrange(RIGHT, buff=gap).move_to([0, y, 0])
    xs = [b.get_x() for b in boxes]
    for word, x in zip(words, xs):
        word.set_x(x)
    return xs, words, boxes


def down_arrow(a, b, color=GREY_B):
    return Arrow(a.get_bottom(), b.get_top(), buff=0.1, stroke_width=3, color=color, max_tip_length_to_length_ratio=0.18)


class AttentionExplained(NarratedScene):
    def construct(self):
        self.ch_title()
        self.ch_embeddings()
        self.ch_query()
        self.ch_key()
        self.ch_dot()
        self.ch_grid()
        self.ch_values()
        self.ch_formula()
        self.ch_bigger_picture()

    def ch_title(self):
        self.chapter("What attention does")
        title = txt("Attention", 84)
        sub = VGroup(
            txt("queries", 40, Q_COL), txt("·", 40, GREY), txt("keys", 40, K_COL), txt("·", 40, GREY), txt("values", 40, V_COL)
        ).arrange(RIGHT, buff=0.3)
        group = VGroup(title, sub).arrange(DOWN, buff=0.6)
        with self.vo(
            "How does a transformer actually make sense of language? A huge part of the answer is a mechanism called attention. "
            "In this video, we'll build it up piece by piece, and see exactly how queries, keys, and values work together."
        ):
            self.play(Write(title), run_time=2.2)
            self.play(LaggedStart(*[FadeIn(s, shift=0.3 * UP) for s in sub], lag_ratio=0.3), run_time=2.5)
        self.play(FadeOut(group))

    def ch_embeddings(self):
        self.chapter("Words become vectors")
        xs, words, boxes = token_row()
        emb = VGroup(*[vec_mob(emb_vals(i), E_COL).move_to([x, 0.2, 0]) for i, x in enumerate(xs)])
        arrows = VGroup(*[down_arrow(b, e) for b, e in zip(boxes, emb)])

        with self.vo(
            "A transformer begins by breaking text into small pieces called tokens. To keep things simple, let's say each word is one token. "
            "Every token is then turned into a long list of numbers, called an embedding."
        ):
            self.play(
                LaggedStart(*[AnimationGroup(FadeIn(b), FadeIn(w, shift=0.2 * DOWN)) for b, w in zip(boxes, words)], lag_ratio=0.15),
                run_time=2.5,
            )
            self.wait(1.5)
            self.play(
                LaggedStart(*[AnimationGroup(GrowArrow(a), FadeIn(e, shift=0.3 * DOWN)) for a, e in zip(arrows, emb)], lag_ratio=0.12),
                run_time=2.5,
            )

        brace = Brace(emb[0], LEFT, buff=0.08)
        dims = txt("12,288\nnumbers", 18, GREY_A).next_to(brace, LEFT, buff=0.08)
        note = txt("(we'll draw just 8)", 20, GREY_B).move_to([0, -1.3, 0])
        with self.vo(
            "You can think of each embedding as a vector: an arrow pointing in some direction, in a very high dimensional space. "
            "In GPT-3, that's over twelve thousand dimensions. As the model trains, directions in this space come to encode meaning."
        ):
            self.play(GrowFromCenter(brace), FadeIn(dims), run_time=1.2)
            self.play(FadeIn(note), run_time=1)
            self.play(LaggedStart(*[Indicate(e.copy().set_fill(opacity=0), scale_factor=1.08) for e in emb], lag_ratio=0.1), run_time=2)

        others = VGroup(*[VGroup(boxes[i], words[i], arrows[i], emb[i]) for i in range(7) if i != 3], brace, dims, note)
        others.save_state()
        question = txt("?", 60, GREY_A).next_to(emb[3], RIGHT, buff=0.25)
        with self.vo(
            "But at first, each vector only knows about its own word, in isolation. "
            "The embedding for creature has no idea that this particular creature is fluffy, or blue."
        ):
            self.play(others.animate.fade(0.75), boxes[3].animate.set_stroke(E_COL, 3), run_time=1.2)
            self.play(Write(question), run_time=1)

        arc_kw = dict(angle=-TAU / 5, stroke_width=4, tip_length=0.2)
        a1 = CurvedArrow(boxes[1].get_top() + 0.05 * UP, boxes[3].get_top() + 0.05 * UP + 0.15 * LEFT, color=BLUE_B, **arc_kw)
        a2 = CurvedArrow(boxes[2].get_top() + 0.05 * UP, boxes[3].get_top() + 0.05 * UP + 0.1 * RIGHT, color=BLUE_B, **arc_kw)
        with self.vo(
            "The job of attention is to let these vectors talk to each other, so that context flows from one word into another. "
            "Here, we'd like the adjectives, fluffy and blue, to update the meaning of creature."
        ):
            self.play(Restore(others), FadeOut(question), run_time=1)
            self.play(boxes[1].animate.set_stroke(BLUE_B, 3), boxes[2].animate.set_stroke(BLUE_B, 3), run_time=0.8)
            self.play(Create(a1), Create(a2), run_time=1.5)
            for _ in range(2):
                self.play(
                    ShowPassingFlash(a1.copy().set_stroke(YELLOW, 7), time_width=0.4),
                    ShowPassingFlash(a2.copy().set_stroke(YELLOW, 7), time_width=0.4),
                    run_time=1.2,
                )

        with self.vo("But how does creature know which words are worth listening to? That's where queries and keys come in."):
            self.play(FadeOut(a1), FadeOut(a2), run_time=1)

        self.creature = VGroup(boxes[3], words[3])
        self.creature_emb = emb[3]
        rest = [m for m in self.mobjects if m not in (boxes[3], words[3], emb[3])]
        self.play(*[FadeOut(m) for m in rest], run_time=0.8)

    def ch_query(self):
        self.chapter("Queries")
        emb = self.creature_emb
        word = self.creature
        mat = matrix_mob(4, 8, cell=0.28, seed=7).move_to([-2.4, -0.3, 0])
        wq = MathTex("W_Q", color=Q_COL, font_size=48).next_to(mat, UP, buff=0.3)
        eq = MathTex("=", font_size=48).move_to([0.55, -0.3, 0])
        q = vec_mob(q_vals(3), Q_COL, cell=0.28).move_to([1.5, -0.3, 0])
        qlab = MathTex(r"\vec{q}", color=Q_COL, font_size=48).next_to(q, UP, buff=0.3)
        qword = txt("query", 24, Q_COL).next_to(q, DOWN, buff=0.3)
        mat_word = txt("query matrix", 22, GREY_A).next_to(mat, DOWN, buff=0.3)

        with self.vo(
            "Each token's embedding gets multiplied by a matrix, called the query matrix, W Q. "
            "Its entries aren't designed by hand. They're learned during training. "
            "The result is a new, much smaller vector, called the query."
        ):
            self.play(emb.animate.move_to([-0.45, -0.3, 0]), word.animate.move_to([-0.45, 1.35, 0]).scale(0.85), run_time=1.5)
            self.play(FadeIn(mat, shift=0.3 * RIGHT), Write(wq), FadeIn(mat_word), run_time=1.5)
            self.play(Write(eq), Create(q[1]), run_time=0.8)
            rows = mat[0]
            for r in range(4):
                row = VGroup(*rows[r * 8 : (r + 1) * 8])
                hl = SurroundingRectangle(row, buff=0.02).set_stroke(Q_COL, 3)
                col_hl = SurroundingRectangle(emb, buff=0.02).set_stroke(Q_COL, 3)
                self.play(Create(hl), Create(col_hl), run_time=0.35)
                self.play(FadeIn(q[0][r], scale=1.4), FadeOut(hl), FadeOut(col_hl), run_time=0.45)
            self.play(Write(qlab), FadeIn(qword), run_time=0.8)

        ask = bubble("Are there any adjectives\nin front of me?", q, RIGHT, Q_COL, size=24)
        with self.vo(
            "Conceptually, you can think of the query as the token asking a question. "
            "For creature, imagine it asking: hey, are there any adjectives sitting in front of me?"
        ):
            self.wait(1.5)
            self.play(Create(ask[0]), FadeIn(ask[1], shift=0.2 * RIGHT), run_time=1.2)

        self.clear_scene()

        xs, words, boxes = token_row()
        qs = VGroup(*[vec_mob(q_vals(i), Q_COL, cell=0.22).move_to([x - 0.3, 0.9, 0]) for i, x in enumerate(xs)])
        q_arrows = VGroup(*[down_arrow(b, qv, GREY_B) for b, qv in zip(boxes, qs)])
        wq_small = MathTex("W_Q", color=Q_COL, font_size=28).next_to(q_arrows[0], LEFT, buff=0.08)
        with self.vo("Every token in the sentence produces its own query in exactly the same way, using the same matrix."):
            self.play(LaggedStart(*[AnimationGroup(FadeIn(b), FadeIn(w)) for b, w in zip(boxes, words)], lag_ratio=0.08), run_time=1.3)
            self.play(
                LaggedStart(*[AnimationGroup(GrowArrow(a), FadeIn(qv, shift=0.2 * DOWN)) for a, qv in zip(q_arrows, qs)], lag_ratio=0.1),
                FadeIn(wq_small),
                run_time=2,
            )
        self.row = dict(xs=xs, words=words, boxes=boxes, qs=qs, q_arrows=q_arrows)

    def ch_key(self):
        self.chapter("Keys")
        xs, boxes, qs = self.row["xs"], self.row["boxes"], self.row["qs"]
        ks = VGroup(*[vec_mob(k_vals(i), K_COL, cell=0.22).move_to([x + 0.3, 0.9, 0]) for i, x in enumerate(xs)])
        k_arrows = VGroup(*[down_arrow(b, kv, GREY_B) for b, kv in zip(boxes, ks)])
        wk_small = MathTex("W_K", color=K_COL, font_size=28).next_to(k_arrows[-1], RIGHT, buff=0.08)
        q_tag = MathTex(r"\vec{q}", color=Q_COL, font_size=30).next_to(qs[0], DOWN, buff=0.15)
        k_tag = MathTex(r"\vec{k}", color=K_COL, font_size=30).next_to(ks[0], DOWN, buff=0.15)

        with self.vo("A second matrix, the key matrix, W K, turns each embedding into another small vector, called a key."):
            self.play(
                LaggedStart(*[AnimationGroup(GrowArrow(a), FadeIn(kv, shift=0.2 * DOWN)) for a, kv in zip(k_arrows, ks)], lag_ratio=0.1),
                FadeIn(wk_small),
                run_time=2.2,
            )
            self.play(FadeIn(q_tag), FadeIn(k_tag), run_time=0.8)

        ask = bubble("Any adjectives\nin front of me?", qs[3], DOWN, Q_COL, size=22, buff=0.6, shift=RIGHT * 1.4)
        answer = bubble("I'm an adjective!", ks[1], DOWN, K_COL, size=22, buff=1.9, shift=LEFT * 0.5)
        answer2 = bubble("Me too!", ks[2], DOWN, K_COL, size=22, buff=1.9, shift=RIGHT * 0.1)
        with self.vo(
            "If the query is a question, the key is like a label, or an advertisement. "
            "It says: here's what I am, in case anyone is looking for me. "
            "So while creature's query asks for adjectives, the keys of fluffy and blue might announce: I'm an adjective!"
        ):
            self.wait(3.5)
            self.play(Create(ask[0]), FadeIn(ask[1]), run_time=1)
            self.wait(1.5)
            self.play(Create(answer[0]), FadeIn(answer[1]), run_time=1)
            self.play(Create(answer2[0]), FadeIn(answer2[1]), run_time=0.8)

        link1 = ArcBetweenPoints(ks[1].get_top(), qs[3].get_top(), angle=-PI / 3).set_stroke(YELLOW, 4)
        link2 = ArcBetweenPoints(ks[2].get_top(), qs[3].get_top(), angle=-PI / 3).set_stroke(YELLOW, 4)
        with self.vo(
            "A query and a key are a good match when they point in similar directions. And the way to measure that, is with the dot product."
        ):
            self.play(Create(link1), Create(link2), run_time=1.5)
            self.play(Indicate(qs[3], color=Q_COL), Indicate(ks[1], color=K_COL), Indicate(ks[2], color=K_COL), run_time=1.5)
        self.clear_scene()

    def ch_dot(self):
        self.chapter("The dot product")
        plane = NumberPlane(
            x_range=[-3, 3, 1],
            y_range=[-3, 3, 1],
            x_length=5.8,
            y_length=5.8,
            background_line_style={"stroke_color": BLUE_E, "stroke_width": 1, "stroke_opacity": 0.6},
        ).move_to(LEFT * 3.4 + DOWN * 0.2)
        origin = plane.c2p(0, 0)
        q_ang = 25 * DEGREES
        q_len, k_len = 2.4, 2.0
        theta = ValueTracker(40 * DEGREES)

        def k_tip():
            return plane.c2p(k_len * np.cos(theta.get_value()), k_len * np.sin(theta.get_value()))

        q_arrow = Arrow(origin, plane.c2p(q_len * np.cos(q_ang), q_len * np.sin(q_ang)), buff=0, color=Q_COL, stroke_width=6)
        q_label = MathTex(r"\vec{q}", color=Q_COL).next_to(q_arrow.get_end(), RIGHT, buff=0.1)
        k_arrow = always_redraw(lambda: Arrow(origin, k_tip(), buff=0, color=K_COL, stroke_width=6))
        k_label = always_redraw(lambda: MathTex(r"\vec{k}", color=K_COL).move_to(origin + (k_tip() - origin) * 1.22))

        def dot_value():
            return q_len * k_len * np.cos(theta.get_value() - q_ang)

        lhs = MathTex(r"\vec{q}", r"\cdot", r"\vec{k}", "=", font_size=56)
        lhs[0].set_color(Q_COL)
        lhs[2].set_color(K_COL)
        num = DecimalNumber(dot_value(), num_decimal_places=2, include_sign=True, font_size=56)
        readout = VGroup(lhs, num).arrange(RIGHT, buff=0.2).move_to([3.3, 2.6, 0])
        num.add_updater(lambda m: m.set_value(dot_value()))

        line = NumberLine(x_range=[-5, 5, 1], length=5.2, include_ticks=True, tick_size=0.06).move_to([3.3, 1.5, 0])
        zero = MathTex("0", font_size=24).next_to(line.n2p(0), DOWN, buff=0.15)
        marker = always_redraw(
            lambda: Triangle(fill_opacity=1, color=YELLOW).scale(0.1).rotate(PI).next_to(line.n2p(dot_value()), UP, buff=0.02)
        )

        formula = MathTex(r"\vec{q}\cdot\vec{k} = q_1k_1 + q_2k_2 + \cdots", font_size=36).move_to([3.3, -3.1, 0])
        s1 = txt("aligned  →  large and positive", 26).move_to([3.3, 0.3, 0])
        s2 = txt("perpendicular  →  zero", 26).move_to([3.3, -0.55, 0])
        s3 = txt("opposite  →  negative", 26).move_to([3.3, -1.4, 0])

        with self.vo(
            "Picture a query and a key as two arrows. The dot product multiplies their matching components and adds them all up. "
            "Geometrically, it measures how much the two arrows point in the same direction. "
            "When they're aligned, it's large and positive."
        ):
            self.play(Create(plane), run_time=1.2)
            self.play(GrowArrow(q_arrow), FadeIn(q_label), run_time=0.8)
            self.add(k_arrow, k_label)
            self.play(FadeIn(readout), Create(line), FadeIn(zero), FadeIn(marker), run_time=1)
            self.play(Write(formula), run_time=1.5)
            self.wait(2.5)
            self.play(theta.animate.set_value(q_ang + 5 * DEGREES), run_time=1.5)
            self.play(FadeIn(s1, shift=0.2 * UP), run_time=0.8)

        with self.vo("When they're perpendicular, the dot product is zero."):
            self.play(theta.animate.set_value(q_ang + PI / 2), run_time=2)
            self.play(FadeIn(s2, shift=0.2 * UP), run_time=0.6)

        with self.vo("And when they point in opposite directions, it's negative."):
            self.play(theta.animate.set_value(q_ang + PI), run_time=2)
            self.play(FadeIn(s3, shift=0.2 * UP), run_time=0.6)

        with self.vo(
            "So during training, the model tunes W Q and W K so that, for example, the query of a noun lines up with the keys of the adjectives describing it. "
            "A big dot product means: this key is relevant to this query."
        ):
            self.play(theta.animate.set_value(q_ang + 12 * DEGREES), run_time=2.5)
            self.play(Indicate(readout, color=YELLOW), run_time=1.2)

        num.clear_updaters()
        self.clear_scene()

    def ch_grid(self):
        self.chapter("Scores and softmax")
        n = len(WORDS)
        cw, chh = 1.0, 0.78
        cx, cy = 2.5, -1.05
        left = cx - n * cw / 2
        top = cy + n * chh / 2

        def cell_center(i, j):
            return np.array([left + (j + 0.5) * cw, top - (i + 0.5) * chh, 0])

        grid = VGroup()
        for j in range(n + 1):
            grid.add(Line([left + j * cw, top, 0], [left + j * cw, top - n * chh, 0]))
        for i in range(n + 1):
            grid.add(Line([left, top - i * chh, 0], [left + n * cw, top - i * chh, 0]))
        grid.set_stroke(GREY_D, 1)

        col_heads = VGroup()
        for j, w in enumerate(WORDS):
            icon = vec_mob(q_vals(j), Q_COL, cell=0.11).move_to(cell_center(0, j) + UP * (chh / 2 + 0.4))
            label = txt(w, 19).next_to(icon, UP, buff=0.12 + 0.3 * (j % 2))
            col_heads.add(VGroup(icon, label))
        row_heads = VGroup()
        for i, w in enumerate(WORDS):
            icon = vec_mob(k_vals(i), K_COL, cell=0.11).move_to(cell_center(i, 0) + LEFT * (cw / 2 + 0.3))
            label = txt(w, 20).next_to(icon, LEFT, buff=0.15)
            row_heads.add(VGroup(icon, label))
        q_title = txt("queries", 24, Q_COL).next_to(col_heads, UP, buff=0.2)
        k_title = txt("keys", 24, K_COL).next_to(row_heads, UP, buff=0.35).align_to(row_heads, RIGHT)

        def raw_radius(s):
            return 0.05 + 0.29 * np.clip((s + 2) / 5.5, 0, 1)

        circles = [[None] * n for _ in range(n)]
        for i in range(n):
            for j in range(n):
                c = Circle(radius=raw_radius(SCORES[i, j])).set_stroke(WHITE, 1).set_fill(GREY_B, 0.85)
                c.move_to(cell_center(i, j))
                circles[i][j] = c
        all_circles = VGroup(*[circles[i][j] for j in range(n) for i in range(n)])

        with self.vo(
            "Now, let's compute the dot product between every key and every query. "
            "We can lay them out in a grid, with the keys down the side, and the queries along the top. "
            "Each circle shows how strongly a key matches a query. Bigger means a better match."
        ):
            self.play(Create(grid), run_time=1)
            self.play(
                LaggedStart(*[FadeIn(h, shift=0.2 * DOWN) for h in col_heads], lag_ratio=0.08),
                LaggedStart(*[FadeIn(h, shift=0.2 * RIGHT) for h in row_heads], lag_ratio=0.08),
                FadeIn(q_title),
                FadeIn(k_title),
                run_time=2,
            )
            self.wait(1.5)
            self.play(LaggedStart(*[GrowFromCenter(c) for c in all_circles], lag_ratio=0.02), run_time=3)

        col_box = Rectangle(width=cw, height=n * chh + 0.85).set_stroke(Q_COL, 3)
        col_box.move_to([cell_center(0, 3)[0], top - n * chh / 2 + 0.425, 0])
        with self.vo(
            "Look at the column for creature. The keys for fluffy and blue give it big scores. "
            "In the jargon, we say that fluffy and blue attend to creature."
        ):
            self.play(Create(col_box), run_time=1)
            self.wait(1.5)
            self.play(
                circles[1][3].animate.set_fill(YELLOW, 1),
                circles[2][3].animate.set_fill(YELLOW, 1),
                row_heads[1].animate.set_color(YELLOW),
                row_heads[2].animate.set_color(YELLOW),
                run_time=1,
            )

        panel_x = -4.85
        scale_eq = MathTex(r"\frac{\vec{q}\cdot\vec{k}}{\sqrt{d_k}}", font_size=48).move_to([panel_x, 1.8, 0])
        scale_note = txt("keeps the numbers\nin a stable range", 20, GREY_A).next_to(scale_eq, DOWN, buff=0.3)
        with self.vo(
            "One small detail: these scores are divided by the square root of the key dimension. "
            "That just keeps the numbers in a numerically stable range."
        ):
            self.play(Write(scale_eq), run_time=1.5)
            self.play(FadeIn(scale_note), run_time=0.8)

        masked = [(i, j) for i in range(n) for j in range(n) if i > j]
        shades = VGroup()
        infs = VGroup()
        for i, j in masked:
            shade = Rectangle(width=cw, height=chh).set_stroke(width=0).set_fill(GREY_E, 0.85).move_to(cell_center(i, j))
            shades.add(shade)
            infs.add(MathTex(r"-\infty", font_size=22, color=GREY_B).move_to(cell_center(i, j)))
        mask_note = txt("later words can't\ninfluence earlier ones", 20, GREY_A).move_to([panel_x, -0.6, 0])
        with self.vo(
            "In models like GPT, which learn by predicting the next word, later words aren't allowed to influence earlier ones. "
            "Otherwise, they could peek at the answer. "
            "So every entry below the diagonal is masked out, by setting it to negative infinity."
        ):
            self.wait(3)
            self.play(
                LaggedStart(*[FadeOut(circles[i][j]) for i, j in masked], lag_ratio=0.03),
                LaggedStart(*[FadeIn(s) for s in shades], lag_ratio=0.03),
                run_time=2,
            )
            self.play(LaggedStart(*[FadeIn(t) for t in infs], lag_ratio=0.03), FadeIn(mask_note), run_time=1.5)

        soft_eq = MathTex(r"\text{softmax}(x)_i = \frac{e^{x_i}}{\sum_j e^{x_j}}", font_size=38).move_to([panel_x, 1.8, 0])
        new_circles = []
        anims = []
        for i in range(n):
            for j in range(n):
                if i > j:
                    continue
                w = WEIGHTS[i, j]
                nc = Circle(radius=max(0.03, 0.36 * np.sqrt(w))).set_stroke(WHITE, 1)
                nc.set_fill(YELLOW if (j == 3 and i in (1, 2)) else WHITE, 0.95).move_to(cell_center(i, j))
                anims.append(Transform(circles[i][j], nc))
                new_circles.append(nc)
        pattern_title = txt("the attention pattern", 26, YELLOW).next_to(q_title, LEFT, buff=0.8)
        with self.vo(
            "Then each column goes through a softmax. "
            "This turns the scores into positive weights, that add up to one. "
            "The resulting grid of weights is called the attention pattern."
        ):
            self.play(FadeOut(scale_eq), FadeOut(scale_note), FadeOut(mask_note), Write(soft_eq), run_time=1.5)
            self.play(*anims, run_time=2)
            self.play(FadeIn(pattern_title, shift=0.2 * DOWN), run_time=1)

        listing = VGroup()
        for i in range(4):
            row = VGroup(
                txt(WORDS[i], 22, YELLOW if i in (1, 2) else WHITE),
                MathTex(f"{WEIGHTS[i, 3]:.2f}", font_size=34, color=YELLOW if i in (1, 2) else WHITE),
            )
            row[1].next_to(row[0], RIGHT, buff=0.4)
            row[1].align_to([panel_x + 1.0, 0, 0], LEFT)
            row[0].align_to([panel_x - 1.4, 0, 0], LEFT)
            listing.add(row)
        listing.arrange(DOWN, buff=0.22, aligned_edge=LEFT).move_to([panel_x, -0.5, 0])
        total = MathTex(r"\text{total} = 1.00", font_size=34).next_to(listing, DOWN, buff=0.35)
        list_title = txt("creature's column", 22, Q_COL).next_to(listing, UP, buff=0.3)
        with self.vo(
            "For creature, almost all of the weight lands on fluffy and blue. These are the words whose information should flow into creature."
        ):
            self.play(FadeIn(list_title), LaggedStart(*[FadeIn(r, shift=0.2 * RIGHT) for r in listing], lag_ratio=0.2), run_time=2)
            self.play(Write(total), run_time=1)
        self.clear_scene()

    def ch_values(self):
        self.chapter("Values")
        idx = [0, 1, 2, 3]
        xs = [-4.5, -1.5, 1.5, 4.5]
        weights = [WEIGHTS[i, 3] for i in idx]
        boxes = VGroup()
        words = VGroup()
        for i, x in zip(idx, xs):
            w = txt(WORDS[i], 28)
            b = RoundedRectangle(width=max(w.width + 0.35, 0.9), height=0.65, corner_radius=0.1)
            b.set_stroke(GREY_B, 1.5).set_fill(GREY_E, 0.5).move_to([x, 3.2, 0])
            w.move_to(b)
            boxes.add(b)
            words.add(w)
        vals = VGroup(*[vec_mob(v_vals(i), V_COL, cell=0.2).move_to([x, 1.0, 0]) for i, x in zip(idx, xs)])
        arrows = VGroup(*[down_arrow(b, v) for b, v in zip(boxes, vals)])
        wv_labels = VGroup(*[MathTex("W_V", color=V_COL, font_size=28).next_to(a, RIGHT, buff=0.1) for a in arrows])
        v_tags = VGroup(
            *[
                MathTex(rf"\vec{{v}}_{{\text{{{WORDS[i]}}}}}", color=V_COL, font_size=30).next_to(v, LEFT, buff=0.15)
                for i, v in zip(idx, vals)
            ]
        )

        with self.vo(
            "So now we know how much each word should pay attention to every other word. "
            "But what information actually moves? That's the job of the third matrix: the value matrix, W V."
        ):
            self.play(LaggedStart(*[AnimationGroup(FadeIn(b), FadeIn(w)) for b, w in zip(boxes, words)], lag_ratio=0.15), run_time=1.5)
            self.wait(2.5)
            self.play(
                LaggedStart(*[GrowArrow(a) for a in arrows], lag_ratio=0.1),
                LaggedStart(*[Write(l) for l in wv_labels], lag_ratio=0.1),
                run_time=1.5,
            )

        with self.vo(
            "Each embedding is multiplied by W V to produce a value vector. "
            "If the key says, here's what I am, the value says: if I turn out to be relevant to you, here's what you should add to yourself."
        ):
            self.play(LaggedStart(*[FadeIn(v, shift=0.3 * DOWN) for v in vals], lag_ratio=0.15), run_time=2)
            self.play(FadeIn(v_tags), run_time=1)

        w_labels = VGroup(
            *[
                MathTex(rf"\times\,{w:.2f}", font_size=36, color=YELLOW if i in (1, 2) else GREY_B).next_to(v, DOWN, buff=0.3)
                for i, w, v in zip(idx, weights, vals)
            ]
        )
        scaled = VGroup(*[vec_mob(w * v_vals(i), V_COL, cell=0.2).move_to(v) for i, w, v in zip(idx, weights, vals)])
        delta_vals = sum(w * v_vals(i) for i, w in zip(idx, weights))
        delta = vec_mob(delta_vals, V_COL, cell=0.2).move_to([1.2, -2.3, 0])
        delta_eq = MathTex(r"\Delta\vec{E}", "=", r"\sum_i w_i\,\vec{v}_i", font_size=44).next_to(delta, LEFT, buff=0.5)
        delta_eq[0].set_color(V_COL)
        with self.vo(
            "To update creature, we take each value vector, scale it by its attention weight from creature's column, and add them all up. "
            "Fluffy and blue contribute a lot. The other words barely contribute anything."
        ):
            self.play(LaggedStart(*[FadeIn(l, shift=0.2 * UP) for l in w_labels], lag_ratio=0.15), run_time=1.5)
            self.play(*[Transform(v, s) for v, s in zip(vals, scaled)], run_time=1.5)
            self.wait(1)
            copies = [v.copy() for v in vals]
            self.play(*[ReplacementTransform(c, delta) for c in copies], run_time=2)
            self.play(Write(delta_eq), run_time=1.2)

        self.clear_scene()

        e_vals = emb_vals(3)
        new_vals = np.tanh(e_vals + 1.6 * delta_vals)
        e_vec = vec_mob(e_vals, E_COL, cell=0.24)
        d_vec = vec_mob(delta_vals, V_COL, cell=0.24)
        n_vec = vec_mob(new_vals, OUT_COL, cell=0.24)
        plus = MathTex("+", font_size=52)
        equals = MathTex("=", font_size=52)
        VGroup(e_vec, plus, d_vec, equals, n_vec).arrange(RIGHT, buff=0.35).move_to([-3.6, 0.3, 0])
        e_lab = txt("creature", 22, E_COL).next_to(e_vec, DOWN, buff=0.3)
        d_lab = MathTex(r"\Delta\vec{E}", color=V_COL, font_size=36).next_to(d_vec, DOWN, buff=0.3)
        n_lab = txt("fluffy blue\ncreature", 22, OUT_COL).next_to(n_vec, DOWN, buff=0.3)

        with self.vo("That sum is a change, delta E, which gets added to the original embedding of creature."):
            self.play(FadeIn(e_vec), FadeIn(e_lab), run_time=1)
            self.play(Write(plus), FadeIn(d_vec, shift=0.3 * LEFT), FadeIn(d_lab), run_time=1.2)
            self.play(Write(equals), TransformFromCopy(VGroup(e_vec, d_vec), n_vec), run_time=1.5)
            self.play(FadeIn(n_lab), run_time=0.6)

        plane = NumberPlane(
            x_range=[-1, 4, 1],
            y_range=[-1, 4, 1],
            x_length=5,
            y_length=5,
            background_line_style={"stroke_color": BLUE_E, "stroke_width": 1, "stroke_opacity": 0.5},
        ).move_to([3.7, 0.1, 0])
        o = plane.c2p(0, 0)
        e_tip = plane.c2p(2.8, 0.7)
        n_tip = plane.c2p(2.0, 2.9)
        e_arrow = Arrow(o, e_tip, buff=0, color=E_COL, stroke_width=6)
        d_arrow = Arrow(e_tip, n_tip, buff=0, color=V_COL, stroke_width=6)
        n_arrow = Arrow(o, n_tip, buff=0, color=OUT_COL, stroke_width=6)
        e_t = txt("creature", 22, E_COL).next_to(e_tip, DOWN, buff=0.15)
        d_t = MathTex(r"\Delta\vec{E}", color=V_COL, font_size=34).next_to(d_arrow.get_center(), RIGHT, buff=0.15)
        n_t = txt("fluffy blue creature", 22, OUT_COL).next_to(n_tip, UP, buff=0.15)
        with self.vo(
            "In the embedding space, it's as if the vector for creature gets nudged in a direction that encodes something more specific: a fluffy, blue creature. "
            "And this happens for every token at the same time. Each one is updated using the values of the tokens it attends to."
        ):
            self.play(Create(plane), run_time=1)
            self.play(GrowArrow(e_arrow), FadeIn(e_t), run_time=1)
            self.play(GrowArrow(d_arrow), FadeIn(d_t), run_time=1)
            self.play(GrowArrow(n_arrow), FadeIn(n_t), run_time=1.2)
        self.clear_scene()

    def ch_formula(self):
        self.chapter("The formula")
        f = MathTex(
            r"\text{Attention}(",
            "Q",
            ",",
            "K",
            ",",
            "V",
            ")",
            "=",
            r"\text{softmax}",
            r"\!\left(\frac{",
            "Q",
            "K",
            "^{T}",
            r"}{\sqrt{d_k}}",
            r"\right)",
            "V",
            font_size=60,
        ).move_to(UP * 0.6)
        for i in (1, 10):
            f[i].set_color(Q_COL)
        for i in (3, 11):
            f[i].set_color(K_COL)
        for i in (5, 15):
            f[i].set_color(V_COL)

        with self.vo("Pack all the queries, keys, and values into matrices, and you get the famous attention formula."):
            self.play(Write(f), run_time=3)

        notes = [
            (VGroup(f[10], f[11], f[12]), UP, "every query dotted\nwith every key"),
            (f[13], DOWN, "keeps the scale stable"),
            (f[8], DOWN, "scores become weights\nthat sum to one"),
            (f[15], DOWN, "mix the values\nusing those weights"),
        ]
        lines = [
            "Q K transpose is the grid of dot products, between every query and every key.",
            "Dividing by root d k keeps the scale stable.",
            "Softmax turns the scores of each query into weights that sum to one.",
            "And multiplying by V mixes the value vectors according to those weights.",
        ]
        prev = None
        for (target, direction, label), line in zip(notes, lines):
            brace = Brace(target, direction, buff=0.12)
            if direction is DOWN:
                brace.next_to(f, DOWN, buff=0.12).set_x(target.get_x())
            lab = txt(label, 22, GREY_A).next_to(brace, direction, buff=0.12)
            group = VGroup(brace, lab)
            with self.vo(line, pad=0.25):
                anims = [GrowFromCenter(brace), FadeIn(lab)]
                if prev is not None:
                    anims.append(FadeOut(prev))
                self.play(*anims, run_time=1)
            prev = group
        self.play(FadeOut(prev), f.animate.scale(0.65).to_edge(UP, buff=0.4), run_time=1.2)

        specs = [
            ("Q", "Query", Q_COL, "what a token is\nlooking for", "the search you type"),
            ("K", "Key", K_COL, "what a token offers,\nso it can be found", "the titles on the spines"),
            ("V", "Value", V_COL, "what it hands over\nonce it's found", "what's inside the books"),
        ]
        cards = VGroup()
        analogies = VGroup()
        for letter, name, col, desc, analogy in specs:
            card = RoundedRectangle(width=3.8, height=3.4, corner_radius=0.2).set_stroke(col, 2).set_fill(col, 0.06)
            head = VGroup(MathTex(letter, color=col, font_size=64), txt(name, 30, col)).arrange(RIGHT, buff=0.3)
            head.move_to(card.get_top() + DOWN * 0.65)
            d = txt(desc, 24).next_to(head, DOWN, buff=0.35)
            a = txt(analogy, 20, GREY_A).move_to(card.get_bottom() + UP * 0.45)
            cards.add(VGroup(card, head, d))
            analogies.add(a)
        cards.arrange(RIGHT, buff=0.4).move_to(DOWN * 0.9)
        for c, a in zip(cards, analogies):
            a.move_to(c[0].get_bottom() + UP * 0.45)
        sep = VGroup(
            *[
                DashedLine(c[0].get_left() + RIGHT * 0.3, c[0].get_right() + LEFT * 0.3, dash_length=0.08)
                .set_stroke(GREY_D, 1)
                .move_to(c[0].get_bottom() + UP * 0.9)
                for c in cards
            ]
        )

        with self.vo(
            "If you remember one thing, make it this. The query is what a token is looking for. "
            "The key is what a token offers, so that it can be found. "
            "And the value is what it actually hands over, once it's found."
        ):
            for c in cards:
                self.play(FadeIn(c, shift=0.3 * UP), run_time=0.9)
                self.wait(1.4)

        with self.vo(
            "It's a bit like searching a library. Your query is what you type into the search bar. "
            "The keys are the titles on the spines. And the values are what's actually inside the books you end up reading."
        ):
            self.play(Create(sep), run_time=0.6)
            for a in analogies:
                self.wait(1.2)
                self.play(FadeIn(a, shift=0.2 * UP), run_time=0.8)
        self.clear_scene()

    def ch_bigger_picture(self):
        self.chapter("The bigger picture")
        heads = VGroup()
        for i in range(8):
            card = RoundedRectangle(width=1.35, height=1.8, corner_radius=0.12).set_stroke(GREY_B, 1.5).set_fill(BLACK, 1)
            qkv = (
                VGroup(
                    MathTex("W_Q", color=Q_COL, font_size=26),
                    MathTex("W_K", color=K_COL, font_size=26),
                    MathTex("W_V", color=V_COL, font_size=26),
                )
                .arrange(DOWN, buff=0.12)
                .move_to(card)
            )
            label = txt(f"head {i + 1}", 16, GREY_A).next_to(card, DOWN, buff=0.12)
            heads.add(VGroup(card, qkv, label))
        stacked = heads.copy()
        for k, h in enumerate(stacked):
            h.move_to(UP * 0.3 + (RIGHT + UP) * 0.06 * k)
        heads.arrange(RIGHT, buff=0.25).move_to(UP * 0.5)
        tag1 = txt("adjective → noun", 20, YELLOW).next_to(heads[1], DOWN, buff=0.6)
        tag2 = txt("pronoun → what it refers to", 20, YELLOW).next_to(heads[5], DOWN, buff=0.6)
        arr1 = Arrow(tag1.get_top(), heads[1][2].get_bottom(), buff=0.08, stroke_width=2, color=YELLOW, max_tip_length_to_length_ratio=0.3)
        arr2 = Arrow(tag2.get_top(), heads[5][2].get_bottom(), buff=0.08, stroke_width=2, color=YELLOW, max_tip_length_to_length_ratio=0.3)
        title = txt("multi-head attention", 34).to_edge(UP, buff=0.7)

        with self.vo(
            "A real transformer runs many of these attention heads in parallel, each with its own query, key, and value matrices. "
            "So one head might learn to link adjectives to nouns, while another links pronouns to whatever they refer to."
        ):
            self.play(FadeIn(title), LaggedStart(*[FadeIn(h) for h in stacked], lag_ratio=0.1), run_time=1.5)
            self.play(*[Transform(s, h) for s, h in zip(stacked, heads)], run_time=1.5)
            self.wait(2.5)
            self.play(FadeIn(tag1), GrowArrow(arr1), run_time=1)
            self.wait(1)
            self.play(FadeIn(tag2), GrowArrow(arr2), run_time=1)
        self.clear_scene()

        _, words, boxes = token_row(y=-3.4, size=22, gap=0.15)
        for b in boxes:
            b.stretch_to_fit_height(0.5)
        labels = ["Attention", "MLP", "Attention", "MLP", None, "Attention", "MLP"]
        blocks = VGroup()
        y = -2.55
        for lab in labels:
            if lab is None:
                blocks.add(MathTex(r"\vdots", font_size=40).move_to([0, y + 0.1, 0]))
                y += 0.72
                continue
            col = Q_COL if lab == "Attention" else BLUE_C
            rect = RoundedRectangle(width=8.2, height=0.52, corner_radius=0.1).set_stroke(col, 2).set_fill(col, 0.12).move_to([0, y, 0])
            blocks.add(VGroup(rect, txt(lab, 22, col).move_to(rect)))
            y += 0.72
        top_text = txt("predict the next word", 28, GREEN_B).move_to([0, y + 0.05, 0])
        flow = VGroup(*[Line([x, -3.1, 0], [x, y - 0.3, 0]) for x in [b.get_x() for b in boxes]]).set_stroke(YELLOW, 4)

        with self.vo(
            "Their outputs are combined, passed through a feed forward network, and this whole block is repeated many times. "
            "Layer by layer, each embedding soaks up more and more context, "
            "until the final vector holds enough meaning to predict what comes next."
        ):
            self.play(LaggedStart(*[AnimationGroup(FadeIn(b), FadeIn(w)) for b, w in zip(boxes, words)], lag_ratio=0.05), run_time=1)
            self.play(LaggedStart(*[FadeIn(b, shift=0.2 * UP) for b in blocks], lag_ratio=0.25), run_time=3)
            self.play(FadeIn(top_text, shift=0.2 * UP), run_time=0.8)
            for _ in range(3):
                self.play(*[ShowPassingFlash(l.copy(), time_width=0.35) for l in flow], run_time=1.6)
        self.clear_scene()

        final = VGroup(txt("Queries ask.", 52, Q_COL), txt("Keys answer.", 52, K_COL), txt("Values deliver.", 52, V_COL)).arrange(
            DOWN, buff=0.45
        )
        with self.vo("And that's attention. Queries ask. Keys answer. And values deliver."):
            self.wait(1.2)
            for line in final:
                self.play(FadeIn(line, shift=0.3 * UP), run_time=0.8)
                self.wait(0.3)
        self.wait(1)
        self.play(FadeOut(final), run_time=1.5)
