import type { PromptVersion } from "./types.js";
import { getPromptByPreset } from "./prompts.js";
import { getV2Prompt } from "./prompts-v2.js";

export interface PromptSelection {
  preset?: string;
  promptVersion?: PromptVersion;
  referenceId?: string;
  prompt?: string;
  sections?: string[];
}

export function validatePromptSelection({
  preset = "default",
  promptVersion = "v1",
  prompt,
  referenceId,
}: PromptSelection): void {
  if (promptVersion !== "v1" && promptVersion !== "v2") {
    throw new Error(
      `Unsupported prompt version: ${String(promptVersion)}. Use v1 or v2.`,
    );
  }
  if (referenceId !== undefined && promptVersion !== "v2") {
    throw new Error("Catalog references require --prompt-version v2 --preset clear.");
  }
  if (promptVersion === "v2") {
    if (prompt !== undefined) {
      throw new Error(
        "Prompt v2 does not combine with a custom prompt; use v1 for custom prompts.",
      );
    }
    if (preset !== "clear") {
      throw new Error("Prompt v2 currently supports only --preset clear.");
    }
  }
}

export function selectEditingPrompt(options: PromptSelection = {}): string {
  validatePromptSelection(options);
  const {
    preset = "default",
    promptVersion = "v1",
    prompt,
    sections,
  } = options;
  return promptVersion === "v2"
    ? getV2Prompt(preset, sections, options.referenceId)
    : getPromptByPreset(prompt ?? preset, sections);
}
