/**
 * 答案里的引用 → 发出去的日志行号。
 *
 * ## 为什么需要
 *
 * DESIGN.md 的产品人格是**可验证**：「读者要能复制这些串去敲 kubectl」。
 * 而 AI 答案目前是整个界面上唯一不可验证的表面 —— 模型说「nginx-abc 因为
 * OOMKilled 重启」，界面不给任何「这句话来自日志第几行」的锚点。读者只能
 * 自己回去翻，而 `ask` 模式的上下文是几百行集群快照，翻不动。
 *
 * ## 为什么能在客户端做
 *
 * 后端的提示词已经要求模型「List the most suspicious log lines verbatim
 * (≤ 5 lines)」（`app/infrastructure/ai/prompts/templates.py`），并且把日志以
 * `- {line}` 的形式发给模型。所以答案里**本来就有原文**，而发出去的那份
 * 片段在客户端是已知的（`logExcerpt.text`）—— 行号是客户端的索引，不需要
 * 后端改契约。
 *
 * ## 匹配规则：精确，不模糊
 *
 * 只认**整行精确相等**（去掉首尾空白之后）。理由和 `MarkdownAnswer` 里不拿
 * 正则猜 Pod 名是同一条：猜错的代价是一个指向错误行的「证据」，而那是这个
 * 产品最不能给的东西 —— 它一直在避免说关于集群的假话。匹配不上就不给引用，
 * 答案照常显示。
 *
 * 也不做「包含」匹配：一行日志里出现某个词，不等于模型那句话说的就是这一行。
 */

/**
 * 发给模型的**一行日志**。
 *
 * 三个入口（Pod 详情页的单 Pod 日志、聚合日志、历史检索）各有一份行形状，
 * 但发给模型的那一行只有一种格式 —— 见 `attributedEvidenceLine`。
 */
export interface EvidenceLine {
  /** 这一行发生的时刻（后端统一成 UTC ISO）。 */
  timestamp: string
  /** Culprit 分类器给的级别（`LogSeverity`），缺省 `unknown`。 */
  severity?: string | null
  /** 应用的原始输出 —— **一个字节都不改**。 */
  content: string
  /** 这行来自哪个容器。 */
  container?: string | null
  /** 聚合日志：来自哪个 Pod。单 Pod 的行没有这个字段。 */
  pod?: string | null
}

/**
 * 一行日志发给模型时的样子 —— 三个入口共用的**唯一**格式。
 *
 * ```
 * <ISO-8601 时间戳> [<LEVEL>] [<归属>] <原始内容>
 * ```
 *
 * - LEVEL 小写，取自后端分类器（`trace|debug|info|notice|warn|error|critical|
 *   fatal|unknown`）—— prompt 要求模型判级别，而它此前根本看不到级别；
 * - 归属：单 Pod 目标是 `[<container>]`，工作负载聚合目标是
 *   `[<pod>/<container>]`；
 * - 原始内容与界面上那一行逐字相同（**不剥**应用自己的前缀）；
 * - 内容里含换行时（API 输入 / 历史后端 message 的原样输出），**续行也带
 *   同一份前缀**：前端随后按 `\n` 拆分发送，不带前缀的续行在模型眼里就是
 *   一条没有时间戳、没有级别的孤儿行。
 *
 * **行数与行序不变** —— 引用角标的坐标系是客户端列表下标。
 *
 * 拿不到归属时不写归属括号（而不是编一个 `[unknown]`）：后端 prompt 说的
 * 就是「没有前缀就没有归属，说归属不可得，别猜」。
 */
export function attributedEvidenceLine(l: EvidenceLine): string {
  const level = (l.severity ?? '').trim().toLowerCase() || 'unknown'
  const container = (l.container ?? '').trim()
  const pod = (l.pod ?? '').trim()
  const attribution = pod && container ? `${pod}/${container}` : (container || pod)
  const head = `${l.timestamp} [${level}]`
  const prefix = attribution ? `${head} [${attribution}] ` : `${head} `
  // 内容里嵌着换行（API 输入 / 历史后端 message 的原样输出）时，续行也要带
  // 同一份归属前缀。`logContent` 随后按 `\n` 拆成一行一份地发给模型 ——
  // 只给首行加前缀的话，续行在模型眼里是一条没有时间戳、没有级别的孤儿行，
  // 引用它时 `stripEvidencePrefix` 也剥不掉归属。
  return l.content.split('\n').map((part) => `${prefix}${part}`).join('\n')
}

/**
 * 我们加的那个前缀（时间戳 + 级别 + 可选归属）。
 *
 * 与 `attributedEvidenceLine` 是同一份契约的两端：那边拼，这边认。只认
 * **行首**一次，且形状必须完整（ISO 时间戳 + `[LEVEL]`）—— 应用自己的输出
 * 恰好长成这个形状时也不会被误剥第二次。
 */
const EVIDENCE_PREFIX = new RegExp(
  '^\\s*\\d{4}-\\d{2}-\\d{2}[T ]\\d{2}:\\d{2}:\\d{2}(?:\\.\\d{1,9})?(?:Z|[+-]\\d{2}:?\\d{2})?'
  + '\\s+\\[[^\\]\\n]*\\](?:\\s+\\[[^\\]\\n]*\\])?[ \\t]',
)

