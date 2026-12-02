import { generateText, stepCountIs, tool } from "ai";
import { z } from "zod";
import { queryHazeRegions, type ViewerReport } from "./index.js";
import { colorRegionTool } from "./color-tool.js";

/** Keep the existing edit flow usable on providers that explicitly reject tools. */
export async function generateWithRegionQueries(options: Parameters<typeof generateText>[0]) {
  if (!options.tools) return generateText(options);
  try {
    return await generateText({ ...options, stopWhen: stepCountIs(4),
      prepareStep: ({ stepNumber }) => stepNumber >= 3 ? { toolChoice: "none" } : {} });
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    if (!/(?:tools?|function.calling).{0,80}(?:not supported|unsupported|not available)|(?:not support|unsupported).{0,80}(?:tools?|function.calling)/i.test(message))
      throw error;
    const { tools: _tools, ...withoutTools } = options;
    return generateText(withoutTools);
  }
}

/** Bind queries to the image in the current message. The model supplies only coordinates. */
export function hazeTool(report?: ViewerReport, alignedReference?: ViewerReport) {
  if (!report?.color?.ok || !report.haze?.ok) return {};
  return {
    tools: {
      queryHazeRegions: tool({
        description: "当你需要判断当前预览图中某个区域是否显灰，或比较同一位置修图前后的变化时，传入一个或多个矩形。坐标以预览图左上角为原点，单位为像素。工具返回各选区的估计透射率 P10/P50/P90，数值越低表示估计雾感越强。当前预览可读取并通过版本核对时，还返回中位明度和明度跨度，供你区分区域整体变暗与内部明暗拉开。若有已对齐的上一版，还会返回透射率中位数和明度跨度的前后变化量。",
        inputSchema: z.object({ regions: z.array(z.object({
          x: z.number().int().nonnegative(), y: z.number().int().nonnegative(),
          width: z.number().int().positive(), height: z.number().int().positive(),
          name: z.string().optional(),
        })).min(1) }),
        execute: async ({ regions }) => {
          const current = await queryHazeRegions(report, regions);
          const reference = alignedReference?.haze?.data;
          if (!alignedReference?.color?.ok || !reference || reference.version !== report.reference_version ||
              reference.width !== report.haze?.data?.width || reference.height !== report.haze?.data?.height)
            return current;
          const previous = await queryHazeRegions(alignedReference, regions);
          return { ...current, reference_version: previous.version, changes: current.regions.map(
            (row: Record<string, any>, i: number) => {
              const before = previous.regions[i];
              if (!row.ok || !before.ok) return { region: row.region, ok: false };
              return { region: row.region, ok: true,
                transmission_p50_delta: row.transmission.p50 - before.transmission.p50,
                lightness_span_delta: row.lightness && before.lightness
                  ? row.lightness.span - before.lightness.span : null };
            }) };
        },
      }),
    },
  };
}

export function viewerRegionTools(report?: ViewerReport, alignedReference?: ViewerReport) {
  const color = colorRegionTool(report, alignedReference);
  const haze = hazeTool(report, alignedReference);
  return color ? { tools: { ...haze.tools, queryColorRegions: color } } : haze;
}
