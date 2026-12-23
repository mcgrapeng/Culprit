/**
 * 聚合日志舞台的纯展示模型与多选计算。
 *
 * 与 `LogViewer.vue` 共用同一套底层规则：
 * - trace 用 `buildTraceIdMap`（跨行共享 UUID），不用行内第一个 UUID；
 * - ANSI 用 `getAnsiSegmentsFor`（同一套 FG 表，纯文本片段渲染，不走 `v-html`）；
 * - JSON 用 `buildJsonSummary` 的短值字段摘要 + `message`/`msg` 主文案；
 * - 虚拟窗口用固定行高的前缀定位（聚合轴一行固定 32px，详情放在侧栏展开，不撑高行）。
 *
 * 装饰结果按**行对象**缓存（WeakMap）：筛选只改变数组引用、行对象稳定，于是
 * 过滤后只有新出现的行需要解析 JSON / ANSI。trace id 也由调用方从整条轴注入
 * （单一口径），不再在可见子集上重算。
 */
import type { AggregatedLineOut } from '@/api/types'
import { buildTraceIdMap } from './logTrace'
import { buildJsonSummary, fieldValueToString, parseJsonLineForLine, readJsonField, type JsonSummary } from './logJson'
import { compileText, parseLogQuery, type MatchOptions } from './logQuery'
import { getAnsiSegmentsFor, type AnsiSegment } from '@/utils/ansiToHtml'

export const STAGE_ROW_HEIGHT = 32

export interface DecoratedStageLine {
  line: AggregatedLineOut
  key: string
  traceId: string | null
  /** 行正文（JSON 时取 message/msg，缺失时退回原文）— 供搜索高亮匹配。 */
  primary: string
  /** primary 的 ANSI 片段。 */
  segments: readonly AnsiSegment[]
  /** JSON 短值字段摘要；非 JSON 为 null。 */
  summary: JsonSummary | null
  /** 去掉 ANSI 后的整行原文（复制/展开查看完整 JSON 用）。 */
  plain: string
}

/** 与 LogViewer 相同身份签名：时间戳 + pod + container + 内容（同内容多行仍各自独立）。 */
export function stageLineKey(l: AggregatedLineOut, idx?: number): string {
  const base = `${l.timestamp}|${l.pod}|${l.container}|${l.content}`
  return idx === undefined ? base : `${base}|${idx}`
}

interface StageLineCore {
  primary: string
  segments: readonly AnsiSegment[]
  summary: JsonSummary | null
  plain: string
}

const coreCache = new WeakMap<AggregatedLineOut, StageLineCore>()
/** primary 可能与 l.content 不同（JSON message），用稳定的派生对象做 ANSI 缓存键。 */
const primaryAnchor = new WeakMap<AggregatedLineOut, { content: string }>()

function decorateStageLineCore(l: AggregatedLineOut): StageLineCore {
  const hit = coreCache.get(l)
  if (hit !== undefined) return hit
  const fields = parseJsonLineForLine(l)
  let primary = l.content
  if (fields) {
    const msg = readJsonField(fields, 'message') ?? readJsonField(fields, 'msg')
    if (msg !== undefined && msg !== null && fieldValueToString(msg).trim()) {
      primary = fieldValueToString(msg)
    }
  }
  let segments: readonly AnsiSegment[]
  if (primary === l.content) {
    // 直接传行对象：WeakMap 缓存命中，不新建临时 wrapper。
    segments = getAnsiSegmentsFor(l)
  } else {
    let anchor = primaryAnchor.get(l)
    if (anchor === undefined) {
      anchor = { content: primary }
      primaryAnchor.set(l, anchor)
    }
    segments = getAnsiSegmentsFor(anchor)
  }
  const fullSegs = getAnsiSegmentsFor(l)
  const core: StageLineCore = {
    primary,
    segments,
    summary: fields ? buildJsonSummary(l.content, fields) : null,
    plain: fullSegs.map((s) => s.text).join(''),
  }
  coreCache.set(l, core)
  return core
}

export function decorateStageLine(
  l: AggregatedLineOut,
  idx: number,
  traceId: string | null,
): DecoratedStageLine {
  const core = decorateStageLineCore(l)
  return {
    line: l,
    key: stageLineKey(l, idx),
    traceId,
    primary: core.primary,
    segments: core.segments,
    summary: core.summary,
    plain: core.plain,
  }
}

export function decorateStageLines(
  lines: readonly AggregatedLineOut[],
  traceIdOf?: (l: AggregatedLineOut) => string | null,
): DecoratedStageLine[] {
  // 调用方没有注入整轴 trace id 时（单测/独立使用），从这批行自己算一份。
  const traceMap = traceIdOf ? null : buildTraceIdMap(lines.map((l) => l.content))
  return lines.map((l, i) => decorateStageLine(
    l,
    i,
    traceIdOf ? traceIdOf(l) : traceMap!.get(l.content),
  ))
}

