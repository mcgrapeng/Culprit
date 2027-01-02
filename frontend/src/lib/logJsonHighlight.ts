/**
 * JSON 展开块的着色 —— 只染 **key**，值一律前景色。
 *
 * 从 `LogViewer.vue` 里抽出来的纯函数（原来是两段内联在组件里）。
 *
 * ## 为什么只有 key 有颜色
 *
 * 原来 key 蓝、字符串绿、布尔红、数字琥珀 —— 四种颜色说四种事，而它们说
 * 的都不是这四件事：
 *
 * - 绿在这个产品里是「就绪」→ 于是每一个 `status` 的值都在说「就绪」；
 * - 红是「坏了」→ 于是每一个 `false` 都在说「坏了」。
 *
 * Signal Rule（`DESIGN.md`）：状态色只在表达状态时出现。JSON 的值是**数据**，
 * 不是信号。唯一保留颜色的是 key —— 它是**结构**，读者靠它认出这是哪一层
 * 字段。
 */

/** 一行着色后的产物（模板按它渲染行号 / 缩进 / HTML）。 */
export interface JsonLineHtml {
  num: number
  indent: number
  html: string
}

/**
 * 一行的 JSON token 着色。
 *
 * 用一段正则一次走完（字符串 / 布尔 null / 数字），而不是先 `JSON.parse`
 * 再重建 —— 输入已经是 `JSON.stringify(..., null, 2)` 的输出，形状是确定的。
 *
 * HTML 转义是**必须**的：日志内容里有 `<` 与 `&`，而这些字符串会走
 * `v-html` 进 DOM。
 */
export function tokenizeJsonLine(line: string): string {
  return line
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(
      /("(?:\\.|[^"\\])*")(\s*:)?|(\b(?:true|false|null)\b)|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/g,
      (m, str, colon, bool, num) => {
        if (str !== undefined) {
          // 带冒号的是 key（结构）→ 信息蓝；不带的是值（数据）→ 前景色。
          return colon !== undefined
            ? `<span class="text-info">${str}</span>${colon}`
            : `<span class="text-foreground">${str}</span>`
        }
        // 布尔与数字都是数据，不是信号。
        if (bool !== undefined) return `<span class="text-foreground">${bool}</span>`
        if (num !== undefined) return `<span class="text-foreground">${num}</span>`
        return m
      },
    )
}

/**
 * 把一个已解析的 JSON 值拍成带行号与缩进的着色行。
 *
 * `indent` 是**层级**（0 / 1 / 2…），不是空格数 —— 模板按它算左边距，
 * 所以把「2 空格 = 1 层」这个转换留在这里。
 */
export function formatJsonLines(parsed: unknown): JsonLineHtml[] {
  if (parsed === null || parsed === undefined) return []
  const text = JSON.stringify(parsed, null, 2)
  if (text === undefined) return []
  const out: JsonLineHtml[] = []
  for (const [i, srcLine] of text.split('\n').entries()) {
    const m = srcLine.match(/^( *)/)
    const indent = (m?.[1].length ?? 0) / 2
    const stripped = srcLine.slice(m?.[1].length ?? 0)
    out.push({ num: i + 1, indent, html: tokenizeJsonLine(stripped) })
  }
  return out
}
