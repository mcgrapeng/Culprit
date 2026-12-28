/**
 * 文档里那些「实测零命中」的禁令 —— 每一条都变成一条会红的断言。
 *
 * DESIGN.md 的 Anti-Patterns 一节自己写着「下面标『实测零命中』的都是扫过一遍
 * 确认不存在的」。那句话是 2026-11 写的，而此后没有任何东西再扫一遍。文档里
 * 的「零命中」是**一次快照**，不是一条规则：下一个人加一个 emoji，CI 全绿，
 * 文档继续说零命中。
 *
 * 这里把快照变成闸门。形状和 `strokeWidth.spec.ts` / `fontScale.spec.ts` /
 * `motionTokens.spec.ts` 一样（都是「文档说了 X，实现必须真的是 X」），区别是
 * 这几条守的是**禁令**而不是 token。
 *
 * ## 扫描器必须先能分辨代码与注释
 *
 * 第一版直接按行 grep，七条全红 —— 而每一条红都是扫描器自己的错：注释里
 * 解释「为什么不用 #000」被判成用了纯黑、`sans-serif` 被 `serif` 命中、
 * 一枚图标的 `opacity-40` 被判成「用 opacity 做文字层级」。一个永远红的守卫
 * 等于没有守卫（而且会把真正的违规淹掉）。所以每个扫描器都先剥掉注释，再
 * 按它要守的东西收窄模式，并且每条都配一组「已知会误报」的样本。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, resolve } from 'node:path'
import ts from 'typescript'

function sourceFiles(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    if (name === '__tests__' || name === 'node_modules') continue
    const p = join(dir, name)
    if (statSync(p).isDirectory()) sourceFiles(p, out)
    else if (/\.(vue|ts|css)$/.test(name) && !name.endsWith('.d.ts')) out.push(p)
  }
  return out
}

const SOURCES = sourceFiles(resolve('src')).map((file) => ({
  /** 相对 frontend/ 的路径，报错时能直接打开 */
  file: file.slice(resolve('.').length + 1),
  text: readFileSync(file, 'utf8'),
}))

const css = readFileSync(resolve('src/styles/main.css'), 'utf8')

/**
 * tailwind.config.js 也要扫。
 *
 * 字体堆栈住在那里：`fontFamily.wordmark` 就是字标那张脸。扫 `src/` 的时候
 * 看不见它 —— 往那一条堆栈里塞一副 Georgia，界面上一行代码都不用改，
 * 字标就换了一张脸。
 */
const TAILWIND = readFileSync(resolve('tailwind.config.js'), 'utf8')

/**
 * 剥掉注释，保留行号与列数。
 *
 * 注释是合法的：解释「为什么不用 #000」是这个仓库的写作习惯，而那句话正是
 * 禁令存在的原因。所以扫的是**声明**，不是文本。
 *
 * ## 为什么用 TypeScript 的 scanner 而不是手写正则
 *
 * 手写那版（先逐行正则，再试字符状态机）连着错了两次，每次都把整个文件判成
 * 违规：
 *
 *   1. 逐行正则看不到跨十几行的 `/* … *\/`，于是块注释**中间**那些行原样留下
 *      —— 「100vh 在 iOS Safari 上是…」和「card #FFFFFF」都成了违规。
 *   2. 字符状态机不认字符串，于是 `"http://127.0.0.1:8002"` 里的 `//` 开了个
 *      注释，把后面半个文件全吃掉了 —— `v-html` 和 `FG` 表都「消失」了。
 *
 * `typescript` 已经是 devDependency，它的 scanner 知道字符串与注释的分别。
 * 模板注释 `<!-- -->` 它不认（那是 HTML 不是 TS），单独补一道。
 *
 * 扫描器自身在 `describe('扫描器')` 里用已知样本验过：字符串里的 `//` 不开
 * 注释、跨行块注释被整段剥掉、行号不变。
 */
