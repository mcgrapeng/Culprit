/**
 * 变更时间线的时间分桶 —— 纯函数，无 DOM、无图表库。
 *
 * ## 这一页缺什么
 *
 * 时间线原来只有一条倒序列表，每行写着相对时间（「3 分钟前」）。读者能
 * 知道「刚才发生过什么」，但答不出两个问题：
 *
 * 1. **哪一段时间是密集的。** 392 条事实平铺在一条列表里，而真正要看的
 *    是「这批 Pod 在 14:02–14:05 之间一起起来的」——那 3 分钟里可能有 60
 *    条事实，其余时间一条都没有。列表把「密集」和「零星」渲染得一样重。
 * 2. **三类事实的对照。** `event`（事件）/ `rollout`（滚动更新）/ `container_start`
 *    （容器启动）混在一条列表里，读者看不出「这批 Pod 是同时起的」。
 *
 * ## 为什么不画成图表库
 *
 * `PhaseBar.vue` 与 `RestartList.vue` 各自留了一条书面理由拒绝图表库
 * （后者还记着一次真实教训：bar chart 画完之后该比较的东西比不出来）。
 * 这里要画的是几十根柱子加一根刻度轴 —— 同样是「一堆矩形 + 语义色 token」，
 * 所以手绘，与那两个组件同一套做法。
 *
 * ## 分桶口径
 *
 * 时间桶的**宽度是自适应的**：按数据实际跨越的时间与桶数，算出一个「好看」
 * 的步长（1m / 5m / 15m / 1h / 6h / 1d …），然后所有桶对齐到那个步长。
 * 固定步长会在两种场景下出错：数据只跨 5 分钟时用 1h 桶会挤成一格；
 * 数据跨 30 天时用 1m 桶会画出上万个空桶。
 *
 * **桶是左闭右开**（`[start, end)`），所以一条恰好落在桶边界上的事实不会
 * 同时算进两个桶 —— 边界重复会让那一个桶虚高一格。
 */

import type { TimelineFactOut } from '@/api/types'

/** 时间线事实的三种来源。 */
export type TimelineKind = 'event' | 'rollout' | 'container_start'

/** 一个时间桶。 */
export interface DensityBucket {
  /** 桶起点（ISO）。 */
  at: string
  /** 这一桶里的事实条数（全部来源合计）。 */
  total: number
  /** 按来源分的条数。 */
  byKind: Record<TimelineKind, number>
}

/**
 * 步长档位：从最细到最粗。
 *
 * 档位比「1m / 5m / 15m / 1h」细：真实集群的事件常常**挤在一两分钟里**
 * （一批 Pod 同时被杀掉、一次滚动更新触发几十个 Pod 重启），而同一页上
 * 还散着几小时前的一条发布。步长太粗时，那一分钟的 30 条事件会挤成
 * 一根柱子 —— 密度图最该说清的事（「哪一段挤」）反而说不清。
 */
const STEP_MS = [
  60_000, // 1 分钟
  2 * 60_000, // 2 分钟
  5 * 60_000, // 5 分钟
  10 * 60_000, // 10 分钟
  15 * 60_000, // 15 分钟
  30 * 60_000, // 30 分钟
  60 * 60_000, // 1 小时
  3 * 60 * 60_000, // 3 小时
  6 * 60 * 60_000, // 6 小时
  12 * 60 * 60_000, // 12 小时
  24 * 60 * 60_000, // 1 天
  7 * 24 * 60 * 60_000, // 7 天
]

/**
 * 目标桶数。
 *
 * 目标是**让数据密的那一段能被分开**，而不是把整个跨度摊平。摊平的代价
 * 是：跨度 6.5 小时、其中 30 条事件挤在头 10 分钟时，用「跨度 / 48」会
 * 选到 15 分钟的步长，那 30 条挤进一根柱子，右边 80% 的轴空着 —— 读者
 * 看到的是「左边一根高的、右边一排细的」，密的那段到底多密读不出来。
 */
