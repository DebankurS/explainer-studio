import math
from itertools import combinations

import numpy as np

QUIETEST_DB = -50.0
SPEECH_RANGE_DB = 40.0


def points(value, others, real):
    return 100 * (value - others) / (real - others)


def check_ends(others, real):
    if real <= others:
        raise ValueError(
            f"your own recordings score {real:.3f} and other speakers {others:.3f}, so there is no scale between them; check the clips"
        )


def on_scale(takes, others, real):
    scaled = [points(take, others, real) for take in takes]
    return {"raw": float(np.mean(takes)), "points": float(np.mean(scaled)), "low": min(scaled), "high": max(scaled)}


def tied(a, b):
    return abs(a["points"] - b["points"]) <= max(a["high"] - a["low"], b["high"] - b["low"])


def ties(scores):
    return [[a, b] for a, b in combinations(scores, 2) if tied(scores[a], scores[b])]


def leaders(scores):
    best = max(scores, key=lambda voice: scores[voice]["points"])
    return {voice for voice in scores if voice == best or tied(scores[voice], scores[best])}


def shortlist(measures):
    chosen = set().union(*map(leaders, measures))
    return [voice for voice in measures[0] if voice in chosen]


def decibels(mel):
    frames = mel.sum(axis=0)
    speech = mel[:, frames > frames.max() * 10 ** (-SPEECH_RANGE_DB / 10)]
    return np.maximum(10 * np.log10(mel / speech.mean() + 1e-12), QUIETEST_DB)


def frame_distances(a, b):
    squares = (a**2).sum(axis=0)[:, None] + (b**2).sum(axis=0)[None, :] - 2 * a.T @ b
    return np.sqrt(np.maximum(squares, 0) / len(a))


def mel_distance(a, b):
    outside = (math.inf, 0)
    above = [(0.0, 0)] + [outside] * b.shape[1]
    for costs in frame_distances(a, b).tolist():
        row = [outside]
        for column, cost in enumerate(costs, 1):
            total, steps = min(above[column - 1], above[column], row[-1])
            row.append((total + cost, steps + 1))
        above = row
    total, steps = above[-1]
    return total / steps
