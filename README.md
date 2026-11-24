# AI 修图项目 · 文件地图

这个工作区的修图程序在 [art-main/](art-main/)。它读取 RAW 照片，生成预览，把预览和画面分析交给模型，再用模型给出的 PP3 参数调用 RawTherapee 渲染。第一次运行请看[主程序中文使用说明](art-main/README.zh-CN.md)。

## 按任务找入口

| 我想做什么 | 从哪里开始 |
| --- | --- |
| 跑一次修图，查命令怎么写 | [主程序中文 README](art-main/README.zh-CN.md)；[命令行入口 bin.ts](art-main/src/bin.ts) |
| 看旧成片，核对当时怎么调的 | [运行结果 output/](art-main/output/)。逐轮运行先看该次目录的 `selected-preview.jpg`，再看 `selected.pp3` 和 `run.json`；保留的 `*.response.txt` 是模型当轮的原始回答。 |
| 修改修图提示词 | [版本说明](art-main/docs/prompt-versions.md)；[v2 clear 的目标与评审提示](art-main/src/prompts-v2.ts)；[原有预设与共享工具说明](art-main/src/prompts.ts) |
| 查模型能改哪些参数、说明还缺什么 | [PP3 工具说明覆盖表](art-main/docs/pp3-tool-coverage.md)。默认开放章节在 [constants.ts](art-main/src/constants.ts)，实际发给模型的字段说明在 [prompts.ts](art-main/src/prompts.ts)。 |
| 查看“修一次、看结果、再决定”的流程 | [逐轮修图 review-run.ts](art-main/src/ai-generation/review-run.ts)，负责生成候选预览、调用模型和保存选中的版本。 |
| 查 viewer 怎么看颜色、怎么算评分 | 先看 [viewer 接入说明](art-main/docs/viewer.md)。[color-inspector](color-inspector/README.md) 做颜色测量；[aesthetic-assessors](aesthetic-assessors/README.md) 放审美评分工具。 |
| 找修图时用的 40 条风格参考 | [darkroom-finish 条目原文 catalog.json](art-main/knowledge/darkroom-finish/catalog.json) |
| 查 RawPedia 或色彩科学教材 | 从[教材总目录](knowledge-base/textbook/README.md)进入，也可直接看 [RawPedia 索引](knowledge-base/textbook/rawpedia/INDEX.md)或[《The Dimensions of Colour》](knowledge-base/textbook/the-dimensions-of-colour/README.md)。书放在这里不代表每轮修图都会读取。 |
| 查蒙版工具的实现与限制 | [Locallab 使用说明](art-main/docs/locallab.md)和[实现说明](art-main/docs/locallab-implementation.md) |

## 工作区结构

```text
ai-edit-photos/
├─ art-main/              修图主程序，有自己的中英文 README
│  ├─ src/                程序源码；修改流程、提示词和工具说明从这里入手
│  ├─ docs/               工具覆盖表、提示词版本、viewer、蒙版说明
│  ├─ knowledge/          主程序配套的知识条目
│  ├─ input/、examples/   输入与示例；根目录也放有测试用 RAW
│  ├─ output/             各次修图的成片、参数、预览和运行记录
│  ├─ src/__tests__/      自动化测试源码
│  └─ dist/               源码编译后的运行文件
├─ color-inspector/       颜色测量组件；cli.py 是独立调用入口
├─ aesthetic-assessors/   审美评分组件，含 icaa/ 和 hpsv3/
├─ knowledge-base/        教材、知识提取记录及验证资料
│  └─ textbook/           RawPedia、色彩科学和调色教材
├─ photo-color-research/  调色研究笔记、案例和方法整理
├─ DSC02613.ARW           孤树雪景测试原片
├─ DSC02691.ARW           川西山谷测试原片
└─ DSC08050.ARW           人物测试原片
```

**其他目录和散落的文档**：根目录的 `plan.md`、`visual_choice.md`、`agent3-kb-guided-mode.md` 和 `darkroom-finish参考.md` 是专题文档。`.backup/` 存备份记录，`tmp/` 存临时检查材料，`node_modules/` 和 `art-main/node_modules/` 属于工具或依赖目录。`art-main/test-output/`、`test-temp/` 用于测试产物。`extracted/` 当前为空；`travel-atlas/` 单独存放，日常查看修图源码从 `art-main/src/` 进入即可。