const TARGET_BUCKETS = 240

/**
 * 桶数上限：一条几百字节的 DOM 节点就是一根柱子。
 *
 * 240 根柱子对浏览器不算什么 —— 同一个页面上那 200–500 行的列表才是
 * 真正的 DOM 大头，而它已经在那儿了。
 */
export const MAX_BUCKETS = 360

/**
 * 选一个步长。
 *
 * 口径：**让跨度装进 `bucketCount` 个桶**，然后向上取到最近的档位。
 * 向上取（而不是就近取）是为了不画出一堆几乎空的桶 —— 一个 5 分钟跨度的
 * 数据用 1 分钟桶是对的，用 15 秒桶就是 20 个空桶。
 *
 * **这个函数把参数当「跨度」看。** 要「至少这么粗」的时候别用它 ——
 * 那会把参数除以桶数（30 分钟 → 1 分钟），得到的步长比要求细得多。
 * 「至少这么粗」用 `atLeastStepMs`。
 */
export function chooseStepMs(spanMs: number, bucketCount = TARGET_BUCKETS): number {
  if (spanMs <= 0) return STEP_MS[0]!
  const wanted = spanMs / Math.max(1, bucketCount)
  for (const step of STEP_MS) {
    if (step >= wanted) return step
  }
  return STEP_MS[STEP_MS.length - 1]!
}

/** 至少这么粗的步长（向上取到最近的档位）。 */
export function atLeastStepMs(minMs: number): number {
  for (const step of STEP_MS) {
    if (step >= minMs) return step
  }
  return STEP_MS[STEP_MS.length - 1]!
}

/**
 * 选步长：**既要摊得开跨度，又不能把事实拆散到不同的桶里**。
 *
 * ## 两个约束，缺一不可
 *
 * 1. **跨度摊得开** —— 步长不能太粗，否则几十条挤在一起的事件并成一根
 *    柱子，密度图最该说清的事（「哪里挤、挤多狠」）反而说不清。
 * 2. **事实不被拆散** —— 步长不能太细，否则均匀分布的数据会变成一排
 *    每桶一条的栅栏（60 条各隔 10 分钟的事实 → 60 根等高细柱），什么
 *    形状都读不出来。
 *
 * 只看跨度会栽在突发数据上（真实集群最常见的形状：一次滚动更新把几十个
 * Pod 一起杀掉，那几十条事件挤在十几秒里，而几小时前还有一条孤零零的
 * 发布记录）。只看间隔会栽在均匀数据上。
 *
 * ## 口径
 *
 * `step = max(跨度摊得开的步长, 中位间隔 × 3)`
 *
 * - **跨度摊得开的步长**：跨度 / 目标桶数，向上取到最近的档位。
 * - **中位间隔 × 3**：中位数取相邻事实间隔的中位数 —— 它落在「典型的那
 *   一堆」里。乘 3 是因为每桶装三四条事实，读者看到的是**形状**（一片
 *   高、一片平），而不是一排等高细柱。
 * - 取 **max** 而不是 min：细到把事实拆散，比粗到把突发并起来更糟 ——
 *   后者至少还看得出「这段有东西」，前者得到的是一排看不出所以然的栅栏。
 *
 * 桶数还有上限（`MAX_BUCKETS`）：超了就**把步长调粗**，而不是把多出来的桶
 * 连同里面的事实一起砍掉 —— 砍掉就是一条关于集群的假话。
 */
export function chooseStepFor(times: readonly number[], bucketCount = TARGET_BUCKETS): number {
  if (times.length === 0) return STEP_MS[0]!
  const min = Math.min(...times)
  const max = Math.max(...times)
  const spanStep = chooseStepMs(max - min, bucketCount)

  if (times.length < 2) return spanStep

  const sorted = [...times].sort((a, b) => a - b)
  const gaps: number[] = []
  for (let i = 1; i < sorted.length; i += 1) {
    gaps.push(sorted[i]! - sorted[i - 1]!)
  }
  gaps.sort((a, b) => a - b)
  const medianGap = gaps[Math.floor(gaps.length / 2)]!

  const denseStep = atLeastStepMs(medianGap * 3)

  return Math.max(spanStep, denseStep)
}

