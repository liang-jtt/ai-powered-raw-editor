import { beforeEach, expect, it, vi } from "vitest";

vi.mock("node:fs", () => ({
  default: {
    promises: {
      mkdir: vi.fn(async () => {}),
      writeFile: vi.fn(async () => {}),
      copyFile: vi.fn(async () => {}),
    },
  },
}));
vi.mock("../file-operations/file-handlers.js", () => ({
  setupPreviewAndValidation: vi.fn(async () => ({
    previewCreated: true,
    finalBasePP3Path: "base.pp3",
  })),
  cleanupPreviewFiles: vi.fn(async () => {}),
}));
vi.mock("../raw-therapee-wrap.js", () => ({
  convertDngToImageWithPP3: vi.fn(async () => {}),
}));
vi.mock("../viewer/index.js", () => ({
  analyzeViewer: vi.fn(async (image_path: string) => ({ image_path })),
  formatViewerForAI: vi.fn(() => "viewer report"),
}));
vi.mock("../ai-generation/ai-processor.js", () => ({
  processAIGeneration: vi.fn(async () => "[Exposure]\nCompensation=0.3\n"),
  evaluateGenerations: vi.fn(async (results) => ({
    winningGeneration: results[0],
    evaluationReason: "test selection",
  })),
}));

import {
  generatePP3FromRawImage,
  generateMultiPP3FromRawImage,
} from "../agent.js";
import { processAIGeneration } from "../ai-generation/ai-processor.js";
import { setupPreviewAndValidation } from "../file-operations/file-handlers.js";

beforeEach(() => vi.clearAllMocks());

it.each([
  { visionModel: "test", generations: 2 },
  { visionModel: ["first", "second"], generations: 1 },
])(
  "forwards v2 through the actual multiple-generation helpers: %j",
  async (choice) => {
    const result = await generateMultiPP3FromRawImage({
      inputPath: "photo.ARW",
      preset: "clear",
      promptVersion: "v2",
      ...choice,
    });
    expect(processAIGeneration).toHaveBeenCalledTimes(2);
    for (const [request] of vi.mocked(processAIGeneration).mock.calls)
      expect(request.promptVersion).toBe("v2");
    expect(result.allResults.every((r) => r.pp3Path.includes("_v2_gen"))).toBe(
      true,
    );
  },
);

it.each([generatePP3FromRawImage, generateMultiPP3FromRawImage])(
  "rejects unsupported v2 combinations before preview or API work",
  async (generate) => {
    await expect(
      generate({
        inputPath: "photo.ARW",
        preset: "creative",
        promptVersion: "v2",
      }),
    ).rejects.toThrow(/v2.*clear/);
    expect(setupPreviewAndValidation).not.toHaveBeenCalled();
    expect(processAIGeneration).not.toHaveBeenCalled();
  },
);
