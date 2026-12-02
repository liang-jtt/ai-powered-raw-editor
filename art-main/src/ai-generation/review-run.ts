import fs from "node:fs/promises";
import path from "node:path";
import spawn from "nano-spawn";
import sharp from "sharp";
import { type UserContent } from "ai";
import { z } from "zod";
import { handleProviderSetup } from "../utils/ai-provider.js";
import { analyzePreparedViewer, analyzeViewer, formatViewerForAI, type ViewerReport } from "../viewer/index.js";
import { generateWithRegionQueries, viewerRegionTools } from "../viewer/haze-tool.js";
import { getToneReviewGuidance } from "../prompts-v2.js";
import { splitPP3ContentBySections } from "../pp3-sections/section-parser.js";
import { localGeometryProblem } from "../pp3-sections/local-adjustments.js";
import { applyAIResponse } from "./ai-processor.js";
import { parseDirectSectionChanges } from "../pp3-parser.js";
import { convertDngToImageWithPP3 } from "../raw-therapee-wrap.js";

const editIds = ["A", "B", "C", "D", "E"] as const;
const decisionSchema = z.object({
  action: z.enum(["keep", "edit"]),
  base: z.enum(["original", ...editIds]),
  reason: z.string().trim().min(1),
  changes: z.string().optional(),
});
type Id = z.infer<typeof decisionSchema>["base"];
interface Version {
  id: Id;
  profile: string;
  jpeg: string;
  report: ViewerReport;
  alignedReference?: ViewerReport;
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
  reference?: ViewerReport,
  aligned = false,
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
  const report = await analyzePreparedViewer(jpeg, undefined, [], await fs.readFile(profile, "utf8"),
    reference?.haze?.data?.version ?? reference?.color?.data?.image_sha256);
  return { id, profile, jpeg, report, note, alignedReference: aligned ? reference : undefined };
}

export function parseReviewDecision(
  raw: string,
  current: Id,
) {
  const json = raw
    .trim()
    .replace(/^\x60\x60\x60(?:json)?\s*/i, "")
    .replace(/\s*\x60\x60\x60$/, "");
  const decision = decisionSchema.parse(JSON.parse(json));
  if (decision.base !== current)
    throw new Error("Each edit must use the current preview");
  if (
    decision.action === "edit" &&
    !decision.changes?.trim()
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
  const guidance = getToneReviewGuidance(options.sections, options.referenceId);
  for (const id of editIds) {
    const stage = "tone-" + id;
    try {
      const instruction = [
        guidance,
        options.goal?.trim() ? "本张照片的临时目标（仅用于判断影调）：" + options.goal.trim() : "",
        "当前版本：" + selected.id + "。只评价这张实际预览的影调。若明暗关系已符合场景，直接 keep 结束；否则只为一个明确问题提出一步调整。",
        "只返回 JSON 对象。action 为 keep 或 edit，base 填当前版本标签，reason 用中文写画面位置、对应测量、判断及预计变化。仅 edit 时 changes 填含章节标题和 Key=Value 的 INI 字符串。",
      ].filter(Boolean).join("\n");
      const previous = await fs.readFile(selected.profile, "utf8");
      const sections = splitPP3ContentBySections(previous, options.sections).includedSections;
      const label = [
        selected.id, selected.note, formatViewerForAI(selected.report), ...sections,
        localGeometryProblem(previous) ? "当前几何变换不支持局部编辑。" : "",
      ].join("\n");
      const content: Exclude<UserContent, string> = [
        { type: "text", text: instruction },
        { type: "text", text: label },
        { type: "image", image: await fs.readFile(selected.jpeg, "base64"), mediaType: "image/jpeg" },
      ];
      await fs.writeFile(
        path.join(dir, stage + ".request.txt"),
        [instruction, label].join("\n"),
      );
      const response = await generateWithRegionQueries({
        model,
        ...viewerRegionTools(selected.report, selected.alignedReference),
        messages: [{ role: "user", content }],
        maxRetries: 0,
      });
      await fs.writeFile(
        path.join(dir, stage + ".response.txt"),
        response.text,
      );
      const decision = parseReviewDecision(response.text, selected.id);
      stopReason = decision.reason;
      if (decision.action === "keep") break;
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
        stopReason = "参数没有变化";
        break;
      }
      selected = await preview(
          options,
          id,
          next,
          selected.id +
            " → " +
            decision.reason +
            "\n实际参数变化：\n" +
            actual.join("\n"),
          selected.report,
          edits.every(edit => ["Exposure", "Luminance Curve", "White Balance", "Dehaze",
            "Shadows & Highlights", "Vibrance"].includes(edit.sectionName)),
        );
      versions.push(selected);
      if (id === editIds[editIds.length - 1]) stopReason = `已完成 ${editIds.length} 次修改，交付最后一次渲染结果`;
    } catch (error) {
      failure = error instanceof Error ? error.message : String(error);
      stopReason = stage + " failed; kept " + selected.id;
      break;
    }
  }
  await fs.copyFile(selected.profile, path.join(dir, "selected.pp3"));
  await fs.copyFile(selected.jpeg, path.join(dir, "selected-preview.jpg"));
  await fs.writeFile(path.join(dir, "selected-preview.jpg.viewer.json"),
    JSON.stringify({ ...selected.report, image_path: path.resolve(dir, "selected-preview.jpg") }, null, 2));
  if (!options.keepPreview) {
    for (const id of ["original", ...editIds])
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
  if (options.fullSize) {
    await convertDngToImageWithPP3({
      input: options.input,
      output: path.join(dir, "selected.jpg"),
      pp3Path: selected.profile,
      format: "jpeg",
      quality: options.quality,
      bitDepth: 8,
    });
    await analyzeViewer(path.join(dir, "selected.jpg"), [], await fs.readFile(selected.profile, "utf8"));
  }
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
