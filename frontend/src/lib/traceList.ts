/**
 * trace 聚合 —— 请求级排障的入口级能力。
 *
 * trace 以前要「先撞见一行才知道有 trace」；列表让读者从「哪个请求出事了」
 * 进入，而不是从「哪一行碰巧带着 trace」进入。
 */

export interface TraceInput {
  traceId: string
  timestamp: string
  isError: boolean
}

export interface TraceSummary {
  traceId: string
  lines: number
  errors: number
  firstSeen: string
  lastSeen: string
}

/**
 * 同一 UUID → 同一颜色（行竖条与列表色块共用一份 hash）。
 *
 * ## 为什么亮度按主题分档，而且不能再靠 opacity 降权
 *
 * 这根竖条是**非文字的图形指示器**：它唯一的使命是「这一行和那一行属于
 * 同一次请求」。WCAG 1.4.11 对这类图形的要求是 **3:1**（不是文字的 4.5:1），
 * 而旧的写法是 `hsl(h 60% 45%)` 再叠 `opacity-50 dark:opacity-40` ——
 * 不透明度一降，颜色就朝着底色靠：实测 72 个采样色相**全部**低于 3:1，
 * 暗色下最深的那批（蓝紫相）只有 1.4:1，等于隐形。读者看到的是「有的行
 * 有竖条、有的行没有」，而那其实是「有的竖条看不见」。
 *
 * 所以：
 *
 *   1. **满不透明度**（调用方不再叠 `opacity-*`）。要「淡一点」应该降亮度，
 *      不是降不透明度 —— 降不透明度会把对比度一起降掉。
 *   2. **亮度按主题标定**，色相不动（色相是身份，亮度只是可读性）。一个
 *      在暗底上够亮的颜色到白底上必然太亮，反过来也一样 —— 不存在一个
 *      亮度同时满足两个主题，所以这里是两个值，由 `light-dark()` 按当前
 *      `color-scheme` 选（`:root` / `.dark` 各自声明了 color-scheme）。
 *
 * 标定方式与 `--ansi-*` 同一条：对**三个表面**（background / card / muted）
 * 里最难的那个取 ≥3:1 的最小亮度，再留一档余量。亮色 33%（最差 3.30，
 * 色相 60 的黄）、暗色 64%（最差 3.25，色相 240 的蓝）。饱和度 65%：
 * 再低就分不清相邻的 trace 了，而「分不清」比「不够亮」更伤这个功能。
 */
export function traceIdColor(tid: string): string {
  let h = 0
  for (let i = 0; i < tid.length; i++) {
    h = ((h << 5) - h + tid.charCodeAt(i)) | 0
  }
  const hue = Math.abs(h) % 360
  // `--trace-l` 由 main.css 按主题给出（亮 33% / 暗 64%），这里只固定色相与
  // 饱和度。不用 `light-dark()`：它需要较新的浏览器，不支持的浏览器会把整条
  // 竖条渲染成透明 —— 不如 CSS 变量 + 亮色回退值可靠。
  return `hsl(${hue} 65% var(--trace-l, 33%))`
}

/**
 * 聚合成按最近活动倒序的摘要。空 traceId 由调用方滤掉。
 *
 * `limit` 截尾：缓冲里可能有几百个 trace，而这是导航不是报表。时间戳是
 * 后端归一过的单一形态，字符串比较就是时间比较（同 normalize_timestamp
 * 的约定）。
 */
export function summarizeTraces(entries: readonly TraceInput[], limit = 200): TraceSummary[] {
  const byId = new Map<string, TraceSummary>()
  for (const e of entries) {
    const s = byId.get(e.traceId)
    if (!s) {
      byId.set(e.traceId, {
        traceId: e.traceId,
        lines: 1,
        errors: e.isError ? 1 : 0,
        firstSeen: e.timestamp,
        lastSeen: e.timestamp,
      })
      continue
    }
    s.lines++
    if (e.isError) s.errors++
    if (e.timestamp < s.firstSeen) s.firstSeen = e.timestamp
    if (e.timestamp > s.lastSeen) s.lastSeen = e.timestamp
  }
  const out = [...byId.values()].sort((a, b) => (a.lastSeen < b.lastSeen ? 1 : a.lastSeen > b.lastSeen ? -1 : 0))
  return out.length > limit ? out.slice(0, limit) : out
}