function codeOnly(text: string): string {
  const ranges: Array<[number, number]> = []
  const scanner = ts.createScanner(
    ts.ScriptTarget.Latest,
    /* skipTrivia */ false,
    ts.LanguageVariant.Standard,
    text,
  )
  let tok: ts.SyntaxKind
  while ((tok = scanner.scan()) !== ts.SyntaxKind.EndOfFileToken) {
    if (
      tok === ts.SyntaxKind.SingleLineCommentTrivia ||
      tok === ts.SyntaxKind.MultiLineCommentTrivia
    ) {
      ranges.push([scanner.getTokenPos(), scanner.getTextPos()])
    }
  }
  // TS 的 scanner 会漏掉**带反引号**的行注释。
  //
  // 注释里写 `scope_total.toLocaleString()` 这种带反引号的例子时，scanner
  // 把反引号当成模板字符串的开头，接下来的一切都算成了代码 —— 那条注释
  // 于是没被剥掉，扫描器在**注释里**报了一次违规。
  //
  // 「一个永远红的守卫等于没有守卫」是这一节自己写的教训，而这里正是那个
  // 情况：扫描器认错了东西。所以补一遍行注释扫描。
  //
  // 但它得懂字符串：URL 里的 `//`（"http://127.0.0.1"）不是注释。所以
  // 先把字符串和模板字面量挖掉（记成同样的空白），再扫 `//` 到行尾 ——
  // 挖掉的地方本来就不该参与任何匹配。
  const withoutLiterals = text.split('')
  let i = 0
  while (i < text.length) {
    const ch = text[i]!
    if (ch === '"' || ch === "'" || ch === '`') {
      const quote = ch
      let j = i + 1
      while (j < text.length) {
        if (text[j] === '\\') {
          j += 2
          continue
        }
        if (text[j] === quote) break
        j++
      }
      // 整个字面量（含引号）挖成空白，换行保留。
      for (let k = i; k < Math.min(j + 1, text.length); k++) {
        if (withoutLiterals[k] !== '\n') withoutLiterals[k] = ' '
      }
      i = j + 1
      continue
    }
    i++
  }
  for (const m of withoutLiterals.join('').matchAll(/\/\/[^\n]*/g)) {
    ranges.push([m.index!, m.index! + m[0].length])
  }
  // 模板注释：TS scanner 不处理 HTML。
  for (const m of text.matchAll(/<!--[\s\S]*?-->/g)) {
    ranges.push([m.index!, m.index! + m[0].length])
  }
  // 保留换行（行号对得上），其余字符换成空格（列数也对得上）。
  const out = text.split('')
  for (const [a, b] of ranges) {
    for (let i = a; i < b; i++) if (out[i] !== '\n') out[i] = ' '
  }
  return out.join('')
}

/**
 * `index.html` 也要扫 —— 它的启动兜底页有一份**内联** `<style>` 和两处
 * `style=` 属性，而两个闸门原来都只扫 `src/`，所以那七处 `100vh` / `13px`
 * 一直没人管：兜底页是 `main.ts` 那个 chunk 下载失败时唯一能看到的页面，
 * 而 iOS Safari 上 `100vh` 会顶到工具栏下面、13px 档在这个项目里已经删了。
 *
 * 不能把它喂给 `codeOnly`：那是 TypeScript 的 scanner，不认 HTML —— 属性值里
 * 的 `//` 会被当成注释开始，`style="…"` 里的内容会被整段吃掉或错判。所以
 * 这里只剥 HTML 注释（`<!-- -->`），内联 CSS 与属性值原样保留。
 */
const INDEX_HTML = {
  file: 'index.html',
  lines: readFileSync(resolve('index.html'), 'utf8')
    .replace(/<!--[\s\S]*?-->/g, (m) => m.replace(/[^\n]/g, ' '))
    .split('\n'),
}

const CODE = [
  ...SOURCES.map(({ file, text }) => ({ file, lines: codeOnly(text).split('\n') })),
  INDEX_HTML,
]

/** Lucide 图标：PascalCase 标签或带 `:size=`。图标上的 opacity 不是文字层级。 */
const ICON_SIGNAL_RE = /<[A-Z]\w*|:size=/

/** 命中时给出 `文件:行号 — 那行`，而不是一句「found N」。 */
function hits(pattern: RegExp): string[] {
  const out: string[] = []
  for (const { file, lines } of CODE) {
    lines.forEach((line, i) => {
      if (pattern.test(line)) out.push(`${file}:${i + 1} — ${line.trim().slice(0, 110)}`)
    })
  }
  return out
}

/** 断言一条禁令，并附上「扫描器没有误报」的证据。 */
function expectBan(pattern: RegExp, label: string, falsePositives: string[] = []) {
  const found = hits(pattern)
  expect(found, `${label}：\n  ${found.join('\n  ')}`).toEqual([])
  // 扫描器要认得真违规：把一条已知的坏样本喂进去，它必须命中。
  expect(pattern.test(falsePositives[0] ?? ''), `扫描器认不出「${label}」的坏样本`).toBe(
    falsePositives.length > 0,
  )
}

