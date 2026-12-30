/**
 * A small markdown parser for the AI answer.
 *
 * Why not a library: the answer is untrusted text, and the safe way to
 * render untrusted text is to never hand a string to the HTML parser.
 * `v-html` + a sanitiser is the usual answer, and it is the wrong one for
 * this codebase: the panel deliberately says "never v-html" in a comment
 * right where the answer is rendered, and a sanitiser is a second thing
 * that has to be trusted forever.
 *
 * So this parser produces a tree, and the renderer turns that tree into
 * Vue elements. There is no HTML string anywhere in the path, which makes
 * injection structurally impossible rather than "probably fine".
 *
 * The subset is what a model actually emits:
 *   paragraphs, ATX headings, bullet and ordered lists, fenced code,
 *   block quotes, horizontal rules, tables, and inline strong / emphasis /
 *   code / links.
 *
 * Deliberately absent: raw HTML (it is shown as text) and images (a model
 * answering a cluster question does not need to fetch anything).
 */

export type InlineNode =
  | { type: 'text'; value: string }
  | { type: 'strong'; children: InlineNode[] }
  | { type: 'em'; children: InlineNode[] }
  | { type: 'code'; value: string }
  | { type: 'link'; href: string; children: InlineNode[] }

/**
 * 一个列表项。
 *
 * `children` 是这一项自己的文字；`items` 是它下面的**嵌套列表**。
 *
 * 嵌套要单独一个字段，而不是把子项的文字拼进 `children` —— 拼进去的话
 * 子项就与父项的正文混成一句，读者看到的是一段没有层级的文字。
 */
export interface ListItem {
  children: InlineNode[]
  /** 子列表的起始编号（仅当子列表是有序时用得上）。 */
  itemsStart: number
  items: ListItem[]
}

export type Block =
  | { type: 'p'; children: InlineNode[] }
  | { type: 'heading'; level: number; children: InlineNode[] }
  | { type: 'list'; ordered: boolean; start: number; items: ListItem[] }
  | { type: 'code'; lang: string; code: string }
  | { type: 'quote'; children: InlineNode[] }
  | { type: 'rule' }
  | {
    type: 'table'
    header: InlineNode[][]
    /** 每一列的对齐（`:---` / `:---:` / `---:`），null = 默认。 */
    align: (('left' | 'right' | 'center') | null)[]
    rows: InlineNode[][][]
  }

