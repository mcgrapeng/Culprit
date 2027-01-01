/**
 * 日志**模式聚类** —— 把几千行压成十几条模板（Drain 式前身：字段归一）。
 *
 * ## 为什么这是最大的一块空白
 *
 * 5000 行日志里往往只有十几种「形态」：`connection refused` 出现 400 次、
 * `GET /healthz 200` 出现 1200 次。值班时要先知道**有哪些形态、各出现
 * 多少次**，再去其中一条里看细节。今天 Culprit 的降噪折叠只折**相邻**的
 * 重复行 —— 相隔几秒的同一形态仍是几百行。
 *
 * ## 口径（三条，都要能说清楚）
 *
 * 1. **归一化只抹「看起来像变量」的片段**，且按固定顺序：
 *    时间戳 → UUID → IP → hex → 数字（含带单位的量）→ 长串字母数字。
 *    顺序不能乱：先抹 UUID 再抹数字，`a1b2c3…` 才不会被数字规则切碎。
 * 2. **模板里的占位符是 `<N>` 这类带类型的记号**，不是一个神秘的空洞 ——
 *    读者要看得出「这里是变了的东西」。
 * 3. **不做语义聚类**：两条模板不同就是不同。合并两组会造出一个更少但更假
 *    的概览（把 500 行错误说成 3 类而其中一类的样本并不长那样）。
 *
 * ## 不做什么
 *
 * - 不猜「这条是正常还是异常」—— 那需要基线，而我们没有；
 * - 不跨时间窗比较（New / Spike / Drop 那类判断要历史基线）—— 那会编。
 */
export interface LogPattern {
  /** 模板（空白已归一，占位符为 `<N>` / `<UUID>` / `<IP>` / `<HEX>` / `<TS>`）。 */
  template: string
  /** 命中这条模板的行数。 */
  count: number
  /** 错误/严重行在这条里的数量。 */
  errors: number
  /** 第一条命中的原始行内容（样例）。 */
  sample: string
  /** 第一条命中的行下标。 */
  firstIndex: number
  /** 第一次/最后一次出现的时间戳（原样，可能是空串）。 */
  firstTimestamp: string
  lastTimestamp: string
}

export interface PatternResult {
  patterns: LogPattern[]
  /** 没参与聚类的行数（空行 / 只有空白）。 */
  skipped: number
  /** 模板总数（在按 count 截断之前）。 */
  total: number
}

export interface PatternRow {
  content: string
  severity?: string | null
  timestamp?: string
}

const ERROR_SEVERITIES: Record<string, true> = {
  error: true, err: true, critical: true, fatal: true, alert: true, emergency: true,
}

export function isErrorSeverity(severity: string | null | undefined): boolean {
  return ERROR_SEVERITIES[(severity ?? '').toLowerCase()] === true
}

/** ANSI SGR 序列 —— 模板不该带颜色码（同一形态的两行颜色可能不同）。 */
const ANSI_RE = /\x1b\[[0-9;]*m/g

/**
 * 归一化一条日志成模板。
 *
 * 顺序是有意的，见模块文档第 1 条。
 */
export function templateOf(content: string): string {
  let s = content.replace(ANSI_RE, '')
  // ISO 时间戳（含毫秒 / Z / 时区）—— 先抹，否则里面的数字会被下面的规则切碎。
  s = s.replace(/\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?\b/g, '<TS>')
  // UUID
  s = s.replace(/\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/gi, '<UUID>')
  // IPv4（带端口的那一半由数字规则处理）
  s = s.replace(/\b\d{1,3}(?:\.\d{1,3}){3}\b/g, '<IP>')
  // 长 hex 串（trace id / 哈希）
  s = s.replace(/\b[0-9a-f]{16,}\b/gi, '<HEX>')
  // 数字（含小数、负数、带单位的量：123ms / 45%）。
  // 先吃掉可选的符号与单位，再要求两侧不是「词字符」—— 否则
  // `at 87%` 里的 `%` 后面没有边界（`\b` 在非词字符之后不成立），单位
  // 会留在模板里；`shape-0` 那种紧贴连字符的也不会命中。
  s = s.replace(/(?<![A-Za-z0-9_<])-?\d+(?:\.\d+)?(?:%|ms|s|m|h|kb|mb|gb|b)?(?![A-Za-z0-9_])/gi, '<N>')
  // 长串字母数字（kept AFTER numbers so mixed tokens collapse consistently）
  s = s.replace(/\b(?=[A-Za-z0-9]*[A-Za-z])(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{12,}\b/g, '<ID>')
  // 空白归一（对齐空格不该让同一形态分成两条）
  return s.replace(/\s+/g, ' ').trim()
}

/**
 * 把行聚成模板，按出现次数降序。
 *
 * `limit` 给了就只回前 `limit` 条（`total` 仍报模板总数 —— 截断要说出来，
 * 否则「一共有 3 类」是一句假话）。
 */
export function clusterPatterns(
  rows: ReadonlyArray<PatternRow>,
  limit?: number,
): PatternResult {
  const byTemplate = new Map<string, LogPattern>()
  let skipped = 0
  for (let i = 0; i < rows.length; i++) {
    const raw = rows[i]!.content
    if (!raw.trim()) { skipped++; continue }
    const tpl = templateOf(raw)
    if (!tpl) { skipped++; continue }
    let p = byTemplate.get(tpl)
    if (!p) {
      p = {
        template: tpl,
        count: 0,
        errors: 0,
        sample: raw,
        firstIndex: i,
        firstTimestamp: rows[i]!.timestamp ?? '',
        lastTimestamp: rows[i]!.timestamp ?? '',
      }
      byTemplate.set(tpl, p)
    }
    p.count++
    if (isErrorSeverity(rows[i]!.severity)) p.errors++
    const ts = rows[i]!.timestamp
    if (ts && (!p.firstTimestamp || ts < p.firstTimestamp)) p.firstTimestamp = ts
    if (ts && (!p.lastTimestamp || ts > p.lastTimestamp)) p.lastTimestamp = ts
  }
  const all = [...byTemplate.values()].sort((a, b) =>
    b.count - a.count || a.firstIndex - b.firstIndex)
  const patterns = limit && limit > 0 ? all.slice(0, limit) : all
  return { patterns, skipped, total: all.length }
}

/**
 * 模板 → 查询条件（`patternQueryTokens`）。
 *
 * 模板里的占位符（`<N>` / `<IP>` / `<TS>` …）是**变的东西**，不能写进查询 ——
 * 写进去就变成「找字面量的 `<N>`」了。所以按占位符切开，把**固定片段**各自
 * 作为一个短语条件（`"..."`）：`connection refused from <IP>` →
 * `"connection refused from"`。
 *
 * 片段太短（< 2 字符）的不收 —— 一个字母的短语会命中几乎所有行，等于没筛。
 * 全部片段都太短时返回空数组：此时不写条件，比写一个筛不出东西的条件诚实。
 *
 * `exclude` 为真时每个 token 前加 `-`（排除这一类）。
 */
const PLACEHOLDER_RE = /<[A-Z]+>/g
const MIN_FRAGMENT_LENGTH = 2

export function patternQueryTokens(template: string, exclude: boolean): string[] {
  const parts = template.split(PLACEHOLDER_RE).map((p) => p.trim()).filter(Boolean)
  const fragments = parts.filter((p) => p.length >= MIN_FRAGMENT_LENGTH)
  const sign = exclude ? '-' : ''
  return fragments.map((f) => `${sign}"${f.replace(/"/g, '\\"')}"`)
}
