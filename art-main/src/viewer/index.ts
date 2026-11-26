import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import sharp from "sharp";

export interface ViewerRegion {
  name: string;
  x: number;
  y: number;
  width: number;
  height: number;
}
type Data = Record<string, any>;
type Result = { ok: boolean; data?: Data; error?: string };
export type ViewerBackend = (
  backend: "color" | "icaa",
  request: Data,
) => Promise<Data>;
export interface ViewerReport {
  schema_version: string;
  image_path: string;
  color: Result;
  aesthetics: Result;
  regions: { name: string; result: Result }[];
}

async function capture(action: () => Promise<Data>): Promise<Result> {
  try {
    return { ok: true, data: await action() };
  } catch (error) {
    return {
      ok: false,
      error: error instanceof Error ? error.message : String(error),
    };
  }
}

export async function collectViewerData(
  imagePath: string,
  run: ViewerBackend,
  regions: ViewerRegion[] = [],
): Promise<ViewerReport> {
  const [color, aesthetics] = await Promise.all([
    capture(() =>
      run("color", { operation: "analyze", image_path: imagePath }),
    ),
    capture(async () => {
      const data = await run("icaa", {
        operation: "score",
        image_paths: [imagePath],
      });
      const row = data.scores?.[0];
      if (
        !row ||
        !Number.isFinite(row.score) ||
        !Number.isFinite(row.overall_score)
      ) {
        throw new Error("ICAA returned invalid scores");
      }
      return {
        ...data,
        scores_10: { color: row.score * 10, overall: row.overall_score * 10 },
      };
    }),
  ]);
  const regionalResults = [];
  for (const { name, ...region } of regions) {
    regionalResults.push({
      name,
      result: await capture(() =>
        run("color", {
          operation: "analyze",
          image_path: imagePath,
          region,
        }),
      ),
    });
  }
  return {
    schema_version: "1.0",
    image_path: imagePath,
    color,
    aesthetics,
    regions: regionalResults,
  };
}

function runPython(
  python: string,
  script: string,
  request: Data,
): Promise<Data> {
  return new Promise((resolve, reject) => {
    const child = spawn(python, [script], { windowsHide: true, shell: false });
    let output = "",
      errors = "",
      settled = false;
    const fail = (error: Error) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      child.kill();
      reject(error);
    };
    const timer = setTimeout(
      () => fail(new Error("Viewer backend timed out")),
      180000,
    );
    child.on("error", fail);
    child.stdin.on("error", fail);
    child.stdout.setEncoding("utf8").on("data", (chunk: string) => {
      output += chunk;
      if (output.length > 1024 * 1024)
        fail(new Error("Viewer report exceeds 1 MiB"));
    });
    child.stderr.setEncoding("utf8").on("data", (chunk: string) => {
      errors = (errors + chunk).slice(-8192);
    });
    child.on("close", (code) => {
      if (settled) return;
      try {
        const response = JSON.parse(output);
        if (code !== 0 || response.ok !== true)
          throw new Error(
            response.error?.message || errors || `Backend exited ${code}`,
          );
        settled = true;
        clearTimeout(timer);
        resolve(response.data);
      } catch (error) {
        fail(error instanceof Error ? error : new Error(String(error)));
      }
    });
    child.stdin.end(JSON.stringify(request));
  });
}

/** All region coordinates refer to the orientation-corrected analysis PNG. */
export async function analyzeViewer(
  previewPath: string,
  regions: ViewerRegion[] = [],
): Promise<ViewerReport> {
  const root =
    process.env.VIEWER_ROOT ??
    fileURLToPath(new URL("../../../", import.meta.url));
  const imagePath = `${previewPath}.viewer.png`;
  await sharp(previewPath)
    .rotate()
    .resize({
      width: 1600,
      height: 1600,
      fit: "inside",
      withoutEnlargement: true,
    })
    .withIccProfile("srgb")
    .png()
    .toFile(imagePath);
  return analyzePreparedViewer(imagePath, root, regions);
}