const HEADING_RE = /^(#{1,6})\s+(.*)$/
const BULLET_RE = /^[-*+]\s+(.*)$/
const ORDERED_RE = /^\d+[.)]\s+(.*)$/
const RULE_RE = /^([-*_])\s*(\1\s*){2,}$/
const QUOTE_RE = /^>\s?(.*)$/
const FENCE_RE = /^\s*```(\w*)\s*$/

/** Only http(s) links become links. Everything else stays plain text. */
function safeHref(url: string): string | null {
  const trimmed = url.trim()
  if (/^https?:\/\//i.test(trimmed)) return trimmed
  return null
}

/**
 * Inline parsing.
 *
 * A tiny scanner rather than a regex soup: the patterns overlap (a
 * `**` inside a code span, an underscore inside a word), and a scanner
 * makes the precedence explicit — code spans win, then links, then
 * strong, then emphasis.
 */
export function parseInline(input: string): InlineNode[] {
  const out: InlineNode[] = []
  let text = ''
  const flush = () => {
    if (text) {
      out.push({ type: 'text', value: text })
      text = ''
    }
  }

  let i = 0
  while (i < input.length) {
    const ch = input[i]!

    // Code span: `code`
    if (ch === '`') {
      const end = input.indexOf('`', i + 1)
      if (end > i + 1) {
        flush()
        out.push({ type: 'code', value: input.slice(i + 1, end) })
        i = end + 1
        continue
      }
    }

    // Link: [text](href)
    if (ch === '[') {
      const close = input.indexOf(']', i + 1)
      if (close > i && input[close + 1] === '(') {
        const paren = input.indexOf(')', close + 2)
        if (paren > close) {
          const href = safeHref(input.slice(close + 2, paren))
          const label = input.slice(i + 1, close)
          flush()
          if (href) {
            out.push({ type: 'link', href, children: parseInline(label) })
          } else {
            // A javascript: URL is text, not a link.
            out.push({ type: 'text', value: label })
          }
          i = paren + 1
          continue
        }
      }
    }

    // Strong: **text** or __text__
    if ((ch === '*' && input[i + 1] === '*') || (ch === '_' && input[i + 1] === '_')) {
      const marker = ch + ch
      const end = input.indexOf(marker, i + 2)
      if (end > i + 2) {
        flush()
        out.push({ type: 'strong', children: parseInline(input.slice(i + 2, end)) })
        i = end + 2
        continue
      }
    }

    // Emphasis: *text* or _text_ (single marker, not part of a word)
    if (ch === '*' || ch === '_') {
      const next = input[i + 1]
      const prev = i > 0 ? input[i - 1] : ''
      const wordChar = /[A-Za-z0-9]/
      const intraword = wordChar.test(prev) && wordChar.test(next ?? '')
      if (!intraword && next && next !== ' ') {
        const end = input.indexOf(ch, i + 1)
        if (end > i + 1) {
          flush()
          out.push({ type: 'em', children: parseInline(input.slice(i + 1, end)) })
          i = end + 1
          continue
        }
      }
    }

    text += ch
    i += 1
  }
  flush()
  return out
}

/**
 * 这一行是不是「有序列表当标题」的**形状**？（还没看编号成不成串）
 *
 * 形状：**有序列表项 + 空行 + 空行之后不是同级的列表项。**
 */
function isHeadingShape(lines: string[], i: number): boolean {
  const line = lines[i]!
  if (!ORDERED_RE.test(line)) return false

  // 下一行不空 → 下一项紧跟 → 它属于一个列表。
  const j = i + 1
  if (j >= lines.length) return false
  if (lines[j]!.trim() !== '') return false

  // 空行之后：跳过所有空行，看第一个非空行。
  let k = j
  while (k < lines.length && lines[k]!.trim() === '') k += 1
  if (k >= lines.length) return false

  const after = markerOf(lines[k]!)
  if (after && after.ordered && indentOf(lines[k]!) === indentOf(line)) {
    const thisNum = parseInt(line.match(/^(\d+)[.)]\s+/)![1]!, 10)
    // 编号**相同或更大** → 兄弟项 → 整个是一个列表（空行只是分隔）。
    // 模型会写 `1. / 1. / 1.`，那是同一个列表里的三项。
    //
    // 编号**变小** → 新的一节：章节的子项从 1 重新数
    // （`4. Next-Step Actions` 后面跟 `1. Check events`）。
    if (after.start >= thisNum) return false
    return true
  }

  // 空行之后不是列表项 → 是正文，形状对。
  return true
}

/**
 * 这一行是不是「有序列表当标题」？
 *
 * 判据：**形状对**（见 `isHeadingShape`）+ **还有另一个不同编号的章节**。
 *
 * 孤立的护栏：一个只写了一项的列表（`1. only item` + 空行 + 段落）在
 * 形状上与章节一模一样。但章节是成串的（`1.` `2.` `3.` `4.`）——
 * 没有同伴的那一条就是列表项。
 */
function isPseudoHeading(lines: string[], i: number): boolean {
  if (!isHeadingShape(lines, i)) return false
  const num = orderedNumber(lines[i]!)
  return lines.some((_, k) => k !== i && isHeadingShape(lines, k) && orderedNumber(lines[k]!) !== num)
}

/** `1. foo` 的 1。调用前那个行已经确认是有序列表项。 */
function orderedNumber(line: string): number {
  return parseInt(line.match(/^(\d+)[.)]\s+/)![1]!, 10)
}

