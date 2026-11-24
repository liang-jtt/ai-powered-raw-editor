import fs from "node:fs/promises";
import path from "node:path";
import spawn from "nano-spawn";
import sharp from "sharp";
import { generateText, type UserContent } from "ai";
import { z } from "zod";
import { handleProviderSetup } from "../utils/ai-provider.js";
import { analyzePreparedViewer, formatViewerForAI } from "../viewer/index.js";
import { getReviewStageGuidance } from "../prompts-v2.js";
import { splitPP3ContentBySections } from "../pp3-sections/section-parser.js";
import { localGeometryProblem } from "../pp3-sections/local-adjustments.js";
import { applyAIResponse } from "./ai-processor.js";
import { parseDirectSectionChanges } from "../pp3-parser.js";
import { convertDngToImageWithPP3 } from "../raw-therapee-wrap.js";

type Stage = "standardize" | "clear" | "select";
const decisionSchema = z.object({
  action: z.enum(["keep", "edit"]),
  base: z.enum(["original", "A", "B"]),
  reason: z.string().trim().min(1),
  changes: z.string().optional(),
});
type Id = z.infer<typeof decisionSchema>["base"];
interface Version {
  id: Id;
  profile: string;
  jpeg: string;
  report: string;
  note: string;
}
interface Options {
  input: string;
  directory: string;
  base?: string;
  provider: string;
  model: string;
  sections: string[];
  referenceId?: string;
  goal?: string;
  fullSize: boolean;
  keepPreview: boolean;
  quality?: number;
  previewQuality?: number;
}

// Resize is a temporary export override. The editable profile always describes the original RAW.
const resizeOverride =
  "[Resize]\nEnabled=true\nAppliesTo=Cropped area\nMethod=Lanczos\nDataSpecified=3\nWidth=1600\nHeight=1600\nLongEdge=1600\nShortEdge=1600\nAllowUpscaling=false\n";

