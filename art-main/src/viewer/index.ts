import { spawn } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import sharp from "sharp";

export interface ViewerRegion {
  name?: string;
  x: number;
  y: number;
  width: number;
  height: number;
}
type Data = Record<string, any>;
type Result = { ok: boolean; data?: Data; error?: string };
export type ViewerBackend = (
  backend: "color" | "icaa" | "haze",
  request: Data,
) => Promise<Data>;
export interface ViewerReport {
  schema_version: string;
  image_path: string;
  color: Result;
  aesthetics: Result;
  haze?: Result;
  reference_version?: string;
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
  profileContent?: string,
): Promise<ViewerReport> {
  const globalColor = capture(() => run("color", { operation: "analyze", image_path: imagePath }));
  const [color, haze, aesthetics] = await Promise.all([
    globalColor,
    capture(async () => run("haze", {
      operation: "analyze", image_path: imagePath,
      regions: regions.length && (await globalColor).ok ? regions : [],
      profile_sha256: profileContent === undefined ? null : createHash("sha256").update(profileContent).digest("hex"),
    })),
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
      name: name ?? `(${region.x}, ${region.y})`,
      result: !color.ok ? { ok: false, error: "Global color measurement failed for this version" } : await capture(() =>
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
    haze,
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
  profileContent?: string,
): Promise<ViewerReport> {
  const root =
    process.env.VIEWER_ROOT ??
    fileURLToPath(new URL("../../../", import.meta.url));
  const imagePath = `${previewPath}.viewer.png`;
  const temporary = imagePath + "." + randomUUID();
  try {
    await sharp(previewPath)
      .rotate()
      .resize({ width: 1600, height: 1600, fit: "inside", withoutEnlargement: true })
      .withIccProfile("srgb")
      .png()
      .toFile(temporary);
    await fs.promises.rename(temporary, imagePath);
  } finally {
    await fs.promises.rm(temporary, { force: true });
  }
  return analyzePreparedViewer(imagePath, root, regions, profileContent);
}

function runHaze(root: string, request: Data) {
  return runPython(process.env.HAZE_INSPECTOR_PYTHON ?? process.env.COLOR_INSPECTOR_PYTHON ?? "python",
    path.join(root, "haze-inspector/cli.py"), request);
}

export function queryColorRegions(report: ViewerReport, regions: (ViewerRegion & { select: string[] })[],
  root = process.env.VIEWER_ROOT ?? fileURLToPath(new URL("../../../", import.meta.url))) {
  const measurement = report.color.data;
  if (!report.color.ok || !measurement?.image_sha256)
    throw new Error("Current global color measurement required for region queries");
  return runPython(process.env.COLOR_INSPECTOR_PYTHON ?? "python", path.join(root, "color-inspector/cli.py"), {
    operation: "query_regions", image_path: report.image_path, image_sha256: measurement.image_sha256,
    image_size: measurement.image_size, regions,
  });
}

export function queryHazeRegions(report: ViewerReport, regions: ViewerRegion[],
  root = process.env.VIEWER_ROOT ?? fileURLToPath(new URL("../../../", import.meta.url))) {
  if (!report.color?.ok) throw new Error("Global color measurement required for this version");
  if (!report.haze?.ok) throw new Error("No transmission map available for this version");
  const data = report.haze.data!;
  return runHaze(root, { operation: "query", store: data.store, version: data.version, regions,
    image_path: report.image_path, image_sha256: data.image_sha256 });
}

export async function analyzePreparedViewer(
  imagePath: string,
  root = process.env.VIEWER_ROOT ?? fileURLToPath(new URL("../../../", import.meta.url)),
  regions: ViewerRegion[] = [],
  profileContent?: string,
  referenceVersion?: string,
): Promise<ViewerReport> {
  imagePath = path.resolve(imagePath);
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
    (backend, request) => backend === "haze" ? runHaze(root, request) :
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
    profileContent,
  );
  report.reference_version = referenceVersion;
  const reportPath = imagePath.endsWith(".viewer.png")
      ? imagePath.slice(0, -4) + ".json"
      : imagePath + ".viewer.json";
  const temporary = reportPath + "." + randomUUID();
  try {
    await fs.promises.writeFile(temporary, JSON.stringify(report, null, 2));
    await fs.promises.rename(temporary, reportPath);
  } finally {
    await fs.promises.rm(temporary, { force: true });
  }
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
weighted_hue（全图加权色相）：先求每个像素的 HSV 色相，再按 8 位 RGB 通道差 (max−min)/255 求圆周平均。hsv_circular_mean_deg 与局部 hue 同口径，范围 [0°,360°)。concentration 表示加权方向的一致程度；valid_pixel_ratio 仅表示通道差 ≥8 的面积比例。全灰或方向抵消时角度为 null。混合区域的平均方向可能对应图中没有的颜色。
mean_rgb_hsv（全图平均色块）：先对预览图的 sRGB 三个通道分别取平均，再将这个色块转为 HSV。hue_deg 是色块的色相角，saturation 和 value 是该色块的饱和度和明值（0–1）。当 saturation 为 0 时 hue_deg 为 null，接近 0 时角度对微小色差敏感。hsv_saturation_mean 则是各像素饱和度的平均。判断局部偏色时应结合预览并按需框选。
channel_endpoints: proportions of pixels with any/all RGB channels at 0 or 255 in the rendered preview.
region: measured rectangle in analysis-image pixels; an empty regions list means whole-image analysis only.
haze.transmission: 本版预览的透射率估计 P10/P50/P90，范围 0–1。较低表示算法估计雾影响较强。雪面、云、白墙会干扰估计。仅凭整图分位数无法定位山体，也不能判断调整是否更好看。
测量说明：Lab L* 在 0–100 间表示感知明度，与 0–255 的加权灰度量程不同。lab_std 表示区域内数值的分散程度，不记录亮暗的位置。HSV 饱和度越接近 1，颜色越饱和。
ok/error: backend execution status.
${summaries.length ? summaries.join("\n") + "\n" : ""}${JSON.stringify(report, (key, value) => (key === "aesthetics" || key === "limitations" || key === "histogram_summary" ? undefined : value), 2)}`;
}
