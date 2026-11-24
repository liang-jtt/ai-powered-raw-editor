import { PreviewSettings, OutputSettings } from "./types.js";

export const DEFAULT_VISION_MODEL = "gpt-6.1-sol";

export const DEFAULT_EDITABLE_SECTIONS = [
  "Exposure",
  "Luminance Curve",
  "Local Contrast",
  "Vibrance",
  "White Balance",
  "Shadows & Highlights",
  "RGB Curves",
  "ColorToning",
  "ToneEqualizer",
  "Sharpening",
  "Dehaze",
];

export const PREVIEW_SETTINGS: PreviewSettings = {
  quality: 80,
};

export const OUTPUT_SETTINGS: OutputSettings = {
  quality: 100,
};
