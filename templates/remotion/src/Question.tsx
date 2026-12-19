import { AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { Line, padding, useSafeArea } from "./timeline";
import { SANS } from "./fonts";

export const asks = (options: readonly string[]): React.FC<{ readonly line: Line }> => {
  const Question: React.FC<{ readonly line: Line }> = ({ line }) => {
    const frame = useCurrentFrame();
    const { fps } = useVideoConfig();
    const area = useSafeArea();
    const appear = (at: number) =>
      interpolate(frame, [at, at + 0.3 * fps], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
    return (
      <AbsoluteFill style={{ justifyContent: "center", padding: padding(area), fontFamily: SANS, color: "white" }}>
        <div style={{ fontSize: 84, fontWeight: 700, lineHeight: 1.2, marginBottom: 56, opacity: appear(0) }}>{line.text}</div>
        {options.map((option, i) => (
          <div
            key={option}
            style={{ display: "flex", gap: 36, fontSize: 56, lineHeight: 1.3, marginBottom: 28, opacity: appear((0.6 + 0.3 * i) * fps) }}
          >
            <span style={{ fontWeight: 700, color: "#4f8cff" }}>{"ABCDEF"[i]}</span>
            <span>{option}</span>
          </div>
        ))}
      </AbsoluteFill>
    );
  };
  return Question;
};
