import { cancelRender, continueRender, delayRender, staticFile } from "remotion";

export const SANS = "Inter, sans-serif";
export const SERIF = "'TeX Gyre Pagella', serif";
export const MONO = "'JetBrains Mono NL', monospace";
export const MATH = "'TeX Gyre Pagella Math', 'TeX Gyre Pagella', serif";

const FACES: ReadonlyArray<readonly [string, string, string, string]> = [
  ["Inter", "Inter-Regular.otf", "400", "normal"],
  ["Inter", "Inter-SemiBold.otf", "600", "normal"],
  ["Inter", "Inter-Bold.otf", "700", "normal"],
  ["TeX Gyre Pagella", "texgyrepagella-regular.otf", "400", "normal"],
  ["TeX Gyre Pagella", "texgyrepagella-bold.otf", "700", "normal"],
  ["TeX Gyre Pagella", "texgyrepagella-italic.otf", "400", "italic"],
  ["TeX Gyre Pagella", "texgyrepagella-bolditalic.otf", "700", "italic"],
  ["TeX Gyre Pagella Math", "texgyrepagella-math.otf", "400", "normal"],
  ["JetBrains Mono NL", "JetBrainsMonoNL-Regular.ttf", "400", "normal"],
  ["JetBrains Mono NL", "JetBrainsMonoNL-Bold.ttf", "700", "normal"],
];

const handle = delayRender("Loading the bundled fonts");

Promise.all(
  FACES.map(([family, file, weight, style]) =>
    new FontFace(family, `url(${staticFile(`fonts/${file}`)})`, { weight, style }).load().then((face) => document.fonts.add(face)),
  ),
)
  .then(() => continueRender(handle))
  .catch((err) => cancelRender(err));