/**
 * 列表的缩进层级。
 *
 * 一个列表项的标记可以缩进（`   1. child`）—— 缩进多少决定它比父项
 * 深几层。真实模型就是这么排的：章节下的子项常常缩进两格。
 *
 * 这里的缩进单位是**一个列表标记的宽度**：`- ` / `1. ` 都是三字符，
 * 所以一层的缩进是 3 而不是 4。定成 4 会把两格缩进的子项算成「不够
 * 缩进」，于是它又落回「续行」分支被拍平。
 */
const INDENT_UNIT = 3

/** 列表项的缩进列数。 */
function indentOf(line: string): number {
  const m = line.match(/^(\s*)/)
  return Math.floor((m ? m[1]!.length : 0) / INDENT_UNIT)
}

/** 这一行是不是一个列表标记？返回它的编号（无序列表返回 null）。 */
function markerOf(line: string): { ordered: boolean; start: number; text: string } | null {
  // **先去掉缩进。** 缩进决定层级，不决定它是不是列表项 —— 一个缩进的
  // `   1. child` 就是列表项，只是它比父项深一层。
  const trimmed = line.replace(/^\s+/, '')
  const o = trimmed.match(ORDERED_RE)
  if (o) {
    const num = trimmed.match(/^(\d+)[.)]\s+(.*)$/)
    return { ordered: true, start: num ? parseInt(num[1]!, 10) : 1, text: o[1]!.trim() }
  }
  const b = trimmed.match(BULLET_RE)
  if (b) return { ordered: false, start: 1, text: b[1]!.trim() }
  return null
}

/**
 * 读一个列表（可能带嵌套），从 `start` 开始，返回列表与下一个块的行号。
 *
 * **缩进决定层级。** 缩进更深的是子项，缩进相同的是兄弟项；子项自己的
 * 子项递归处理。子项的文字**不会**跑进父项的正文。
 *
 * **起始编号要记住。** 模型写 `3.` 开头时，渲染不能从 `1.` 开始 ——
 * 编号是读者定位内容的唯一线索，从 1 重来等于把内容顺序说错了。
 */
function parseList(lines: string[], start: number): { list: Block; next: number } {
  const first = markerOf(lines[start]!)!
  const ordered = first.ordered
  const baseIndent = indentOf(lines[start]!)
  const items: ListItem[] = []
  let i = start

  while (i < lines.length) {
    const line = lines[i]!
    if (line.trim() === '') {
      // 空行之后：
      //   - 还是同层的列表项 → 空行只是分隔，列表继续；
      //   - 是**缩进更深**的列表项 → 那是子项，继续（交给下面的缩进分支）；
      //   - 别的（正文、标题、代码块）→ 列表到此为止。
      //
      // 第三条是关键：`3. Severity` 后面跟空行再跟正文时，正文不能被
      // 当成「上一项的续行」—— 否则那一项的文字会与正文粘在一起，而
      // 编号项也会把下一个编号项吞进同一个列表。
      let next = i + 1
      while (next < lines.length && lines[next]!.trim() === '') next += 1
      if (next < lines.length) {
        const m = markerOf(lines[next]!)
        // 还得是**同一种**列表：`- one` 下面接 `1. first` 是两个块，
        // 不能拼成一个。
        if (m && m.ordered === ordered && indentOf(lines[next]!) >= baseIndent) {
          i = next
          continue
        }
      }
      break
    }

    const m = markerOf(line)
    if (!m || m.ordered !== ordered) {
      // 一行普通文字紧跟在列表项后面 = 它那一项的续行。
      if (items.length > 0 && !m) {
        const last = items[items.length - 1]!
        last.children.push(...parseInline(' ' + line.trim()))
        i += 1
        continue
      }
      break
    }

    const indent = indentOf(line)
    if (indent < baseIndent) break

    if (indent > baseIndent) {
      // 更深的缩进 = 子项。它自己的子项由递归处理。
      const child = parseList(lines, i)
      if (items.length > 0 && child.list.type === 'list') {
        const last = items[items.length - 1]!
        // 子列表的起始编号只摹一次（第一个子项所在那个列表的）。
        if (last.items.length === 0) last.itemsStart = child.list.start
        last.items.push(...child.list.items)
      }
      i = child.next
      continue
    }

    // 同级兄弟项。
    items.push({ children: parseInline(m.text), itemsStart: 1, items: [] })
    i += 1
  }

  return { list: { type: 'list', ordered, start: first.start, items }, next: i }
}

