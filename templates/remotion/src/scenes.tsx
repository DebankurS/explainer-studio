import { AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { Line, cue, padding, useSafeArea } from "./timeline";
import { SANS } from "./fonts";

export type SceneProps = { readonly line: Line };

const WordByWord: React.FC<SceneProps> = ({ line }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const area = useSafeArea();
  return (
    <AbsoluteFill style={{ justifyContent: "center", alignItems: "center", padding: padding(area) }}>
      <div style={{ fontFamily: SANS, fontSize: 84, fontWeight: 700, color: "white", textAlign: "center", lineHeight: 1.2 }}>
        {line.words.map((w, i) => {
          const at = Math.round(w.start * fps);
          return (
            <span
              key={i}
              style={{
                display: "inline-block",
                marginRight: "0.25em",
                opacity: interpolate(frame, [at - 4, at + 4], [0.15, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }),
                translate: `0 ${interpolate(frame, [at - 4, at + 6], [16, 0], {
                  extrapolateLeft: "clamp",
                  extrapolateRight: "clamp",
                  easing: Easing.bezier(0.16, 1, 0.3, 1),
                })}px`,
              }}
            >
              {w.text}
            </span>
          );
        })}
      </div>
    </AbsoluteFill>
  );
};

const Example: React.FC<SceneProps> = ({ line }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const area = useSafeArea();
  const at = cue(line, "idea", fps);
  return (
    <AbsoluteFill style={{ justifyContent: "center", alignItems: "center", padding: padding(area) }}>
      <div
        style={{
          width: "75%",
          height: 24,
          borderRadius: 12,
          background: "#4f8cff",
          scale: `${interpolate(frame, [at, at + 20], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" })} 1`,
        }}
      />
    </AbsoluteFill>
  );
};

const scenes: { match: string; component: React.FC<SceneProps> }[] = [{ match: "first idea", component: Example }];

export const sceneFor = (line: Line): React.FC<SceneProps> =>
  scenes.find((s) => line.text.toLowerCase().includes(s.match.toLowerCase()))?.component ?? WordByWord;
