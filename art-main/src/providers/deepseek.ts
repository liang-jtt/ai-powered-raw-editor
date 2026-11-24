import { createOpenAICompatible } from "@ai-sdk/openai-compatible";

export const DEEPSEEK_BASE_URL = "https://api.deepseek.com";
export const DEEPSEEK_DEFAULT_MODEL = "deepseek-flash";

/**
 * Official DeepSeek adapter, registered as the "deepseek" provider.
 * Uses DEEPSEEK_API_KEY only; existing OpenAI/relay credentials are not reused.
 * Importing this module does not require a key or make a network request.
 */
export function deepseek(modelName = DEEPSEEK_DEFAULT_MODEL) {
  const apiKey = process.env.DEEPSEEK_API_KEY?.trim();
  if (!apiKey) {
    throw new Error("DeepSeek: set DEEPSEEK_API_KEY before using this provider.");
  }

  const officialProvider = createOpenAICompatible({
    name: "deepseek",
    baseURL: DEEPSEEK_BASE_URL,
    apiKey,
  });

  return officialProvider(modelName);
}