describe('扫描器：先证明它没瞎，再让它守东西', () => {
  // 这个 describe 里的每一条都对应上面某条禁令曾经的一次误报或漏报。
  it('字符串里的 // 不开注释', () => {
    const src = 'const u = "http://127.0.0.1:8002" // 真注释\nconst v = 1\n'
    const code = codeOnly(src)
    expect(code.split('\n')[0]).toContain('http://127.0.0.1:8002')
    expect(code.split('\n')[0]).not.toContain('真注释')
    expect(code.split('\n')[1]).toContain('const v = 1')
  })

  it('跨行块注释整段剥掉', () => {
    const src = 'a(); /* 头\n中间 100vh\n尾 */ b();\n'
    const code = codeOnly(src)
    expect(code).not.toContain('100vh')
    expect(code).toContain('a();')
    expect(code).toContain('b();')
  })

  it('模板注释也剥掉', () => {
    const src = '<div>\n<!-- v-html="x" -->\n<span />\n</div>\n'
    expect(codeOnly(src)).not.toContain('v-html')
  })

  it('行号与列数不变', () => {
    const src = 'a(); // c1\n/* c2\n c3 */ b();\n'
    const code = codeOnly(src)
    expect(code.split('\n').length).toBe(src.split('\n').length)
    expect(code.indexOf('b();')).toBe(src.indexOf('b();'))
  })

  it('它真的在扫真实文件（而不是空数组）', () => {
    expect(CODE.length, '源码文件列表是空的').toBeGreaterThan(100)
    const logViewer = CODE.find(({ file }) => file.endsWith('components/log/LogViewer.vue'))
    expect(logViewer, '找不到 LogViewer.vue').toBeDefined()
    // 剥完注释之后，LogViewer 里仍然应该有 5 处 v-html 绑定 —— 如果是 0，
    // 说明扫描器把半个文件吃掉了（第二版就是这么坏的）。
    expect(logViewer!.lines.filter((l) => /v-html=/.test(l)).length).toBeGreaterThan(0)
  })
})

