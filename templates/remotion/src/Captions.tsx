import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import { Line } from "./timeline";
import { SANS } from "./fonts";

export const Captions: React.FC<{ readonly line: Line }> = ({ line }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  return (
    <AbsoluteFill style={{ justifyContent: "flex-end", alignItems: "center", padding: "0 160px 100px" }}>
      <div style={{ fontFamily: SANS, fontSize: 56, fontWeight: 600, textAlign: "center", lineHeight: 1.3 }}>
        {line.words.map((w, i) => (
          <span key={i} style={{ color: t >= w.start ? "#ffffff" : "rgba(255,255,255,0.35)" }}>
            {w.text}{" "}
          </span>
        ))}
      </div>
    </AbsoluteFill>
  );
};
