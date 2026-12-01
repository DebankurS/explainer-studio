import { Composition } from "remotion";
import { FPS } from "./timeline";
import { Video, calculateMetadata } from "./Video";

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="Video"
      component={Video}
      durationInFrames={300}
      fps={FPS}
      width={1920}
      height={1080}
      defaultProps={{ timeline: [], showCaptions: false }}
      calculateMetadata={calculateMetadata}
    />
  );
};