async function preview(
  options: Options,
  id: Id,
  content: string | undefined,
  note: string,
): Promise<Version> {
  const stem = path.join(options.directory, id);
  const profile = stem + ".pp3";
  const jpeg = stem + ".jpg";
  const override = path.join(options.directory, "preview-size.pp3");
  const args = [
    "-Y",
    content === undefined ? "-O" : "-o",
    jpeg,
    "-j" + (options.previewQuality ?? 88),
    "-b8",
  ];
  if (content === undefined) args.push("-d");
  else {
    await fs.writeFile(profile, content);
    args.push("-p", profile);
  }
  await spawn("rawtherapee-cli", [
    ...args,
    "-p",
    override,
    "-c",
    options.input,
  ]);
  if (content === undefined) {
    const effective = await fs.readFile(jpeg + ".pp3", "utf8");
    await fs.writeFile(
      profile,
      effective.replace(/^\[Resize\][^[]*/m, "[Resize]\nEnabled=false\n\n"),
    );
    await fs.unlink(jpeg + ".pp3");
  }
  const rendered = await fs.readFile(jpeg);
  const metadata = await sharp(rendered).metadata();
  if (Math.max(metadata.width ?? 0, metadata.height ?? 0) > 1600)
    throw new Error("Preview exceeded 1600 pixels");
  const srgb = await sharp(rendered)
    .rotate()
    .withIccProfile("srgb")
    .jpeg({ quality: 92 })
    .toBuffer();
  await fs.writeFile(jpeg, srgb);
  const report = await analyzePreparedViewer(jpeg);
  return { id, profile, jpeg, report: formatViewerForAI(report), note };
}

export function parseReviewDecision(
  raw: string,
  stage: Stage,
  available: string[],
) {
  const json = raw
    .trim()
    .replace(/^\x60\x60\x60(?:json)?\s*/i, "")
    .replace(/\s*\x60\x60\x60$/, "");
  const decision = decisionSchema.parse(JSON.parse(json));
  if (!available.includes(decision.base))
    throw new Error("Selected an unavailable preview");
  if (
    decision.action === "edit" &&
    (stage === "select" || !decision.changes?.trim())
  ) {
    throw new Error("Invalid edit for this review stage");
  }
  return decision;
}

export async function runReview(options: Options) {
  const model = handleProviderSetup(options.provider, options.model);
  await fs.mkdir(path.dirname(options.directory), { recursive: true });
  options = {
    ...options,
    directory: await fs.mkdtemp(options.directory + "-"),
  };
  const dir = options.directory;
  await fs.writeFile(path.join(dir, "preview-size.pp3"), resizeOverride);
  const base = options.base
    ? await fs.readFile(options.base, "utf8")
    : undefined;
  const original = await preview(options, "original", base, "基准预览");
  const versions = [original];
  let selected = original;
  let stopReason = "";
  let failure: string | undefined;
  const stages: Stage[] = ["standardize", "clear", "select"];
  for (const stage of stages) {
    try {
      const guidance = getReviewStageGuidance(
        stage,
        options.sections,
        options.referenceId,
      );
      const instruction = [
        guidance,
        ...(options.goal?.trim() ? ["本张照片的用户目标：" + options.goal.trim(), "在风格评估和最终选图时，对照实际预览逐项检查用户目标。"] : []),
        stage === "standardize"
          ? "本轮只做基础显影。基础已足够可信时可 keep，随后进入风格评估。"
          : stage === "clear"
            ? "比较基准与当前预览。先选较好的已有版本作为 base。目标已满足可 keep 并结束；仍有具体可见问题才 edit。"
            : "本轮只能 keep。",
        "只返回 JSON 对象。action 为 keep 或 edit；base 是所附图片标签；reason 用中文写判断、具体变化与保护目标；仅 edit 时 changes 填含章节标题和 Key=Value 的 INI 字符串。",
      ].join("\n");
      const content: Exclude<UserContent, string> = [
        { type: "text", text: instruction },
      ];
      const labels: string[] = [];
      for (const version of versions) {
        const pp3 = await fs.readFile(version.profile, "utf8");
        const sections = splitPP3ContentBySections(
          pp3,
          options.sections,
        ).includedSections;
        const label = [
          version.id,
          version.note,
          version.report,
          stage === "select" ? "" : sections.join("\n"),
          localGeometryProblem(pp3) ? "当前几何变换不支持局部编辑。" : "",
        ].join("\n");
        labels.push(label);
        content.push(
          { type: "text", text: label },
          {
            type: "image",
            image: await fs.readFile(version.jpeg, "base64"),
            mediaType: "image/jpeg",
          },
        );
      }
      await fs.writeFile(
        path.join(dir, stage + ".request.txt"),
        [instruction, ...labels].join("\n"),
      );
      const response = await generateText({
        model,
        messages: [{ role: "user", content }],
        maxRetries: 0,
      });
      await fs.writeFile(
        path.join(dir, stage + ".response.txt"),
        response.text,
      );
      const decision = parseReviewDecision(
        response.text,
        stage,
        versions.map((v) => v.id),
      );
      selected = versions.find((v) => v.id === decision.base)!;
      stopReason = decision.reason;
      if (decision.action === "keep") {
        if (stage === "standardize") continue;
        break;
      }
      const previous = await fs.readFile(selected.profile, "utf8");
      const edits = parseDirectSectionChanges(decision.changes!);
      if (
        !edits.length ||
        edits.some((edit) => !options.sections.includes(edit.sectionName))
      ) {
        throw new Error("Edit must use direct INI fields in enabled sections");
      }
      const next = applyAIResponse(
        previous,
        decision.changes!,
        options.sections,
        false,
      );
      const actual = profileDelta(previous, next);
      if (!actual.length) {
        if (stage === "standardize") continue;
        stopReason = "参数没有变化";
        break;
      }
      const id = stage === "standardize" ? "A" : "B";
      versions.push(
        await preview(
          options,
          id,
          next,
          selected.id +
            " → " +
            decision.reason +
            "\n实际参数变化：\n" +
            actual.join("\n"),
        ),
      );
    } catch (error) {
      failure = error instanceof Error ? error.message : String(error);
      stopReason = stage + " failed; kept " + selected.id;
      break;
    }
  }
  await fs.copyFile(selected.profile, path.join(dir, "selected.pp3"));
  await fs.copyFile(selected.jpeg, path.join(dir, "selected-preview.jpg"));
  if (!options.keepPreview) {
    for (const id of ["original", "A", "B"])
      await fs.rm(path.join(dir, id + ".jpg"), { force: true });
  }
  await fs.writeFile(
    path.join(dir, "run.json"),
    JSON.stringify(
      {
        input: path.resolve(options.input),
        provider: options.provider,
        model: options.model,
        selected: selected.id,
        goal: options.goal,
        stopReason,
        failure,
        versions: versions.map((v) => ({ id: v.id, note: v.note })),
      },
      null,
      2,
    ),
  );
  if (failure) console.warn("Review stopped early:", failure);
  if (options.fullSize)
    await convertDngToImageWithPP3({
      input: options.input,
      output: path.join(dir, "selected.jpg"),
      pp3Path: selected.profile,
      format: "jpeg",
      quality: options.quality,
      bitDepth: 8,
    });
  console.log("Selected", selected.id, "→", dir);
  if (failure) throw new Error(stopReason);
}

function profileDelta(before: string, after: string): string[] {
  function values(profile: string) {
    let section = "";
    const fields = new Map<string, string>();
    for (const line of profile.split(/\r?\n/)) {
      if (line.startsWith("[")) section = line.trim();
      const separator = line.indexOf("=");
      if (separator > 0)
        fields.set(
          section + " " + line.slice(0, separator).trim(),
          line.slice(separator + 1).trim(),
        );
    }
    return fields;
  }
  const previous = values(before);
  const changes = [];
  for (const [field, value] of values(after)) {
    if (previous.get(field) !== value)
      changes.push(
        field + ": " + (previous.get(field) ?? "新增") + " → " + value,
      );
  }
  return changes;
}
