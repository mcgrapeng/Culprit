/**
 * 虚拟滚动的**高度模型** —— 组高的存储、按种类估算、前缀和偏移表。
 *
 * 从 `LogViewer.vue` 里抽出来的纯逻辑（没有 Vue、没有 DOM）。它兑现的是
 * 那句承诺：「窗口外的像素由上下两块占位条代表」。
 *
 * ## 为什么不能是固定行高
 *
 * 行高是 22 / 25.5（带 JSON 芯片）/ 44 往上（折行），一个展开的折叠组每折
 * 一行就多一行。写死的常数会让「模型说内容有多高」与「DOM 说内容有多高」
 * 对不上 —— 于是窗口每滑一次总高就变一次，滚动条呼吸；更糟的是浏览器
 * 自己的滚动锚定会为了保住视口上方的锚点而往回挪 scrollTop（读者向前滚，
 * 位置却在倒退）。
 *
 * ## 三件必须成立的事
 *
 * 1. **量到的就是真的。** 每组一个 `data-gkey` 包装，包装的高度就是组高。
 * 2. **没量过的按种类估，并且估得收敛。** 用**运行平均**而不是冻结的常数：
 *    冻结值会把系统性偏差带进每一个未渲染的组，几千个组累积下来滚动条就
 *    不再描述内容。运行平均收敛，且收敛后每步的变动小到在滑块上看不出来。
 * 3. **展开的组不参与估算、日期条不参与估算。** 前者每折一行就多一行（会
 *    把平均值拉高），后者与日志行无关（会把它带偏几个像素）。
 */

/** 模型眼里的一个组 —— 只要求这几样，调用方用什么形状都行。 */
export interface VirtualGroupLike {
  kind: 'single' | 'run' | 'date'
  /** 稳定的身份（prepend 之后仍然是同一个组）。 */
  key: string
  /** 展开的组不是估算样本（它的高度与折叠行数有关）。 */
  expanded: boolean
}

/**
 * 日期分隔条的高度估算（px）。
 *
 * 分隔条是固定的一行（`py-1` + 一行 12px 文字 + 1px 下边框 = 25px），而它
 * 的数量极少（一屏最多一条）—— 差几个像素无关紧要，实测值会把偏移表修正
 * 过来。
 */
export const DATE_GROUP_HEIGHT = 25

/** 未渲染过的组的初始估算（px）—— `text-xs` + `py-0.5` 在 root=16px 时。 */
export const INITIAL_ESTIMATE = 22

export interface HeightModel {
  /** 记一组量到的高度。返回 true = 模型变了。 */
  setHeights(entries: ReadonlyArray<{ key: string; h: number; kind: 'single' | 'run' | 'date'; expanded: boolean }>): boolean
  /** 清掉不再属于任何组的测量（缓冲区会滚动）。 */
  prune(groups: readonly VirtualGroupLike[]): void
  /** 一组的估算/实测高度。 */
  heightOf(g: VirtualGroupLike): number
  /** 前缀和：`offsets[i]` 是内容顶到第 i 组顶的距离，`offsets[n]` 是总高。 */
  offsets(groups: readonly VirtualGroupLike[]): Float64Array
  /** 顶边在 `px` 或之上的最大组下标（二分）。 */
  indexAt(groups: readonly VirtualGroupLike[], px: number): number
  /** 当前两类估算值（跳转上边距、`j`/`k` 的步长都要用它）。 */
  estimates(): { single: number; run: number }
  /**
   * 丢掉全部测量并重新播种估算 —— **换折行模式**时用。
   *
   * 折行的行比不折行的高，于是每一份缓存下来的测量都作废了。留着它等于
   * 拿旧的（矮的）高度描述新的（高的）行，偏移表从此短一截。
   *
   * **样本表（`samples`）不清**，见实现里的注释：换折行模式后清掉它会让
   * 估算值在滚动中突跳，内容在光标下漂移（`e2e/log-scroll-flicker`）。
   */
  reset(initial: number): void
  /** 已记住的测量数（测试用：验证 prune 真的丢掉了东西）。 */
  measuredCount(): number
}

