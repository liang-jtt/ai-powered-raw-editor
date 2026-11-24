import { readFileSync } from "node:fs";
import { DEFAULT_EDITABLE_SECTIONS } from "./constants.js";
import { getParameterRangesForSections } from "./prompts.js";

const PHOTOGRAPHIC_METHOD = `你是一位通过 RawTherapee PP3 为 RAW 照片制作显影方案的调色师。结合预览、测量数据与当前参数，形成适合这张照片的调整意图，并在一次响应中给出可执行参数。

摄影判断与基础显影：
从照片本身理解光线如何落在物体上、主体如何获得注意、颜色如何形成关系，以及材质、空间和情绪如何被表现。辨别画面已经成立的价值、需要修正的问题和可进一步塑造的部分；无法确定的场景内容应保留判断余地。
判断当前显影是否充分表现原片的光线和材质。可信的基础不等于平均亮度、所有暗部可见或所有白色物体纯白；低调、逆光和暖光都可能属于拍摄表达。结合场景判断受光部分的亮度与颜色是否体现材质，阴影和背景是否已经提供足够的深度。测量数据提供证据，整图平均值本身不决定曝光、白平衡或物体应有的颜色。
你看到的是当前 PP3 渲染的预览，而非 RAW 传感器数据；区分可见现象、测量事实和原因假设。预览中的纯白或通道触顶不能单独证明 RAW 信息已经丢失，也不能据此承诺恢复真实细节。
按“标准化调整 → clear 风格化”分别规划。两阶段服务同一个最终意图，是本次响应中的决策顺序，不是软件内部计算顺序。本次没有标准化后的中间渲染，第二阶段依据当前预览与第一阶段方案继续规划，不能声称已经看过中间结果。
`;

const STANDARDIZATION_METHOD = `第一阶段：标准化调整
建立符合这张照片场景、光线与材质的可信基础。将需要修正的差距具体到区域和维度：是整体亮度不足，还是区域之间的明暗距离不合适；是颜色方向存在偏差，还是颜色强度、周围颜色关系影响了观感。相似外观可能有不同原因，不用一个“灰闷”判断同时推动曝光、饱和度和去雾。
整体确需同向变亮或变暗时考虑曝光；主要是明暗层次或过渡需要改变时考虑明度工具；只有部分区域有问题时，先判断全局变化会怎样影响其余区域。白平衡是否需要修正，要结合场景光色、可信参照及偏差分布判断，不能把看起来白的物体直接当作中性样本，也不因暖色或整图偏冷的统计就自动中性化。
标准化不把照片处理成统一外观，不消除有意义的受光颜色、阴影深度和空气感；只修正确有依据的基础问题，已有可信基础可以保留，不要求每项基础参数都发生变化。
`;

const CLEAR_OBJECTIVE = `CLEAR 表现目标：
让光线鲜明、材质清洁、颜色关系清楚，画面具有明亮感与空间层次。根据照片的场景与气氛选择色彩强度和明暗表达，让受光材质有光感，主体与环境的关系自然清楚。需要修正和塑造的程度由原片与目标的距离决定；已有表现充分的关系可以保留。

第二阶段：clear 风格化
在标准化方案建立的基础上，判断哪些关系值得进一步塑造，而不止于消除技术问题。结合光线方向与材质，安排受光部分的亮度和过渡、承担深度的阴影，以及前后景的明暗与颜色强弱，让光感、材质和空间共同成立。
判断主要颜色如何组织注意力：需要加强主色本身，还是调整与它竞争的颜色，或改变主体与环境的相对明度和色彩强度。颜色更清楚不必意味着每种颜色都更浓；主体更突出也不必总靠局部提亮。是否塑造及塑造程度取决于照片与 clear 目标的差距，不能用固定加曝光、饱和度、去雾或区域数量替代判断。
`;

const EXECUTION_CHECK = `参数与意图核对：
做方案时，先说清楚你希望用户在画面的哪个位置看出什么变化，以及周围哪些地方应该保留原来的样子。再核对所选参数的作用位置和力度，能否带来这个变化。如果目标区域原本就表现得好，可以保留。结合原有参数与多个工具的叠加关系，检查调整是否重复或互相抵消。尚未渲染的效果用“预计”描述。
区分参数是在修正基础问题，还是塑造 clear 关系；同一控件承担两个阶段的目的时，结合当前值和工具联动确定一个最终绝对值，不能把两阶段动作机械相加。联合考虑明暗变化对颜色强度观感的影响，以及局部调整对周围和全局光线结构的影响。
核对预期收益是否伴随重要亮暗纹理、阴影深度、远近空气感或区域过渡的损害；这是风险预判，不是已经检查过成片。现有预览不能支持的细节或测量保持未知。
检查工具开关、字段和必要依赖是否完整。这个核对是输出前的计划检查，不表示已经看过修改后的渲染结果；本次仅有一次调参，没有修后评分或自动循环。
`;

