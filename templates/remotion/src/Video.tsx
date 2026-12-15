import { Audio } from "@remotion/media";
import { AbsoluteFill, CalculateMetadataFunction, Sequence, staticFile, useVideoConfig } from "remotion";
import { Captions } from "./Captions";
import { sceneFor } from "./scenes";
import { FPS, Format, Line, SIZES, TAIL_SECONDS, loadTimeline, localize } from "./timeline";

export type VideoProps = {
  readonly format: Format;
  readonly timeline: Line[];
  readonly showCaptions: boolean;
};

export const calculateMetadata: CalculateMetadataFunction<VideoProps> = async ({ props, abortSignal }) => {
  const timeline = await loadTimeline(abortSignal);
  const last = timeline[timeline.length - 1];
  return {
    ...SIZES[props.format],
    durationInFrames: Math.ceil(((last?.end ?? 0) + TAIL_SECONDS) * FPS),
    props: { ...props, timeline },
  };
};

export const Video: React.FC<VideoProps> = ({ timeline, showCaptions }) => {
  const { fps, durationInFrames } = useVideoConfig();
  return (
    <AbsoluteFill style={{ backgroundColor: "#0f1115" }}>
      {timeline.map((line, i) => {
        const from = i === 0 ? 0 : Math.round(line.start * fps);
        const next = timeline[i + 1];
        const to = next ? Math.round(next.start * fps) : durationInFrames;
        const local = localize(line, from / fps);
        const Scene = sceneFor(line);
        return (
          <Sequence key={line.index} name={`${line.index}. ${line.text.slice(0, 40)}`} from={from} durationInFrames={to - from}>
            <Scene line={local} />
            {showCaptions ? <Captions line={local} /> : null}
          </Sequence>
        );
      })}
      <Audio src={staticFile("voiceover.wav")} />
    </AbsoluteFill>
  );
};