export function createHeightModel(): HeightModel {
  /** 每组测到的高度（key → px）。 */
  const heights = new Map<string, number>()

  // 每种（单行 / 折叠行）的运行平均。样本按**组**记，所以每帧都被量的那个
  // 组只贡献一次，不是每帧一次。
  let singleSum = 0
  let singleCount = 0
  let runSum = 0
  let runCount = 0
  let estSingle = INITIAL_ESTIMATE
  let estRun = INITIAL_ESTIMATE
  const samples = new Map<string, { h: number; run: boolean }>()

  function fold(key: string, h: number, isRun: boolean): void {
    const prev = samples.get(key)
    if (prev === undefined) {
      samples.set(key, { h, run: isRun })
      if (isRun) { runSum += h; runCount++ } else { singleSum += h; singleCount++ }
      return
    }
    if (Math.abs(prev.h - h) <= 0.25) return
    samples.set(key, { h, run: isRun })
    if (isRun) runSum += h - prev.h
    else singleSum += h - prev.h
  }

  let offsetsBuf = new Float64Array(1)

  return {
    setHeights(entries) {
      let changed = false
      for (const e of entries) {
        const prev = heights.get(e.key)
        if (prev === undefined || Math.abs(prev - e.h) > 0.25) {
          heights.set(e.key, e.h)
          changed = true
        }
        // 只有**折起来的**组才是它那一类的公平样本；日期条不采样。
        if (e.kind !== 'date' && !e.expanded) fold(e.key, e.h, e.kind === 'run')
      }
      const prevSingle = estSingle
      const prevRun = estRun
      if (singleCount > 0) estSingle = singleSum / singleCount
      if (runCount > 0) estRun = runSum / runCount
      if (Math.abs(estSingle - prevSingle) > 0.005 || Math.abs(estRun - prevRun) > 0.005) {
        changed = true
      }
      return changed
    },

    prune(groups) {
      if (heights.size <= groups.length * 2 + 512) return
      const live = new Set<string>()
      for (const g of groups) live.add(g.key)
      for (const key of [...heights.keys()]) {
        if (live.has(key)) continue
        heights.delete(key)
        const s = samples.get(key)
        if (s === undefined) continue
        samples.delete(key)
        if (s.run) { runSum -= s.h; runCount-- } else { singleSum -= s.h; singleCount-- }
      }
    },

    heightOf(g) {
      if (g.kind === 'date') return heights.get(g.key) ?? DATE_GROUP_HEIGHT
      const h = heights.get(g.key)
      if (h !== undefined) return h
      return g.kind === 'run' ? estRun : estSingle
    },

    offsets(groups) {
      const n = groups.length
      if (offsetsBuf.length < n + 1) {
        offsetsBuf = new Float64Array(Math.max(n + 1, 64))
      }
      let acc = 0
      offsetsBuf[0] = 0
      for (let i = 0; i < n; i++) {
        acc += this.heightOf(groups[i]!)
        offsetsBuf[i + 1] = acc
      }
      return offsetsBuf
    },

    indexAt(groups, px) {
      const n = groups.length
      let lo = 0
      let hi = n
      while (lo < hi) {
        const mid = (lo + hi) >> 1
        if ((offsetsBuf[mid + 1] ?? 0) <= px) lo = mid + 1
        else hi = mid
      }
      return lo
    },

    reset(initial) {
      heights.clear()
      // **不清 `samples`。**
      //
      // 这一条看起来是漏了 —— 累加器清零了，样本表却留着，于是同一个 key
      // 再被量到新高度时走「已存在」分支，只做 `sum += h - prev.h` 而
      // `count` 不加一，`sum / count` 这个不变式就破了。
      //
      // 但**原来就是这个行为**，而且它在测出来是有意义的：换折行模式之后
      // 折起来的行比不折行的高，若把 `samples` 也清掉，估算值会在滚动过程中
      // 从 22 猛地跳到真实值（约 48），于是视口上方那些还没被量到的组每一组
      // 都改变高度、偏移表跟着变 —— `e2e/log-scroll-flicker.spec.ts` 的
      // 「内容移动量必须正好等于滚动量」实测漂移 2.9px（阈值 1.5px）。
      // 留着旧样本反而把这次跳变摊平了。
      //
      // 这一批是结构收敛，不改可观测行为，所以照旧；不变式破掉这件事记在
      // 这里，没人会以为它是对的。
      singleSum = 0; singleCount = 0
      runSum = 0; runCount = 0
      estSingle = initial
      estRun = initial
    },

    estimates: () => ({ single: estSingle, run: estRun }),
    measuredCount: () => heights.size,
  }
}