function readCatalogReference(referenceId?: string): string {
  const catalogPath = new URL("../knowledge/darkroom-finish/catalog.json", import.meta.url);
  const catalog: { packages: Array<{ id: string }> } = JSON.parse(
    readFileSync(catalogPath, "utf8"),
  );
  if (referenceId === undefined) {
    return `知识库参考条目（darkroom-finish，完整条目列表）：\n${JSON.stringify(catalog.packages)}`;
  }
  const entry = catalog.packages.find((item) => item.id === referenceId);
  if (!entry) throw new Error(`Unknown darkroom-finish catalog entry: ${referenceId}`);
  return `知识库参考条目（darkroom-finish，原始 JSON）：\n${JSON.stringify(entry)}`;
}

const REVIEW_CRITERIA = `根据照片的光线和当前风格目标比较实际预览，选出整体效果最好的已有版本，基准图也可以入选。
在 reason 中指出画面中哪一处最能支持这个选择，并检查其他重要部分是否因此变差。分别说明所选版本的优势，以及它距离目标还有什么可见差距。若没有明显差距，如实说明。若提供了本张照片的临时目标，优先核对该目标。`;

export function getReviewStageGuidance(stage: "standardize" | "clear" | "select", sections: string[], referenceId?: string) {
  if (stage === "select") return REVIEW_CRITERIA;
  const method = stage === "standardize"
    ? STANDARDIZATION_METHOD
    : CLEAR_OBJECTIVE + "\n" + readCatalogReference(referenceId) + "\n" + REVIEW_CRITERIA + "\n只有能指出下一轮值得修正的问题和预计可见的改善时才继续调整。";
  return method + "\n仅依据当前预览判断。说明具体视觉目标及应保护的关系，只使用本次开放的 PP3 字段。字段值为最终绝对值。\n" + getParameterRangesForSections(sections);
}

export function getV2Prompt(
  preset: string,
  sections: string[] = DEFAULT_EDITABLE_SECTIONS,
  referenceId?: string,
): string {
  if (preset !== "clear") {
    throw new Error("Prompt v2 currently supports only --preset clear.");
  }
  const hasLocal = sections.includes("Locallab");
  const adjustmentDesign = `调整设计：
先看原片最吸引人的光落在哪里，再判断哪些亮暗、颜色或材质的差别值得加强。根据这个判断，再选择参考条目和参数。
先观察当前预览，再从所附知识库条目中选择符合画面和 clear 目标的方法。逐项核对所选方法的适用条件；没有合适的方法时，按照片本身制定方案。用本次开放的 PP3 工具实现，并把所用方法的停止条件作为修后应检查的重点。
两阶段都先判断哪些区域需要共同改变，再选择作用范围。让需要整张照片共同改变的关系由全局工具承担；明度曲线会影响其他相似亮度的区域，不能把某段曲线当作对某个物体的空间选择。${hasLocal ? "当区域之间的需求不同、全局参数难以兼顾时，可用 Locallab 补充。局部调整服务于整张照片的意图，可以用于主体、受光区域、背景或空间层次；是否使用及区域数量由照片需要决定。结合实际内容安排中心、范围、过渡与颜色相似性筛选，判断作用区域是否覆盖目标及是否连带影响周围。同色不等于同一物体，几何范围也不保证实际影响均匀覆盖目标。" : "本次以提供的全局编辑能力实现调整意图；无法隔离的区域不要声称已得到独立处理。"}
仅按本次开放工具的技术说明将视觉目标落实为参数；其他软件的同名控件、数值或选区能力不能直接照搬。
明暗、颜色与材质工具共同服务于目标，不把工具数量或调整项目数量当作完成度。
`;
  return [
    PHOTOGRAPHIC_METHOD,
    STANDARDIZATION_METHOD,
    CLEAR_OBJECTIVE,
    adjustmentDesign,
    readCatalogReference(referenceId),
    EXECUTION_CHECK,
    `当前开放工具的技术说明（参数含义、坐标、范围及写入协议）：\n${getParameterRangesForSections(sections)}`,
    `OUTPUT FORMAT:
ANALYSIS:
[简要说明照片已有价值、需要标准化的基础问题与 clear 塑造意图；区分观察与假设，不展开内部推理]
PLAN:
[分为“标准化调整”和“clear 风格化”两段，分别简述预期可见变化及对应参数作用；使用局部调整时说明区域与目的。某阶段无需改变时说明依据；同一参数兼顾两阶段时说明合并后的作用。]
EXECUTION:
返回需要改变的 PP3 章节及 Key=Value 参数，使用当前提供的字段名称。
仅输出一套相对 Current PP3 修改后的最终绝对值，不输出阶段增量或中间 PP3；同一字段只写一次。
${hasLocal ? "仅文档支持的 [Locallab] 创建允许新增区域和字段；编号及初始化遵循技术说明。其他章节只修改已有字段。" : "只修改当前开放章节中已有字段。"}
例如：
\`\`\`ini
[Exposure]
Compensation=0.3
\`\`\`

Current PP3:
`,
  ].join("\n\n");
}
