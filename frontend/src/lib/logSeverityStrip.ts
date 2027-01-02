/**
 * 严重度分布条（minimap）的**刻度计算** —— 一屏几百行里错误散在何处。
 *
 * 从 `LogViewer.vue` 里抽出来的纯函数。
 *
 * ## 为什么它的位置是「像素」而不是「行」
 *
 * 刻度位置直接来自偏移表（`offsetsBuf`，真实测量 + 估算的前缀和），所以
 * 它能做到像素级准确：刻度在条上的位置就是那一组在内容里的偏移，点击跳转
 * 用同一个数字 —— 不存在「图上在这、跳过去不在这」的错位。分桶只做视觉
 * 降噪，不改变定位精度。
 */

/** 分桶数。120 在一屏 40 行的粒度上够细，又不至于每个像素画一个刻度。 */
export const STRIP_BUCKETS = 120

/** 一条刻度的位置（百分比）与种类。 */
export interface StripMark {
  top: number
  kind: 'error' | 'warn'
}

export interface SeverityStrip {
  /**
   * 内容总高（px）。**这个数字是「要不要显示分布条」的判据**：能一屏看完
   * 的日志不需要 minimap（`total <= viewHeight * 1.5`）。
   */
  total: number
  marks: StripMark[]
  /** 「下一个」光标在条上的位置（百分比）；没有光标时 null。 */
  cursorTop: number | null
}

/** 一个组的严重度等级 —— 只关心它够不够高亮成一枚刻度。 */
export type SeverityRank = 0 | 2 | 3 | 4

/** 级别词 → 等级。与 `lib/severityAcuity` 同一个档位划分。 */
export function severityRankOf(severity: string | null | undefined, fatal: ReadonlySet<string>): SeverityRank {
  const k = (severity ?? '').toLowerCase()
  if (fatal.has(k)) return 4
  if (k === 'critical' || k === 'fatal' || k === 'alert' || k === 'emergency') return 4
  if (k === 'error' || k === 'err') return 3
  if (k === 'warn' || k === 'warning') return 2
  return 0
}

export interface StripInput {
  /** 组数。 */
  groupCount: number
  /** 偏移表（`n + 1` 个格，`offsets[n]` 是总高）。 */
  offsets: Float64Array
  /** 第 i 组的严重度（已经算好的等级，0 = 不画）。 */
  rankAt: (i: number) => SeverityRank
  /** 光标指向的组下标（-1 = 没有）。 */
  focusIndex: number
}

/**
 * 把「每组的严重度 + 偏移表」压成 120 条刻度。
 *
 * ## 三条口径
 *
 * 1. **每桶取最高的那一档**（error 压过 warn）。一桶里既有 error 又有 warn
 *    时画成 warn 等于把错误藏起来。
 * 2. **空桶不画。** 一桶里没有任何 warn/error —— 那一段没有要标的东西。
 * 3. **光标位置独立于刻度。** 光标指向的那一行可能在屏幕外（跟随尾部时
 *    第一个 ERROR 在很上面），而条永远整条可见 —— 光标在哪一眼看得见。
 */
export function computeSeverityStrip(input: StripInput): SeverityStrip {
  const { groupCount: n, offsets, rankAt, focusIndex } = input
  const total = offsets[n] ?? 0
  if (n === 0 || total <= 0) return { total: 0, marks: [], cursorTop: null }

  const bucketPx = total / STRIP_BUCKETS
  const ranks = new Int8Array(STRIP_BUCKETS)
  for (let i = 0; i < n; i++) {
    const r = rankAt(i)
    if (r === 0) continue
    const top = offsets[i] ?? 0
    const bottom = offsets[i + 1] ?? top
    const b0 = Math.min(STRIP_BUCKETS - 1, Math.floor(top / bucketPx))
    const b1 = Math.min(
      STRIP_BUCKETS - 1,
      Math.max(b0, Math.floor((bottom - 0.01) / bucketPx)),
    )
    for (let b = b0; b <= b1; b++) if (ranks[b]! < r) ranks[b] = r
  }

  const marks: StripMark[] = []
  for (let b = 0; b < STRIP_BUCKETS; b++) {
    if (ranks[b] === 0) continue
    marks.push({
      top: (b / STRIP_BUCKETS) * 100,
      kind: ranks[b]! >= 3 ? 'error' : 'warn',
    })
  }

  const cursorTop = focusIndex >= 0 && total > 0
    ? ((offsets[focusIndex] ?? 0) / total) * 100
    : null
  return { total, marks, cursorTop }
}
