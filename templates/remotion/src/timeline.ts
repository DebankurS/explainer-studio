import { staticFile, useVideoConfig } from "remotion";

export type Word = {
  readonly text: string;
  readonly start: number;
  readonly end: number;
};

export type Line = {
  readonly index: number;
  readonly start: number;
  readonly end: number;
  readonly text: string;
  readonly file: string | null;
  readonly words: Word[];
};

export const FPS = 30;
export const TAIL_SECONDS = 1;

export type Format = "landscape" | "vertical";

export const SIZES: Record<Format, { readonly width: number; readonly height: number }> = {
  landscape: { width: 1920, height: 1080 },
  vertical: { width: 1080, height: 1920 },
};

export type SafeArea = { readonly left: number; readonly right: number; readonly top: number; readonly bottom: number };

const SAFE_AREAS: Record<Format, SafeArea> = {
  landscape: { left: 100, right: 100, top: 100, bottom: 100 },
  vertical: { left: 60, right: 150, top: 200, bottom: 400 },
};

export const safeArea = (format: Format): SafeArea => SAFE_AREAS[format];

export const useSafeArea = (): SafeArea => {
  const { width, height } = useVideoConfig();
  return safeArea(height > width ? "vertical" : "landscape");
};

export const padding = ({ top, right, bottom, left }: SafeArea): string => `${top}px ${right}px ${bottom}px ${left}px`;

export const localize = (line: Line, offset: number): Line => ({
  ...line,
  start: line.start - offset,
  end: line.end - offset,
  words: line.words.map((w) => ({ ...w, start: w.start - offset, end: w.end - offset })),
});

export const loadTimeline = async (signal?: AbortSignal): Promise<Line[]> => {
  const response = await fetch(staticFile("timeline.json"), { signal });
  if (!response.ok) {
    throw new Error("timeline.json is missing from .work/<name>/public/: run `make voiceover video=<name>` first");
  }
  return response.json();
};

const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "");

export const cueSeconds = (line: Line, word: string, occurrence = 1): number => {
  const hits = line.words.filter((w) => norm(w.text) === norm(word));
  const hit = hits[occurrence - 1];
  if (!hit) {
    throw new Error(`"${word}" (occurrence ${occurrence}) is not in line ${line.index}: ${line.text}`);
  }
  return hit.start;
};

export const cue = (line: Line, word: string, fps: number, occurrence = 1): number =>
  Math.round(cueSeconds(line, word, occurrence) * fps);
