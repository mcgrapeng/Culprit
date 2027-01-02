/**
 * 用量图的轴配置。
 *
 * ## 为什么值轴必须从 0 起
 *
 * 用量条从 0 起是**事实**：一根从「最小值」起的条会把 0.5 核画得跟 5 核
 * 一样长，而读者要回答的问题是「它占了自己额度的多少」（DESIGN.md 的
 * The Usage Is Not A Signal Rule）。
 *
 * **显式写出来，不靠 uPlot 的默认值** —— auto range 的行为会随版本变，
 * 而这条规则是界面契约的一部分。
 *
 * ## 为什么 scale 的 key 按序号命名
 *
 * series 的 `label` 是给人看的文案（`CPU` / `内存`，会随语言变），而
 * scale key 是给代码用的标识符。按序号命名（`s0` / `s1`）让两者解耦：
 * 改文案不会动到 scale。
 */
import type uPlot from 'uplot'

export const USAGE_SCALES: uPlot.Scales = {
  // 类目轴：类目是节点名 / 容器名，不是时间。
  x: { time: false },
  s0: { range: [0, null] },
  s1: { range: [0, null] },
}
