/**
 * 聚合日志舞台的纯展示模型与多选计算。
 *
 * 与 `LogViewer.vue` 共用同一套底层规则：
 * - trace 用 `buildTraceIdMap`（跨行共享 UUID），不用行内第一个 UUID；
 * - ANSI 用 `getAnsiSegmentsFor`（同一套 FG 表，纯文本片段渲染，不走 `v-html`）；
 * - JSON 用 `buildJsonSummary` 的短值字段摘要 + `message`/`msg` 主文案；
 * - 虚拟窗口用固定行高的前缀定位（聚合轴一行固定 32px，详情放在侧栏展开，不撑高行）。
 */
import type { AggregatedLineOut } from '@/api/types'
import { buildTraceIdMap } from './logTrace'
import { buildJsonSummary, fieldValueToString, parseJsonLine, readJsonField, type JsonSummary } from './logJson'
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

export function decorateStageLines(lines: readonly AggregatedLineOut[]): DecoratedStageLine[] {
  const traceMap = buildTraceIdMap(lines.map((l) => l.content))
  const out: DecoratedStageLine[] = []
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i]
    const fields = parseJsonLine(l.content)
    let primary = l.content
    if (fields) {
      const msg = readJsonField(fields, 'message') ?? readJsonField(fields, 'msg')
      if (msg !== undefined && msg !== null && fieldValueToString(msg).trim()) {
        primary = fieldValueToString(msg)
      }
    }
    const segs = getAnsiSegmentsFor({ content: primary })
    const fullSegs = getAnsiSegmentsFor({ content: l.content })
    out.push({
      line: l,
      key: stageLineKey(l, i),
      traceId: traceMap.get(l.content),
      primary,
      segments: segs,
      summary: fields ? buildJsonSummary(l.content) : null,
      plain: fullSegs.map((s) => s.text).join(''),
    })
  }
  return out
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