/**
 * 一行 Markdown 表格的单元格。
 *
 * 支持转义的竖线 `\|`（日志里的 `a|b` 常出现，不转义会被劈成两列）。
 * 去掉首尾的空管道，首尾空白去掉 —— 与 GFM 的单元格切分一致。
 */
function splitRow(line: string): string[] {
  const s = line.trim().replace(/^\|/, '').replace(/(?<!\\)\|$/, '')
  const cells: string[] = []
  let cur = ''
  for (let i = 0; i < s.length; i += 1) {
    const ch = s[i]!
    if (ch === '\\' && s[i + 1] === '|') {
      cur += '|'
      i += 1
      continue
    }
    if (ch === '|') {
      cells.push(cur.trim())
      cur = ''
      continue
    }
    cur += ch
  }
  cells.push(cur.trim())
  return cells
}

/** 分隔行（`|---|:--:|`）→ 每列对齐；不是分隔行返回 null。 */
function delimiterAligns(line: string): (('left' | 'right' | 'center') | null)[] | null {
  const cells = splitRow(line)
  if (cells.length === 0) return null
  const out: (('left' | 'right' | 'center') | null)[] = []
  for (const c of cells) {
    if (!/^:?-{1,}:?$/.test(c)) return null
    const left = c.startsWith(':')
    const right = c.endsWith(':')
    out.push(left && right ? 'center' : right ? 'right' : left ? 'left' : null)
  }
  return out
}

/** 这一行是不是表格的表头候选？（含未转义的竖线） */
function looksLikeTableRow(line: string): boolean {
  return line.trim() !== '' && /(?<!\\)\|/.test(line)
}

/**
 * 读一个 GFM 表格。调用前须确认 `start` 是表头、`start+1` 是分隔行。
 *
 * **列数不齐时补齐或截断。** 模型经常少写一两个 `|`（尤其最后一批行）——
 * 截断与补齐保证表格是矩形的，否则后面的单元格会错列，读者看到的
 * 「Pod 名」一栏里出现的是状态文字。
 */
function parseTable(
  lines: string[],
  start: number,
  align: (('left' | 'right' | 'center') | null)[],
): { table: Block; next: number } {
  const cols = align.length
  const shape = (raw: string[]): InlineNode[][] => {
    const padded = raw.slice(0, cols)
    while (padded.length < cols) padded.push('')
    return padded.map((c) => parseInline(c))
  }
  const header = shape(splitRow(lines[start]!))
  const rows: InlineNode[][][] = []
  let i = start + 2
  while (i < lines.length) {
    const l = lines[i]!
    if (!looksLikeTableRow(l) || delimiterAligns(l)) break
    rows.push(shape(splitRow(l)))
    i += 1
  }
  return { table: { type: 'table', header, align, rows }, next: i }
}