/** 只看已识别级别的「错误」行（与 error 芯片 / 下一错误光标同一口径）。 */
export function isErrorSeverity(severity: string | null | undefined): boolean {
  const s = (severity ?? '').toLowerCase()
  return s === 'error' || s === 'err' || s === 'critical' || s === 'fatal'
    || s === 'alert' || s === 'emergency'
}

export interface HighlightPart {
  text: string
  hit: boolean
}

/**
 * 把查询里的文本条件（裸词/短语/悬空 legacy）编成一个高亮正则。
 *
 * 与过滤同一份解析（`parseLogQuery` + `compileText`）：排除项、字段条件不参与
 * 高亮。返回 null = 没有可高亮的文本条件。
 */
export function compileStageHighlight(query: string, opts: MatchOptions): RegExp | null {
  const trimmed = query.trim()
  if (!trimmed) return null
  const { terms, legacy } = parseLogQuery(trimmed)
  const words = legacy !== null
    ? [legacy]
    : terms.flatMap((t) => (!t.exclude && t.field === 'text' ? [t.value] : []))
  if (!words.length) return null
  const flags = opts.caseSensitive ? 'g' : 'gi'
  const source = words.map((w) => `(?:${compileText(w, opts).source})`).join('|')
  try {
    return new RegExp(source, flags)
  } catch {
    return null
  }
}

/** 按高亮正则把一段纯文本切成命中/非命中片段（不产生 HTML）。 */
export function splitHighlightParts(text: string, re: RegExp | null): HighlightPart[] {
  if (!re || !text) return [{ text, hit: false }]
  re.lastIndex = 0
  const out: HighlightPart[] = []
  let last = 0
  let m: RegExpExecArray | null
  while ((m = re.exec(text)) !== null) {
    if (m[0].length === 0) {
      re.lastIndex++
      continue
    }
    if (m.index > last) out.push({ text: text.slice(last, m.index), hit: false })
    out.push({ text: m[0], hit: true })
    last = m.index + m[0].length
  }
  if (out.length === 0) return [{ text, hit: false }]
  if (last < text.length) out.push({ text: text.slice(last), hit: false })
  return out
}

export function textMatchesHighlight(text: string, re: RegExp | null): boolean {
  if (!re) return false
  re.lastIndex = 0
  const hit = re.test(text)
  re.lastIndex = 0
  return hit
}

export interface StageWindow {
  start: number
  end: number
  topPad: number
  bottomPad: number
}

/** 固定行高的窗口：上下各留 `buffer` 行，返回上下 `<tr>` 的占位高度。 */
export function stageWindow(
  count: number,
  scrollTop: number,
  viewportHeight: number,
  lineHeight: number = STAGE_ROW_HEIGHT,
  buffer: number = 12,
): StageWindow {
  if (count <= 0 || lineHeight <= 0) return { start: 0, end: 0, topPad: 0, bottomPad: 0 }
  const maxTop = count * lineHeight
  const st = Math.max(0, Math.min(scrollTop, maxTop))
  const vh = Math.max(0, viewportHeight)
  const first = Math.floor(st / lineHeight)
  const last = Math.min(count, Math.ceil((st + vh) / lineHeight))
  const start = Math.min(count, Math.max(0, first - buffer))
  const end = Math.min(count, Math.max(start, last + buffer))
  return {
    start,
    end,
    topPad: start * lineHeight,
    bottomPad: Math.max(0, (count - end) * lineHeight),
  }
}

/** Cmd/Ctrl 点击：切换单行。 */
export function toggleStageLine(
  current: ReadonlySet<AggregatedLineOut>,
  line: AggregatedLineOut,
): Set<AggregatedLineOut> {
  const next = new Set(current)
  if (next.has(line)) next.delete(line)
  else next.add(line)
  return next
}

/** Shift 点击：从锚点到目标在可见序列里的闭区间，替换当前选择。 */
export function rangeSelectStage(
  visible: readonly AggregatedLineOut[],
  anchor: AggregatedLineOut,
  target: AggregatedLineOut,
): Set<AggregatedLineOut> {
  const a = visible.indexOf(anchor)
  const b = visible.indexOf(target)
  if (a < 0 || b < 0) return new Set([target])
  const lo = Math.min(a, b)
  const hi = Math.max(a, b)
  return new Set(visible.slice(lo, hi + 1))
}

/** 按可见顺序输出选中的行；被后续筛选挡住但仍选中的行排在最后，不静默丢行。 */
export function orderStageSelection(
  visible: readonly AggregatedLineOut[],
  selected: ReadonlySet<AggregatedLineOut>,
): AggregatedLineOut[] {
  const inVisible = new Set<AggregatedLineOut>()
  const out: AggregatedLineOut[] = []
  for (const l of visible) {
    if (selected.has(l)) {
      out.push(l)
      inVisible.add(l)
    }
  }
  for (const l of selected) {
    if (!inVisible.has(l)) out.push(l)
  }
  return out
}