/**
 * 把时间戳对齐到步长边界。
 *
 * 用 UTC 的 epoch 对齐而不是本地时区的整点 —— 整点对齐会因时区偏移
 * 产生半桶错位（东八区偏移 8 小时，不是 24 的整数倍），边界上的事实会
 * 落到两个桶里。
 */
function floorToStep(ms: number, stepMs: number): number {
  return Math.floor(ms / stepMs) * stepMs
}

/**
 * 把事实流分成时间桶。
 *
 * **无时间戳的事实不进桶** —— `undated` 由后端单独报，前端不重复计数，
 * 也不假装它们发生在某个时刻。
 */
export function bucketTimeline(
  facts: readonly TimelineFactOut[],
  bucketCount = TARGET_BUCKETS,
): { buckets: DensityBucket[]; stepMs: number; startMs: number; endMs: number } | null {
  const times: number[] = []
  const kinds: TimelineKind[] = []
  for (const f of facts) {
    const t = Date.parse(f.at)
    if (!Number.isFinite(t)) continue
    times.push(t)
    kinds.push(f.kind as TimelineKind)
  }
  if (times.length === 0) return null

  const min = Math.min(...times)
  const max = Math.max(...times)
  let stepMs = chooseStepFor(times, bucketCount)

  // **桶数上限不能靠「少分几个桶」来达成。**
  //
  // 步长选得细（为了分开密集段）时，跨度需要的桶数可能超过 MAX_BUCKETS。
  // 早先的做法是把桶数截到上限，于是超出部分的事实**被悄悄丢掉** ——
  // 那是一条关于集群的假话（读者数了数密度条上的总数，与列表对不上）。
  //
  // 正确的做法是：**要粗就粗到底** —— 桶太多时把步长调粗，让整个跨度
  // 装进 MAX_BUCKETS 个桶，而不是截断。
  const spanMs = max - min
  const coarse = Math.ceil(spanMs / MAX_BUCKETS)
  if (coarse > stepMs) {
    stepMs = atLeastStepMs(coarse)
  }

  const startMs = floorToStep(min, stepMs)
  // 末桶是**右开**的：`max` 恰好落在桶边界上时，它属于下一个桶。
  const endMs = floorToStep(max, stepMs) + stepMs

  const slotCount = Math.max(1, Math.ceil((endMs - startMs) / stepMs))
  const slots: DensityBucket[] = Array.from({ length: slotCount }, () => ({
    at: new Date(startMs).toISOString(),
    total: 0,
    byKind: { event: 0, rollout: 0, container_start: 0 },
  }))

  for (let i = 0; i < times.length; i += 1) {
    const idx = Math.floor((times[i]! - startMs) / stepMs)
    const slot = slots[idx]
    if (!slot) continue
    slot.total += 1
    const kind = kinds[i]!
    if (kind in slot.byKind) slot.byKind[kind] += 1
  }

  return { buckets: slots, stepMs, startMs, endMs }
}

/**
 * 桶密度的高度比例（0–1）。
 *
 * 按**最大值**归一，而不是按总数 —— 密度图要看的是「哪一段最挤」，绝对
 * 值不重要。按总数归一会让一条只有 3 条事实的轴看起来和一条 300 条的轴
 * 一样平。
 *
 * 全部为 0 时返回全 0（不是全 1，也不是 NaN）。
 */
export function bucketHeights(buckets: readonly DensityBucket[]): number[] {
  const max = buckets.reduce((m, b) => Math.max(m, b.total), 0)
  if (max <= 0) return buckets.map(() => 0)
  return buckets.map((b) => b.total / max)
}