/** Block parsing. */
export function parseMarkdown(input: string): Block[] {
  const lines = input.replace(/\r\n/g, '\n').split('\n')
  const blocks: Block[] = []
  let i = 0

  const isBlank = (l: string) => l.trim() === ''

  while (i < lines.length) {
    const line = lines[i]!

    if (isBlank(line)) {
      i += 1
      continue
    }

    // Fenced code
    const fence = line.match(FENCE_RE)
    if (fence) {
      const lang = fence[1] ?? ''
      const body: string[] = []
      i += 1
      while (i < lines.length && !/^\s*```/.test(lines[i]!)) {
        body.push(lines[i]!)
        i += 1
      }
      i += 1 // closing fence
      blocks.push({ type: 'code', lang, code: body.join('\n') })
      continue
    }

    // Table: header row, delimiter row, then body rows.
    if (looksLikeTableRow(line) && i + 1 < lines.length) {
      const align = delimiterAligns(lines[i + 1]!)
      if (align && splitRow(line).length === align.length) {
        const { table, next } = parseTable(lines, i, align)
        blocks.push(table)
        i = next
        continue
      }
    }

    // Horizontal rule
    if (RULE_RE.test(line.trim())) {
      blocks.push({ type: 'rule' })
      i += 1
      continue
    }

    // Heading
    const heading = line.match(HEADING_RE)
    if (heading) {
      blocks.push({
        type: 'heading',
        level: Math.min(6, Math.max(2, heading[1]!.length)),
        children: parseInline(heading[2]!.trim()),
      })
      i += 1
      continue
    }

    // Block quote
    if (QUOTE_RE.test(line)) {
      const body: string[] = []
      while (i < lines.length && QUOTE_RE.test(lines[i]!)) {
        body.push(lines[i]!.match(QUOTE_RE)![1] ?? '')
        i += 1
      }
      blocks.push({ type: 'quote', children: parseInline(body.join('\n')) })
      continue
    }

    // List
    if (BULLET_RE.test(line) || ORDERED_RE.test(line)) {
      const isOrdered = ORDERED_RE.test(line)
      // **「1. 标题」这种写法。**
      //
      // 模型不一定用 `#` 写标题 —— 实测它常用「1. Root Cause」这种
      // 「有序列表当标题」的写法，而 prompt 没规定输出格式，模型就会
      // 自己选。读者看到它就明白那是章节。
      //
      // 判据：**单项 + 后面跟空行**。
      //   - `1. Root Cause` + 空行 + 段落 → 章节
      //   - `1. Check events` / `2. Verify probes` → 真列表（下一项紧跟）
      //   - `1. only item` + 空行 + 段落 → 孤立的列表项，不是章节
      //
      // 最后一条是关键：只看「单项 + 空行」会把真列表里的**单个**条目
      // 误判成标题，所以还要看**下一行是不是同级编号项** —— 是的话，
      // 它属于一个列表。
      if (isOrdered && isPseudoHeading(lines, i)) {
        const num = line.match(/^(\d+)[.)]\s+(.*)$/)!
        // **编号要留在标题里。** 读者靠它找「第 4 节」—— 四个标题都叫
        // 「Root Cause」那样的名字时，编号是唯一的区分。
        blocks.push({
          type: 'heading',
          level: 3,
          children: parseInline(`${num[1]}. ${num[2]!.trim()}`),
        })
        i += 1
        continue
      }
      const { list, next } = parseList(lines, i)
      blocks.push(list)
      i = next
      continue
    }

    // Paragraph: every line until a blank line or a block starter.
    const para: string[] = []
    while (i < lines.length) {
      const l = lines[i]!
      if (
        isBlank(l)
        || HEADING_RE.test(l)
        || BULLET_RE.test(l)
        || ORDERED_RE.test(l)
        || QUOTE_RE.test(l)
        || FENCE_RE.test(l)
        || RULE_RE.test(l.trim())
        || (looksLikeTableRow(l) && delimiterAligns(lines[i + 1] ?? ''))
      ) break
      para.push(l.trim())
      i += 1
    }
    if (para.length) {
      // Lines are kept, not joined with a space: a model that wraps a
      // Chinese sentence across two lines would otherwise gain a space in
      // the middle of a word.
      blocks.push({ type: 'p', children: parseInline(para.join('\n')) })
    }
  }

  return blocks
}
