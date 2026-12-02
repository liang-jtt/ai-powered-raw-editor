import { tool } from "ai";
import { z } from "zod";
import { queryColorRegions, type ViewerReport } from "./index.js";

export function colorRegionTool(report?: ViewerReport, alignedReference?: ViewerReport) {
  if (!report?.color?.ok || !report.color.data?.image_sha256) return undefined;
  return tool({
    description: [
      "查看全图后按矩形查询，左上角为原点，单位为像素。各框用 select 选择指标。",
      "hue 返回连续 HSV 色相角（红0°、黄60°、绿120°、青180°、蓝240°、品红300°）。按 RGB 通道差加权。跨版本用最短角差，如358°到2°为+4°。",
      "concentration 表示按通道差加权的方向集中度，不能当作面积占比。valid_pixel_ratio 是通道差达到8个8位编码值的像素比例，只用于描述面积。占比为0仍可有色相，如极淡黄色。全灰时角度与集中度均为null；方向抵消时角度为null、集中度接近0。",
      "跨边界框可能给出画面中没有的平均色相。判断局部偏色时，在同一材质、相近光照的区域内部取样；如果想比较受光面和阴影，就分别框选。",
      "lightness 返回 Lab L* 的 P05/P50/P95 和跨度，有对齐参考版时提供跨度变化量。lab 返回 Lab 均值和标准差；saturation 返回 HSV 饱和度均值和 P95；gray_histogram 返回灰度五档及暗亮端分位数；channel_endpoints 返回 RGB 达到0或255的情况。",
    ].join("\n"),
    inputSchema: z.object({ regions: z.array(z.object({
      x: z.number().int().nonnegative(), y: z.number().int().nonnegative(),
      width: z.number().int().positive(), height: z.number().int().positive(),
      name: z.string().optional(),
      select: z.array(z.enum(["hue", "lightness", "lab", "saturation", "gray_histogram", "channel_endpoints"])).min(1),
    })).min(1) }),
    execute: async ({ regions }) => {
      const current = await queryColorRegions(report, regions);
      const selected = regions.map((region, index) => ({ region, index }))
        .filter(({region, index}) => region.select.includes("lightness") && current.regions[index]?.ok);
      const reference = alignedReference?.color.data;
      const size = report.color.data?.image_size;
      if (!selected.length || !alignedReference?.color.ok || !reference?.image_sha256 ||
          !size || reference.image_size?.width !== size.width || reference.image_size?.height !== size.height ||
          !report.reference_version || report.reference_version !== (alignedReference.haze?.data?.version ?? reference.image_sha256))
        return current;
      try {
        const previous = await queryColorRegions(alignedReference,
          selected.map(({region}) => ({ ...region, select: ["lightness"] })));
        return { ...current, reference_version: report.reference_version, changes: selected.map(({index}, i) => ({
          region: current.regions[index].region,
          lightness_span_delta: previous.regions[i].ok
            ? current.regions[index].lightness.span - previous.regions[i].lightness.span : null,
        })) };
      } catch (error) {
        return { ...current, reference_error: error instanceof Error ? error.message : String(error) };
      }
    },
  });
}