export async function analyzePreparedViewer(
  imagePath: string,
  root = process.env.VIEWER_ROOT ?? fileURLToPath(new URL("../../../", import.meta.url)),
  regions: ViewerRegion[] = [],
): Promise<ViewerReport> {
  const localPython = path.join(
    root,
    "aesthetic-assessors",
    ".venv-icaa",
    process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
  );
  const icaaPython =
    process.env.ICAA_PYTHON ??
    (fs.existsSync(localPython) ? localPython : "python");
  const colorPython = process.env.COLOR_INSPECTOR_PYTHON ?? "python";
  const report = await collectViewerData(
    imagePath,
    (backend, request) =>
      runPython(
        backend === "icaa" ? icaaPython : colorPython,
        path.join(
          root,
          backend === "icaa"
            ? "aesthetic-assessors/icaa/cli.py"
            : "color-inspector/cli.py",
        ),
        request,
      ),
    regions,
  );
  await fs.promises.writeFile(
    imagePath.endsWith(".viewer.png")
      ? imagePath.slice(0, -4) + ".json"
      : imagePath + ".viewer.json",
    JSON.stringify(report, null, 2),
  );
  return report;
}

function formatHistogram(scope: string, result: Result): string {
  const histogram = result.data?.histogram_summary;
  if (!result.ok || !histogram) return "";
  const pixels = result.data!.pixel_count;
  const percent = (count: number) => {
    const value = (100 * count) / pixels;
    return value > 0 && value < 0.01 ? "<0.01%" : `${Number(value.toFixed(2))}%`;
  };
  const bands = Object.entries<number>(histogram.gray_band_counts)
    .map(([band, count]) => `${band}：${percent(count)}`).join("｜");
  const endpoints = Object.entries({red: "红", green: "绿", blue: "蓝"})
    .map(([key, label]) => {
      const channel = histogram.channel_endpoint_counts[key];
      return `${label} 0：${percent(channel.at_0)}、255：${percent(channel.at_255)}`;
    }).join("｜");
  return `预览直方图｜${scope}｜8 位 sRGB，加权灰度 0–255
灰度区间是预览从暗到亮的五档；百分比是各档占本次测量像素的比例。P0.5/P99.5 是灰度排序后最暗/最亮 0.5% 的边界，单位为灰度级。通道端点记录各颜色分量达到 0 或 255 的像素比例，仅反映渲染预览。
灰度区间与像素占比：${bands}
暗端 P0.5：${Number(histogram.p0_5.toFixed(2))}｜亮端 P99.5：${Number(histogram.p99_5.toFixed(2))}
通道端点（占本测量区域像素）：${endpoints}`;
}

export function formatViewerForAI(report: ViewerReport): string {
  const summaries = [
    formatHistogram("整图", report.color),
    ...report.regions.map(({name, result}) => formatHistogram(name, result)),
  ].filter(Boolean);
  return `VIEWER MEASUREMENTS AND FIELD DEFINITIONS
lab_mean: [L*, a*, b*] average; L* is lightness, positive a* is redward and negative greenward, positive b* is yellowward and negative blueward.
lab_std: standard deviation of those three components.
lightness_percentiles: L* P05/P50/P95, describing darker, median and brighter parts of the measured distribution.
hsv_saturation_mean / hsv_saturation_p95: mean and 95th-percentile HSV saturation, range 0–1.
channel_endpoints: proportions of pixels with any/all RGB channels at 0 or 255 in the rendered preview.
ICAA score: predicted color-aesthetic rating; overall_score: predicted overall-aesthetic rating. Both use the original rating divided by 10. scores_10 restores the ten-point scale.
region: measured rectangle in analysis-image pixels; an empty regions list means whole-image analysis only.
测量说明：Lab L* 在 0–100 间表示感知明度，与 0–255 的加权灰度量程不同。lab_std 表示区域内数值的分散程度，不记录亮暗的位置。HSV 饱和度越接近 1，颜色越饱和。ICAA 评分是模型的审美估计，不能单独判断曝光或发灰。
ok/error: backend execution status.
${summaries.length ? summaries.join("\n") + "\n" : ""}${JSON.stringify(report, (key, value) => (key === "limitations" || key === "histogram_summary" ? undefined : value), 2)}`;
}
