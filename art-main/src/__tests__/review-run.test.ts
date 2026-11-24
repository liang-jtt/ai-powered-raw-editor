import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import sharp from "sharp";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { runReview } from "../ai-generation/review-run.js";

const { ask } = vi.hoisted(() => ({ ask: vi.fn() }));
vi.mock("ai", async (original) => ({
  ...(await original<typeof import("ai")>()),
  generateText: ask,
}));
vi.mock("../utils/ai-provider.js", () => ({ handleProviderSetup: () => ({}) }));
vi.mock("../viewer/index.js", () => ({
  analyzePreparedViewer: () => ({}),
  formatViewerForAI: () => "viewer",
}));
vi.mock("nano-spawn", () => ({
  default: async (_cmd: string, args: string[]) => {
    const output = args[args.indexOf("-o") + 1];
    await sharp({
      create: { width: 32, height: 32, channels: 3, background: "white" },
    })
      .jpeg()
      .toFile(output);
  },
}));

let dir: string;
beforeEach(async () => {
  dir = await fs.mkdtemp(path.join(os.tmpdir(), "review-test-"));
  await fs.writeFile(
    path.join(dir, "base.pp3"),
    "[Exposure]\nCompensation=0\n",
  );
  ask.mockReset();
});
afterEach(async () => {
  await fs.rm(dir, { recursive: true, force: true });
});
async function run() {
  await runReview({
    input: "valley.ARW",
    directory: path.join(dir, "run"),
    base: path.join(dir, "base.pp3"),
    model: "test",
    provider: "test",
    sections: ["Exposure"],
    referenceId: "S01-D01",
    fullSize: false,
    keepPreview: false,
  });
}
async function results() {
  const folder = (await fs.readdir(dir)).find((name) =>
    name.startsWith("run-"),
  )!;
  const dest = path.join(dir, folder);
  return {
    files: await fs.readdir(dest),
    profile: await fs.readFile(path.join(dest, "selected.pp3"), "utf8"),
    record: JSON.parse(await fs.readFile(path.join(dest, "run.json"), "utf8")),
  };
}
function reply(action: string, base: string, changes?: string) {
  ask.mockResolvedValueOnce({
    text: JSON.stringify({ action, base, reason: "整体光影", changes }),
  });
}

it("reviews baseline and rendered A, edits the selected parent, and can choose A over B", async () => {
  reply("edit", "original", "[Exposure]\nCompensation=0.3");
  reply("edit", "A", "[Exposure]\nCompensation=0.6");
  reply("keep", "A");
  await run();
  expect(
    ask.mock.calls.map(
      ([request]) =>
        request.messages[0].content.filter(
          (part: { type: string }) => part.type === "image",
        ).length,
    ),
  ).toEqual([1, 2, 3]);
  expect(JSON.stringify(ask.mock.calls[1][0].messages)).toContain(
    "Compensation=0.3",
  );
  const { record, files, profile } = await results();
  expect(record.selected).toBe("A");
  expect(profile).toContain("Compensation=0.3");
  expect(files.filter((f) => f.endsWith(".jpg"))).toEqual([
    "selected-preview.jpg",
  ]);
});
it("skips identical edits and allows early acceptance", async () => {
  reply("edit", "original", "[Exposure]\nCompensation=0");
  reply("keep", "original");
  await run();
  expect(ask).toHaveBeenCalledTimes(2);
  expect((await results()).record.versions).toHaveLength(1);
});
it("retains the accepted parent if the final review fails", async () => {
  reply("edit", "original", "[Exposure]\nCompensation=0.2");
  reply("edit", "original", "[Exposure]\nCompensation=0.6");
  ask.mockRejectedValueOnce(new Error("offline"));
  await expect(run()).rejects.toThrow("kept original");
  expect((await results()).profile).toContain("Compensation=0\n");
});
