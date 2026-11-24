import { describe, expect, it } from "vitest";
import { selectEditingPrompt } from "../prompt-selection.js";
import {
  getPromptByPreset,
  getParameterRangesForSections,
} from "../prompts.js";
import { DEFAULT_EDITABLE_SECTIONS } from "../constants.js";

describe("prompt version selection", () => {
  it.each([
    "default",
    "clear",
    "creative",
    "balanced",
    "technical",
    "aggressive",
    "kb-guided",
  ])(
    "keeps the default and explicit v1 %s prompt identical to the existing prompt",
    (preset) => {
      const options = { preset, sections: DEFAULT_EDITABLE_SECTIONS };
      const expected = getPromptByPreset(preset, options.sections);
      expect(selectEditingPrompt(options)).toBe(expected);
      expect(selectEditingPrompt({ ...options, promptVersion: "v1" })).toBe(
        expected,
      );
    },
  );

  it("builds v2 clear without inheriting the v1 tonal/sky instructions", () => {
    const text = selectEditingPrompt({
      preset: "clear",
      promptVersion: "v2",
      sections: DEFAULT_EDITABLE_SECTIONS,
    });
    expect(text).toContain("摄影判断与基础显影");
    expect(text).toContain("CLEAR 表现目标");
    expect(text).toContain("参数与意图核对");
    expect(text).toContain("PLAN:");
    expect(text).toContain("EXECUTION:");
    expect(text).toContain(
      getParameterRangesForSections(DEFAULT_EDITABLE_SECTIONS),
    );
    expect(text).not.toContain("不要强行大幅抬升高光或阴影");
    expect(text).not.toContain("单独检查天空的色彩表现");
    expect(text).not.toContain("两到三个视觉关系");
    expect(text).not.toContain("在上述整体调色目标与全局调整计划的基础上");
  });

  it("only supplies technical sections actually opened for v2", () => {
    const text = selectEditingPrompt({
      preset: "clear",
      promptVersion: "v2",
      sections: ["Exposure"],
    });
    expect(text).toContain(getParameterRangesForSections(["Exposure"]));
    expect(text).not.toContain("[Locallab]");
    expect(text).not.toContain("CenterX_i");
    expect(text).not.toContain("[Luminance Curve]");
  });

  it("preserves v1 custom prompts and rejects unsupported v2 combinations", () => {
    expect(
      selectEditingPrompt({
        prompt: "My exact custom text",
        sections: ["Exposure"],
      }),
    ).toBe("My exact custom text");
    expect(() =>
      selectEditingPrompt({ preset: "creative", promptVersion: "v2" }),
    ).toThrow(/v2.*clear/);
    expect(() =>
      selectEditingPrompt({
        preset: "clear",
        promptVersion: "v2",
        prompt: "custom",
      }),
    ).toThrow(/custom|自定义/);
  });
});