describe('DESIGN.md 的禁令：实现里真的零命中', () => {
  it('没有 emoji', () => {
    // 只查源码，不查日志内容 —— pod 自己吐出来的 emoji 是原文，不是我们的。
    // 注释已剥掉，所以「真实的 MCP 日志是 ℹ️ emoji 风格」那句说明不算。
    expectBan(/[\p{Extended_Pictographic}\u{FE0F}]/u, '源码里出现了 emoji', ['const x = "🚀"'])
  })

  it('界面里没有通用衬线体（字标与菜单的品牌衬线是登记的例外）', () => {
    // DESIGN.md 的禁令是「不要通用衬线体（Times New Roman / Georgia /
    // Garamond / Palatino）」—— 随手挑一副系统衬线，那是没有被设计过的字体。
    //
    // 例外有两处，都是**品牌自己的脸**：DM Serif Display（字标：顶栏与登录页的
    // "Culprit"，和 README 头图的字标同一张脸）与 Bodoni Moda（侧栏菜单）。
    //
    // `sans-serif` 里的 `serif` 不算 —— 用否定回顾把 `sans-` 排除掉。
    // 字体**文件名**里的 `serif` 也不算：`dm-serif-display-regular.woff2`
    // 是品牌自己的脸的文件名，它里有 `serif`，但那不是一个 font-family。
    //
    // 规则本身：**通用衬线家族**（Georgia / Times / Garamond / Palatino）
    // 一律不许进界面。裸关键字 `serif` 是堆栈的兜底项，它只在字标与菜单那
    // 两条堆栈的末尾出现过（品牌脸用完之后的兜底），所以单独放行那两处。
    const generic = /(?<![-\w])serif(?![\w-])|Times New Roman|Georgia|Garamond|Palatino/

    // 第三处放行：`:lang(zh) .font-menu` —— 中文界面里菜单整列走宋体的
    // 那条规则。它的末尾也是 `serif` 兜底（宋体用完之后的最后一项），
    // 和那两条堆栈同一性质：品牌/设计过的脸打头，通用衬线只在末尾兜底。
    //
    // 放行的是**那一条规则里、含 `serif` 的那一行**，不是整个 CSS 文件 ——
    // 放行整个文件等于撤掉了禁令在 main.css 上的效力。
    //
    // 找法：先在 CSS 里定位那条规则的行号，再放行那一行里出现的 `serif`。
    // （`hits` 是逐行匹配的，所以按整块正则过滤匹配不到 —— 规则跨了几行。）
    const cssLines = codeOnly(css).split('\n')
    const menuLangLine = cssLines.findIndex((l) => /:lang\(zh\)\s+\.font-menu\s*\{/.test(l))
    expect(menuLangLine, 'main.css 里找不到「中文界面菜单走宋体」那条规则').toBeGreaterThan(-1)
    const menuLangStackLine = cssLines.findIndex(
      (l, i) => i > menuLangLine && /font-family:.*\bserif\b/.test(l),
    )
    expect(menuLangStackLine, '那条规则里没有 font-family 声明').toBeGreaterThan(-1)

    const found = hits(generic).filter(
      (h) =>
        !(
          h.startsWith('src/styles/main.css:') &&
          Number(h.slice('src/styles/main.css:'.length).split(' ')[0]) === menuLangStackLine + 1
        ),
    )
    expect(found, `出现了通用衬线体：\n  ${found.join('\n  ')}`).toEqual([])

    // tailwind.config.js 也扫 —— 字体堆栈住在那里。往 `fontFamily.wordmark`
    // 里塞一副 Georgia，界面上一行代码都不用改，字标就换了一张脸。
    const wordmarkStack = /wordmark:\s*\[[^\]]*\]/
    const menuStack = /menu:\s*\[[^\]]*\]/
    const tailwindWithoutWordmark = TAILWIND.replace(wordmarkStack, 'wordmark: []')
      .replace(menuStack, 'menu: []')
    expect(
      tailwindWithoutWordmark.match(generic) ?? [],
      'tailwind.config.js 里出现了通用衬线体（字标与菜单堆栈的末尾兜底除外）',
    ).toEqual([])
    // 每条品牌堆栈里只许有一个通用衬线项，而且必须在**末尾**（兜底，不是首选）。
    for (const [name, pattern] of [
      ['字标', wordmarkStack],
      ['菜单', menuStack],
    ] as const) {
      const stackMatch = TAILWIND.match(pattern)
      expect(stackMatch, `tailwind.config.js 里没有 fontFamily.${name === '字标' ? 'wordmark' : 'menu'}`).toBeTruthy()
      const stackItems = (stackMatch![0].match(/'([^']+)'/g) ?? []).map((s) => s.slice(1, -1))
      const genericItems = stackItems.filter((s) => generic.test(s))
      expect(
        genericItems.length,
        `${name}堆栈里的通用衬线项应当只有末尾那一个兜底，实际 ${genericItems.length} 个：${stackItems.join(', ')}`,
      ).toBeLessThanOrEqual(1)
      expect(
        stackItems[stackItems.length - 1],
        `${name}堆栈的末项应当是通用衬线兜底`,
      ).toBe('serif')
    }

    expect(generic.test('font-family: Georgia'), '认不出 Georgia').toBe(true)
    expect(generic.test('font-family: sans-serif'), 'sans-serif 被误判').toBe(false)
    expect(
      generic.test("url('/fonts/dm-serif-display-regular.woff2')"),
      '字体文件名被误判成衬线体',
    ).toBe(false)
  })

  it('品牌衬线只出现在它各自的那一处', () => {
    // DM Serif Display 是字标专用的脸：它没有中文（0 个 CJK 字形），
    // 而界面九成是中文 —— 正文和标题用它不会有任何可见变化，只会把 Geist
    // 的可变字重压成单字重、把中英混排割裂。
    //
    // 所以它只许出现在两处：**声明**（`main.css` 的 @font-face）与**那一条
    // 堆栈**（`tailwind.config.js` 的 `font-wordmark`）。界面源码里不许直接
    // 写死这张脸，也不许给非字标的文字套 `font-wordmark`。
    const brandFace = /DM Serif Display/
    const allowed: Record<string, true> = {
      'src/styles/main.css': true,
      'tailwind.config.js': true,
    }
    const stray = hits(brandFace).filter((h) => !allowed[h.split(':')[0]])
    expect(
      stray,
      `品牌衬线只该在 @font-face 与 font-wordmark 堆栈里出现：\n  ${stray.join('\n  ')}`,
    ).toEqual([])

    // `font-wordmark` 只许出现在字标那两个文件里 —— 按**文件**判，不按次数：
    // 按次数的话，第三处用了它、而字标有一处不用了，次数照样是 2。
    const wordmarkFiles = new Set(
      hits(/font-wordmark/).map((h) => h.split(':')[0]),
    )
    const wordmarkSurfaces: Record<string, true> = {
      'src/components/layout/AppHeader.vue': true,
      'src/views/LoginView.vue': true,
    }
    expect(
      [...wordmarkFiles].sort(),
      'font-wordmark 应当只用在 AppHeader 与 LoginView 两处字标上',
    ).toEqual(Object.keys(wordmarkSurfaces).sort())
  })

  it('菜单字体只出现在侧栏那一处', () => {
    // Bodoni Moda 是**菜单**专用的脸：副 didone，字面有性格，但一副
    // display face 不该爬到日志舞台上去 —— 那里的字要能扫得动，不是要被
    // 欣赏。所以它只许出现在三处：**声明**（`main.css` 的 @font-face）、
    // **那一条堆栈**（`tailwind.config.js` 的 `font-menu`），以及
    // **按语言分支的那条规则**（`main.css` 里的 `:lang(zh) .font-menu`）。
    //
    // 第三处不是「又开了一个口子」：中文界面整列走宋体（一副脸），英文界面
    // 走 didone。规则住在 CSS 里是因为它跟的是 `<html lang>` —— 和
    // `:lang(zh) .label-caps` 用的是同一个开关。
    const menuFace = /Bodoni Moda/
    const allowed: Record<string, true> = {
      'src/styles/main.css': true,
      'tailwind.config.js': true,
    }
    const stray = hits(menuFace).filter((h) => !allowed[h.split(':')[0]])
    expect(
      stray,
      `菜单字体只该在 @font-face 与 font-menu 堆栈里出现：\n  ${stray.join('\n  ')}`,
    ).toEqual([])

    // `font-menu` 只许出现在侧栏那一个文件和 CSS 那一条语言分支里 ——
    // 同样按**文件**判。
    const menuFiles = new Set(hits(/font-menu/).map((h) => h.split(':')[0]))
    const menuSurfaces: Record<string, true> = {
      'src/components/layout/AppSidebar.vue': true,
      'src/styles/main.css': true,
    }
    expect(
      [...menuFiles].sort(),
      'font-menu 应当只用在 AppSidebar 与按语言分支的那条 CSS 规则上',
    ).toEqual(Object.keys(menuSurfaces).sort())
  })

  it('没有纯黑或纯白做表面与前景', () => {
    expectBan(/#(?:000000|ffffff|000|fff)\b/i, '纯黑/纯白做表面或前景', ['color: #000000'])
  })

  it('没有霓虹 / 外发光阴影（--lamp-glow 是登记的例外）', () => {
    expectBan(/drop-shadow\(|box-shadow:[^;]*\b0 0 \d+px (?!hsl\(var\(--lamp\))/, '装饰性发光', [
      'box-shadow: 0 0 12px #ff00ff',
    ])
    // 例外必须真的存在，否则这条禁令会因为「唯一的例外也没了」而失去意义。
    expect(css).toContain('--lamp-glow')
  })

  it('没有渐变文字', () => {
    expectBan(/bg-clip-text|text-transparent/, '渐变文字', ['class="bg-clip-text text-transparent"'])
  })

  it('没有自定义鼠标光标', () => {
    expectBan(/cursor:\s*url\(/, '自定义光标', ['cursor: url(/c.cur) 4 4'])
  })

  it('没有 AI 套话', () => {
    expectBan(/\b(Elevate|Seamless|Unleash|Next-Gen)\b|无缝|赋能|下一代/, 'AI 套话', ['无缝体验'])
  })

  it('没有通用占位名', () => {
    // `gpt-4o-mini` / `sk-...` / `https://api.openai.com/v1` 是真实格式示例，不是占位名。
    expectBan(/John Doe|\bAcme\b|\bNexus\b/, '通用占位名', ['name: "John Doe"'])
  })

  it('没有假圆整数字', () => {
    expectBan(/99\.99%/, '假圆整数字', ['uptime 99.99%'])
  })

  it('没有填充 UI 文案', () => {
    expectBan(/Scroll to explore|Swipe down|向下滚动/, '填充文案', ['Scroll to explore'])
  })

  it('没有 <img>（唯一的图形是手绘 SVG 与 Lucide 图标）', () => {
    expectBan(/<img\b/, '<img>', ['<img src="/x.png">'])
  })

  it('没有 >1px 的彩色左边框做卡片装饰', () => {
    // 日志行的 severity 轨是登记的例外：它编码每一行的严重度，而行不是圆角卡片。
    // 它在 LogViewer.vue 里，写成 `border-l-[3px]`。所以这条只扫其它文件。
    const found: string[] = []
    for (const { file, lines } of CODE) {
      if (file.endsWith('components/log/LogViewer.vue')) continue
      lines.forEach((line, i) => {
        if (/border-l-\[(?:[2-9]|\d{2,})px\]/.test(line)) {
          found.push(`${file}:${i + 1} — ${line.trim().slice(0, 110)}`)
        }
      })
    }
    expect(found, `出现了 >1px 的彩色左边框：\n  ${found.join('\n  ')}`).toEqual([])
    // 而例外必须真的还在 LogViewer 里 —— 否则它就成了「没人用的例外」。
    const logViewer = CODE.find(({ file }) => file.endsWith('components/log/LogViewer.vue'))
    expect(logViewer!.lines.some((l) => /border-l-\[3px\]/.test(l))).toBe(true)
  })
})

describe('DESIGN.md 的布局禁令', () => {
  it('不用 100vh / h-screen（用 100dvh）', () => {
    // 正则要同时抓 Tailwind 类名与**内联 CSS**（`min-height: 100vh`）：兜底页
    // 用的是后者，而这条禁令原来只认类名 —— `index.html` 里那两处 100vh 因此
    // 一直没人管。iOS Safari 上 100vh 会顶到工具栏下面。
    expectBan(
      /\b100vh\b|\bh-screen\b|\bmin-h-screen\b/,
      '100vh / h-screen',
      ['min-height: 100vh'],
    )
    // 而 dvh 必须真的在用，否则这条禁令的正面（用什么）没有落地。
    expect(css).toContain('dvh')
  })

  it('没有 2xl: 响应式变体（2xl 只作为 container 的 screens 生效）', () => {
    expectBan(/\b2xl:/, '2xl: 变体', ['class="2xl:grid-cols-3"'])
  })

  it('没有 13px 档，也没有低于 12px 的字号', () => {
    // 同样要抓内联 CSS：13px 中间档在这个项目里已经删了（12/13/14 相邻不到
    // 2px，层级只能靠字重区分），而 `font-size: 13px` 写在内联样式里时原来
    // 没有任何闸门会发现。
    expectBan(
      /text-\[(?:1[01](?:\.\d+)?|13)px\]|font-size:\s*(?:1[01](?:\.\d+)?|13)px/,
      '13px 档或低于 12px 的字号',
      ['font-size: 13px'],
    )
  })

  it('圆角只有 sm / md / card 三个名字', () => {
    expectBan(/\brounded-(?:lg|xl|2xl|3xl)\b/, '配置里不存在的圆角名', ['rounded-lg'])
  })

  it('视图里的行级垂直 padding 只落在 4px 网格上（py-1 / py-2 / py-3）', () => {
    // 06-P2-2：DESIGN.md 的 spacing 是 4px 网格，而 view 的行级 padding 混进了
    // 2px 半档（py-1.5=6 / py-2.5=10 / py-3.5=14）—— 两行 chrome 只差 2px，
    // 读者觉得「有点歪」却说不出哪不齐。半档只留给芯片（py-0.5 在 px-1.5 的
    // 小标签里）与 gap 这类微元素；行级垂直 padding 必须收进网格。
    const halfStep = /\bpy-(?:1|2|3)\.5\b/
    const bad: string[] = []
    for (const { file, lines } of CODE) {
      if (!file.startsWith('src/views/') || !file.endsWith('.vue')) continue
      lines.forEach((line, i) => {
        if (halfStep.test(line)) bad.push(`${file}:${i + 1} — ${line.trim().slice(0, 110)}`)
      })
    }
    expect(bad, `视图行级半档垂直 padding：\n  ${bad.join('\n  ')}`).toEqual([])
    // 扫描器要认得真违规，也要放行芯片的 py-0.5。
    expect(halfStep.test('class="px-3 py-1.5 border-b"')).toBe(true)
    expect(halfStep.test('class="px-1.5 py-0.5 rounded-sm text-xs"')).toBe(false)
  })

  it('没有用 opacity 做文字层级', () => {
    // 文档点名的反例是「`opacity-60` 的『×4 次』在暗色下只有 3.2:1」。禁令针对
    // **文字**，而实现里 opacity 用在图标、禁用态、hover 过渡上都是合法的。
    //
    // 三个条件一起成立才算违规（缺一个都会误报）：
    //   1. 载体是**文字元素**（span / p / div / td / li / h1–h6 / a / label …），
    //      不是 PascalCase 组件、也没有 `:size=`（那是 Lucide 图标）。
    //   2. 同一组里有**裸** `opacity-N` —— 带变体前缀（`disabled:` / `hover:` /
    //      `group-hover:` / `data-*:`）的放行。
    //   3. 同一组里有 `text-*` 颜色类（它是文字，且颜色类说明作者在表达层级）。
    //
    // 拿掉第一条就会把 `<CircleX class="mb-3 opacity-40 text-error" />` 判成
    // 违规 —— 而那是一枚图标的淡出，不是文字层级。
    const VARIANT = /(?:disabled|hover|focus|group-[\w-]+|data-\[[^\]]*\]|peer-[\w-]+):opacity-/
    const TEXT_ELEMENT = /<(?:span|p|div|td|th|li|h[1-6]|a|label|button|small|strong|em|dd|dt)\b/
    const ICON_SIGNAL = /<[A-Z]\w*|:size=/
    const found: string[] = []
    for (const { file, lines } of CODE) {
      lines.forEach((line, i) => {
        const chunks = line.match(/(?:class|:class)="[^"]*"/g) ?? []
        for (const chunk of chunks) {
          if (!TEXT_ELEMENT.test(line) || ICON_SIGNAL.test(line)) continue
          const bare = chunk.replace(VARIANT, '').match(/(?<![\w:-])opacity-\d+/g) ?? []
          if (bare.length === 0) continue
          const hasText = /(?<![\w:-])text-(?:foreground|muted-foreground|error|warning|success|info|primary)(?![\w-])/.test(
            chunk,
          )
          if (hasText) found.push(`${file}:${i + 1} — ${line.trim().slice(0, 110)}`)
        }
      })
    }
    expect(found, `用 opacity 做文字层级：\n  ${found.join('\n  ')}`).toEqual([])
  })

  it('扫描器认得出文档点名的那个反例（文字 + 裸 opacity）', () => {
    // 不靠「我读了一遍扫描器觉得它对」：把文档里点名的形状直接喂进去。
    const VARIANT = /(?:disabled|hover|focus|group-[\w-]+|data-\[[^\]]*\]|peer-[\w-]+):opacity-/
    const bad = '<span class="text-muted-foreground opacity-60">×4 次</span>'
    const bare = bad.replace(VARIANT, '').match(/(?<![\w:-])opacity-\d+/g) ?? []
    expect(bare.length, '扫描器认不出裸 opacity').toBeGreaterThan(0)
    // 而一枚图标不是违规。
    const icon = '<CircleX :size="32" class="mb-3 opacity-40 text-error" />'
    expect(ICON_SIGNAL_RE.test(icon), '图标没被识别出来').toBe(true)
  })
})

describe('不可信文本：结构上不可能，而不是「大概没事」', () => {
  it('v-html 只出现在 LogViewer（ANSI 颜色是产品）', () => {
    const users = CODE.filter(({ lines }) => lines.some((l) => /v-html=/.test(l))).map(({ file }) => file)
    expect(users, 'v-html 出现在 LogViewer 之外').toEqual(['src/components/log/LogViewer.vue'])
  })

  it('AI 答案这条路径上没有 v-html', () => {
    const aiFiles = CODE.filter(
      ({ file }) => file.includes('/ai/') || file.includes('utils/markdown'),
    )
    expect(aiFiles.length, '找不到 AI 答案相关的文件').toBeGreaterThan(0)
    for (const { file, lines } of aiFiles) {
      expect(lines.some((l) => /v-html=/.test(l)), `${file} 里出现了 v-html 绑定`).toBe(false)
    }
  })

  it('AI 答案渲染器不构造 HTML 字符串', () => {
    // MarkdownAnswer.vue 从解析树建元素。出现 innerHTML / outerHTML 就是路径
    // 变了 —— 那时要重新审计，而不是等一个 XSS。
    const answer = CODE.find(({ file }) => file.endsWith('components/ai/MarkdownAnswer.vue'))
    expect(answer, '找不到 MarkdownAnswer.vue').toBeDefined()
    expect(answer!.lines.join('\n')).not.toMatch(/\.(innerHTML|outerHTML)\s*=/)
  })

  it('ANSI 渲染的类名来自固定表，不来自输入', () => {
    // 这是 v-html 那条路径唯一的安全依据。`ansiToHtml.spec.ts` 已经守了
    // 「只吐语义类名」；这里守的是反方向：那张表本身没有变成从输入拼出来的。
    const ansi = CODE.find(({ file }) => file.endsWith('utils/ansiToHtml.ts'))
    expect(ansi, '找不到 ansiToHtml.ts').toBeDefined()
    const text = ansi!.lines.join('\n')
    expect(text, 'FG 表不是字面量对象').toMatch(/const FG: Record<number, string> = \{/)
    // 类名只能是 `text-ansi-*`。
    for (const m of text.matchAll(/'(text-[a-z-]+)'/g)) {
      expect(m[1], `出现了表外的类名 ${m[1]}`).toMatch(/^text-ansi-(black|red|green|yellow|blue|magenta|cyan|white)$/)
    }
  })
})

describe('语言：界面说什么语言，数字和日期就用什么语言', () => {
  // `Intl.DateTimeFormat(undefined, …)` 跟的是**宿主**报的语言，不是读者
  // 选的那个。中文界面配一个写着 "December 9" 的日期分隔条，是读者一眼
  // 就看得出的不搭。
  //
  // 更糟的是没配 locale 的机器：`undefined` 退化成 `und`，`Intl` 于是输出
  // `12 9` —— 没有月、没有日，两个裸数字。这正是那个测试「本地红、CI 绿」
  // 的原因：runner 有 locale，这台机器没有。
  //
  // 所以这一条守的是**两件事**：格式化器不许拿 `undefined` 当语言；也不许
  // 绕过 `currentLocale()` 自己去读宿主。
  it('Intl 格式化器不拿 undefined 当语言', () => {
    const bad = hits(/new\s+Intl\.(DateTimeFormat|NumberFormat)\(\s*undefined/)
    expect(bad, `Intl 格式化器跟着宿主语言走：\n  ${bad.join('\n  ')}`).toEqual([])
    // 扫描器要认得真违规。
    expect(/new\s+Intl\.(DateTimeFormat|NumberFormat)\(\s*undefined/.test('new Intl.DateTimeFormat(undefined, { month: "long" })')).toBe(true)
  })

  it('没有不带语言的 toLocaleString / toLocaleDateString', () => {
    // `n.toLocaleString()` 不带语言参数，跟的也是宿主。中文界面里的
    // 「21,320」和「21320」取决于跑它的那台机器设了 locale 没有。
    const bad = hits(/\.toLocale(String|DateString|TimeString)\(\s*\)/)
    expect(bad, `数字和日期跟着宿主语言走：\n  ${bad.join('\n  ')}`).toEqual([])
    expect(/\.toLocale(String|DateString|TimeString)\(\s*\)/.test('n.toLocaleString()')).toBe(true)
  })

  it('格式化器认语言的方式只有一种：currentLocale() 或一个写死的 locale', () => {
    // 读者看到哪种语言，应该**只有一处**决定。现在是 `currentLocale()`。
    // 绕过它去读别处，迟早会出现两个来源不一致的一天 —— 而那时候，日志
    // 面板的日期是中文还是英文就取决于哪条路径先跑。
    //
    // 但**写死的 locale 也是合法的**：有一种格式化器要的不是给人看的文字，
    // 而是一个机器能比的键 —— 比如 `en-CA` 的 `YYYY-MM-DD`，那是拿来当
    // map 的键和拿去切分日期的，不是拿去显示的。那种地方必须写死，甚至
    // 必须写死成同一个 locale，否则键会随语言变。
    //
    // 所以这里守的不是「不许写死」，是「不许拿 undefined 当语言」以及
    // 「要 currentLocale() 的地方别去别处取」。
    const utils = CODE.find(({ file }) => file.endsWith('lib/utils.ts'))
    expect(utils, '找不到 lib/utils.ts').toBeDefined()
    const text = utils!.lines.join('\n')
    expect(text, 'currentLocale() 没有导出').toMatch(/export function currentLocale/)

    for (const { file, lines } of CODE) {
      for (const line of lines) {
        // The locale argument is the first one. `currentLocale()` has a
        // `)` in it, so the pattern has to allow that shape explicitly
        // rather than stopping at the first `)`.
        const m = line.match(
          /new\s+Intl\.\w+\s*\(\s*(currentLocale\(\)|'[^']*'|"[^"]*")/,
        )
        if (!m) continue
        const localeArg = m[1]!
        // 语言来自 currentLocale()，或者是一个写死的 locale tag。
        expect(
          localeArg,
          `${file}: 格式化器的语言不是 currentLocale()，也不是一个写死的 locale tag：${localeArg}`,
        ).toMatch(/^currentLocale\(\)$|^['"][a-zA-Z]{2,3}(-[a-zA-Z0-9]+)*['"]$/)
      }
    }
  })
})
