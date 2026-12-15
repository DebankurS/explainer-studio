import { Composition } from "remotion";
import { FPS, SIZES } from "./timeline";
import { Video, calculateMetadata } from "./Video";

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="Video"
      component={Video}
      durationInFrames={300}
      fps={FPS}
      {...SIZES.landscape}
      defaultProps={{ format: "landscape", timeline: [], showCaptions: false }}
      calculateMetadata={calculateMetadata}
    />
  );
};
