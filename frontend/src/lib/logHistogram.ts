/**
 * 按**时间**分桶的日志量直方图 —— 「尖峰在哪一分钟」。
 *
 * ## 为什么需要它
 *
 * 面板里已经有一条「严重度分布条」（`LogViewer` 的 `severityStrip`），但那一条
 * 是按**滚动像素**分桶的：它回答「错误散在屏幕的哪一段」，不回答「错误集中在
 * 哪一分钟」。值班时第一个问题是后者 —— 拉 5000 行自己翻是最后才做的事。
 *
 * 聚合日志页的轴是按时间升序的行；给它一个分桶计数，就能一眼看出尖峰，
 * 点一下跳到那一刻。
 *
 * ## 三条口径
 *
 * 1. **桶边界是等宽时间**（`span / buckets`），不是等宽行数。等宽行数会把
 *    尖峰平摊成一条直线（桶里有更多行只是因为它更长）。
 * 2. **无法解析时间戳的行不进任何桶** —— 不猜它的时间。它们计入 `unparsed`，
 *    由调用方决定要不要说。
 * 3. **空桶保留**（`count: 0`）。空桶是「这段时间没有日志」这个事实；
 *    丢掉空桶会让两次尖峰看起来挨在一起。
 */
export interface TimeBucket {
  /** 桶起点（毫秒 epoch，含）。 */
  start: number
  /** 桶终点（毫秒 epoch，不含）。 */
  end: number
  /** 桶内全部行数。 */
  count: number
  /** 桶内 error 及以上的行数（error / critical / fatal / alert / emergency）。 */
  errors: number
  /** 桶内第一行在输入数组里的下标（没有行时为 -1）。 */
  firstIndex: number
}

export interface TimeHistogram {
  buckets: TimeBucket[]
  /** 最早 / 最晚一行的时间（毫秒 epoch）；没有可解析的行时都是 0。 */
  min: number
  max: number
  /** 时间戳解析不了、没有进任何桶的行数。 */
  unparsed: number
  /**
   * 桶里的 `errors` 是真数吗？
   *
   * 页面级直方图（实时面板、聚合页）是**自己数**当前可见的行 —— 错误数
   * 是真的。后端分桶统计（历史检索的整个范围分布）**数不出错误数**：
   * 要按级别分组就得知道每个集群把级别写在哪个字段里，而级别字段名没有
   * 统一约定（很多集群只把它写在正文里）。所以那种图**不报错误数** ——
   * 报 0 是说谎（不是「没有错误」，是「没算」）。
   *
   * 缺这个字段时按「不知道」处理（不说错误数）—— 宁可少说，不可说错。
   */
  errorsKnown: boolean
}

export interface HistogramRow {
  timestamp: string
  severity?: string | null
}

const ERROR_SEVERITIES: Record<string, true> = {
  error: true,
  err: true,
  critical: true,
  fatal: true,
  alert: true,
  emergency: true,
}

/** 默认桶数。40 在 800px 宽上每桶 20px —— 够粗（不闪）也够细（看得出尖峰）。 */
export const DEFAULT_BUCKETS = 40
/** 纯计算不替调用方决定粒度：1 也照做（UI 层自己选 40）。 */
export const MIN_BUCKETS = 1
export const MAX_BUCKETS = 80

export function isErrorRow(severity: string | null | undefined): boolean {
  return ERROR_SEVERITIES[(severity ?? '').toLowerCase()] === true
}

/**
 * 把行按时间切成等宽桶。
 *
 * `bucketCount` 给了就按它切（夹到 [1, MAX_BUCKETS]）；不给就用
 * `DEFAULT_BUCKETS`。时间跨度为 0（全部同一瞬间，或只有一行）时退成 1 个桶
 * —— 仍然如实报「这些行都在这一刻」。
 */
export function buildTimeHistogram(
  rows: ReadonlyArray<HistogramRow>,
  bucketCount: number = DEFAULT_BUCKETS,
): TimeHistogram {
  const n = Math.max(MIN_BUCKETS, Math.min(MAX_BUCKETS, Math.floor(bucketCount) || DEFAULT_BUCKETS))
  let min = Infinity
  let max = -Infinity
  let unparsed = 0
  const stamps: number[] = new Array(rows.length)
  for (let i = 0; i < rows.length; i++) {
    const t = Date.parse(rows[i]!.timestamp)
    if (Number.isNaN(t)) {
      stamps[i] = NaN
      unparsed++
      continue
    }
    stamps[i] = t
    if (t < min) min = t
    if (t > max) max = t
  }
  if (!Number.isFinite(min) || !Number.isFinite(max)) {
    return { buckets: [], min: 0, max: 0, unparsed, errorsKnown: true }
  }

  const span = max - min
  const count = span === 0 ? 1 : n
  const width = span === 0 ? 1 : span / count
  const buckets: TimeBucket[] = Array.from({ length: count }, (_, b) => ({
    start: min + b * width,
    end: min + (b + 1) * width,
    count: 0,
    errors: 0,
    firstIndex: -1,
  }))

  for (let i = 0; i < rows.length; i++) {
    const t = stamps[i]!
    if (Number.isNaN(t)) continue
    // 最后一行的时间正好等于 max 时按公式会落到 count 之外 —— 夹回最后一桶。
    const b = span === 0 ? 0 : Math.min(count - 1, Math.floor((t - min) / width))
    const bucket = buckets[b]!
    bucket.count++
    if (isErrorRow(rows[i]!.severity)) bucket.errors++
    if (bucket.firstIndex < 0) bucket.firstIndex = i
  }

  return { buckets, min, max, unparsed, errorsKnown: true }
}

/**
 * 一个桶在 UI 里的高度比例（0..1）。
 *
 * **平方根**而不是线性：一次尖峰（100 行）配上一堆 1 行的桶时，线性刻度会把
 * 那堆 1 行压成 1px 的地板 —— 而那堆 1 行常常正是「故障开始前正常」的证据。
 * 平方根让 1/100 仍然看得见（√1/√100 = 0.1），同时保住尖峰的相对次序。
 */
export function bucketHeight(bucket: TimeBucket, maxCount: number): number {
  if (maxCount <= 0 || bucket.count <= 0) return 0
  return Math.sqrt(bucket.count) / Math.sqrt(maxCount)
}

/** 桶里 error 占比在**可见高度内**的比例（用于给柱子底部的红色段定高）。 */
export function errorShare(bucket: TimeBucket): number {
  if (bucket.count <= 0) return 0
  return Math.min(1, bucket.errors / bucket.count)
}
