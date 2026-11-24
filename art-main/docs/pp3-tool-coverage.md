# PP3 工具说明覆盖表

原表 14 个章节中，当前默认开放 11 个；其余 3 个保留在表中标明移除状态，以逐轮修图的调参请求使用的 `getParameterRangesForSections` 为准。下表区分字段可写、说明实际送达和经过渲染验证。所列缺项为实例，字段名取自本项目的 RawTherapee 5.13 基准 PP3。

| 章节 | 模型可见的说明 | 缺项或边界 |
| --- | --- | --- |
| Luminance Curve | 已有 Brightness、Contrast、Chromaticity、LCurve 和启用开关。本次增加 lhCurve、chCurve 的选色方式、控制点格式、过渡和复位方法 | 仍缺 aCurve、bCurve、ccCurve、hhCurve、LcCurve、ClCurve 等字段说明。色相取样与控制点的精确对应依赖输入与处理流程 |
| Exposure | 已说明 Curve、Curve2 的先后顺序、控制点格式和各自模式的颜色响应 | 示例覆盖线性复位与三次样条 |
| Local Contrast | 已有半径、强度、暗部及亮部系数说明，已追加 Enabled=true | 启用规则按章节生效 |
| Vibrance | 有 Pastels、Saturated、AvoidColorShift 说明 | 未交代 PSThreshold、PastSatTog 等字段如何影响滑块 |
| White Balance | 有 Setting、Temperature、Green 说明 | TemperatureBias、Equal 和自动模式附加字段缺说明 |
| Shadows & Highlights | 已有调节幅度、范围和半径说明，已追加 Enabled=true | Lab 模式仍缺单独说明 |
| Sharpening | 已按基准修正 EdgedetectionRadius、HalocontrolEnabled 和 HalocontrolAmount 的大小写 | 本轮只修正这三个键名 |
| Dehaze | 已有强度、深度、饱和度说明，已追加 Enabled=true | 启用规则按章节生效 |
| Color appearance | 已从默认开放列表移除 | 未添加专门说明；显式指定章节的机制保持原样 |
| RGB Curves | 已接入逐轮说明，包含启用、三个通道的曲线格式及 LumaMode 的两种行为 | 说明覆盖基准中的五个字段 |
| ColorToning | 逐轮模式按章节发送源码中已有的分区颜色与 Balance 说明 | 沿用原有说明范围，未覆盖所有 Method 及其独有字段 |
| ToneEqualizer | 已接入启用开关和 Band0 至 Band4 的分区用法 | 本地 RawPedia 的分区示例属于局部模块。全局基准另有 Band5、Pivot、Regularization，缺少可据此确认的详细用法 |
| Directional Pyramid Denoising | 已从默认开放列表移除 | 未添加专门说明；显式指定章节的机制保持原样 |
| Channel Mixer | 已从默认开放列表移除 | 未添加专门说明；显式指定章节的机制保持原样 |

## LH、CH 的依据

- 字段作用见[本地 RawPedia 的 Lab Adjustments](../../knowledge-base/textbook/rawpedia/content/Lab_Adjustments/index.md)。编码类型及四元组顺序见 [5.13 类型定义](https://github.com/RawTherapee/RawTherapee/blob/5.13/rtengine/flatcurvetypes.h)及[曲线读取实现](https://github.com/RawTherapee/RawTherapee/blob/5.13/rtengine/flatcurves.cc)。
- 本地核对用 5.13 CLI、合成 sRGB 色块和单字段 PP3。以 `0;` 为基准，逐次移动一个升高的控制点，比较各色块中心的渲染值。这个检查验证字段产生按色相区分的变化；色块结果不作为真实照片的调色目标。

## 本轮核对来源与验证边界

- [Exposure](../../knowledge-base/textbook/rawpedia/content/Exposure/index.md) 说明两条曲线及六种模式的颜色响应。5.13 CLI 将六种模式名分别写入 CurveMode 和 CurveMode2 后均按原名回写。
- [RGB Curves](../../knowledge-base/textbook/rawpedia/content/RGB_Curves/index.md) 说明普通与亮度模式。字段拼写对照 [5.13 基准 PP3](../output/snow-reference-debug/run-NImBed/original.pp3)。
- [RawPedia 的局部 Tone Equalizer 示例](../../knowledge-base/textbook/rawpedia/content/local_adjustments/index.md) 不能直接当作全局模块的写入协议。5.13 全局模块以中性灰阶图单独启用 Band0 至 Band4 时，正向调节的主要响应由暗向亮排列。Band5 在该输入下未观察到变化，不能据此断言对所有输入无效。
