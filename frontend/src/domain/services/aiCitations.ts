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

export function indexExcerpt(excerpt: string): Map<string, ExcerptLine> {
  const map = new Map<string, ExcerptLine>()
  const lines = excerpt.split('\n')
  for (let i = 0; i < lines.length; i++) {
    const raw = lines[i].trim()
    const key = citationPlainText(raw)
    // key 用去 ANSI 的文本（模型引用不带 ESC），value.text 保留原始行（含 ANSI），
    // 供点击角标跳回日志面板时按原文精确定位。
    if (key && !map.has(key)) map.set(key, { line: i + 1, text: raw })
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