/**
 * 把「发给模型的那一行」还原成日志面板里的那一行原文。
 *
 * 引用角标认的是**发出去的那一行**（整行精确相等），而点击角标要跳的是
 * 日志面板里的原文 —— 面板里没有我们加的前缀。不剥掉就一行都找不到。
 *
 * 逐行剥：`attributedEvidenceLine` 给含内嵌换行的内容**每一行**都加了前缀，
 * 所以引用一个多行条目时（模型引用其中某一行，或引用仍带换行的整条）每一行
 * 都要还原，拼回去才是面板里那条 `raw.content`。
 *
 * 剥不掉就原样返回：宁可跳不到并照实 toast，也不改读者看到的内容。
 */
export function stripEvidencePrefix(line: string): string {
  return line.split('\n').map((part) => {
    const m = part.match(EVIDENCE_PREFIX)
    return m ? part.slice(m[0].length) : part
  }).join('\n')
}

/** 引用的一条：发出去的第几行（1-based，对读者）以及原文。 */
export interface Citation {
  /** 发出去的那份片段里的行号，1-based —— 和 `logExcerpt` 预览里的行一致。 */
  line: number
  /** 模型引用的原文（已去首尾空白）。 */
  text: string
}

/** 片段里的一行。 */
interface ExcerptLine {
  line: number
  text: string
}

/**
 * 把发出去的片段拆成可查找的行。
 *
 * `text.split('\n')` 与 AIPanel 里取片段用的是同一种切法，所以这里的行号和
 * **已发送的那份片段**是同一套坐标（AIPanel 用 `sentExcerpt` 快照锁定它：
 * 答案展示期间改摘录档位不会让角标漂）。
 */
import { ansiToHtml } from '@/utils/ansiToHtml'

/** 去掉 ANSI 控制序列后的文本（模型逐字引用时不会输出不可见 ESC 码）。 */
export function citationPlainText(s: string): string {
  return ansiToHtml(s).plain.trim()
}

/**
 * 把片段拆成「引用文本 → 第几行」的索引。
 *
 * `originalLines` 是片段每一行**遮蔽前**的原文（同一条折叠链、同一行数），
 * 用来识别**遮蔽碰撞**：两行不同的原文（`password=hunter2` 与
 * `password=s3cret`）被遮成同一行 `password=***` 之后，模型引用的那句
 * 同时对应两个位置 —— 标哪一个都会有一半概率是错的。所以这类 key 不进
 * 索引（`findCitation` 返回 null，界面不给角标），而不是「取第一次出现」：
 * 取第一个会让读者点过去看到 `password=hunter2`，以为那就是模型说的那行。
 *
 * 原文也重复（`same` 出现在两处）时仍保留第一次 —— 两行内容确实一模一样，
 * 点过去看到的就是被引用的那句，没有误导；碰撞则不同，被指的那行原文
 * 与被引用的文本**并不相同**。
 */
export function indexExcerpt(
  excerpt: string,
  originalLines?: readonly string[],
): Map<string, ExcerptLine> {
  const map = new Map<string, ExcerptLine>()
  const originalsByKey = new Map<string, Set<string>>()
  const lines = excerpt.split('\n')
  for (let i = 0; i < lines.length; i++) {
    const raw = lines[i].trim()
    const key = citationPlainText(raw)
    if (!key) continue
    // key 用去 ANSI 的文本（模型引用不带 ESC），value.text 保留原始行（含 ANSI），
    // 供点击角标跳回日志面板时按原文精确定位。
    if (!map.has(key)) map.set(key, { line: i + 1, text: raw })
    const source = originalLines?.[i] ?? raw
    let seen = originalsByKey.get(key)
    if (!seen) originalsByKey.set(key, (seen = new Set()))
    seen.add(citationPlainText(source))
  }
  for (const [key, seen] of originalsByKey) {
    if (seen.size > 1) map.delete(key)
  }
  return map
}

export function findCitation(quoted: string, index: Map<string, ExcerptLine> | null): Citation | null {
  if (!index || index.size === 0) return null
  const needle = citationPlainText(quoted)
  if (needle.length < 8) return null
  const hit = index.get(needle)
  return hit ? { line: hit.line, text: hit.text } : null
}

/**
 * 行**数组** → 引用索引。
 *
 * 与 `indexExcerpt(excerpt.split('\n'))` 的区别：一行里可能含内嵌换行
 * （多行日志条目），按 `\n` 拆会串号 —— 取证行是「一条一项」的数组，行号
 * 就该按数组下标算。其余规则同 `indexExcerpt`：去 ANSI、跳过空行、重复
 * 保留第一次。
 */
export function indexLineArray(lines: readonly string[]): Map<string, ExcerptLine> {
  const map = new Map<string, ExcerptLine>()
  for (let i = 0; i < lines.length; i++) {
    const raw = lines[i]!.trim()
    const key = citationPlainText(raw)
    if (!key) continue
    if (!map.has(key)) map.set(key, { line: i + 1, text: raw })
  }
  return map
}
