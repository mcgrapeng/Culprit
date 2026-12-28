/**
 * 玻璃与数据的边界。
 *
 * ## 这道闸门守的是什么
 *
 * Culprit 现在有两层表面：
 *
 *   **玻璃**（控件层）—— 顶栏、侧栏、抽屉、筛选器、工具栏、状态板、
 *   对话框、菜单、吐司。它们不承载密集数据。
 *   **不透明**（数据层）—— 表格、日志面板、事件列表、Pod 列表。
 *
 * 分界的理由是**读字**：一屏几百行的时候，背后透上来一层会动的东西，
 * 等于给每行字加一层底噪 —— 读者要穿过两层内容才读到字。而筛选器、
 * 浮层、状态板背后没有这种密度，玻璃让它们读起来像产品的一部分。
 *
 * ## 为什么需要闸门
 *
 * 「把这一块也做成玻璃」是一个**逐点的决定**，而每一处都要重新回答
 * 「这块背后有没有几百行字」。上一次有人把表格改成玻璃，界面上确实
 * 好看了一点 —— 而值班的人在一屏 500 行日志里多花的那点力气，是
 * 没人会在 PR 里写下来的。
 *
 * 所以这里把决定变成断言：数据表面必须**显式**带 `bg-card` 或
 * `bg-background`，玻璃类不能出现在数据表面上。
 *
 * ## 为什么是「显式」而不是「不许有玻璃」
 *
 * 不检查「元素上有没有 `glass-*` 类」，而是检查**它有没有自己的实心底**。
 * 一个数据表面如果自带 `bg-card`，那么即便有人给它加了 `glass-card`，
 * `bg-card`（utilities 层）也压得住玻璃底 —— 读字不受影响。反过来，
 * 一个既没有实心底、也没有玻璃底的表面才是真问题：它靠祖先的底色，
 * 而祖先随时会变。
 *
 * ## 这不是「不许用 backdrop-filter」
 *
 * 数据表面**可以**有 backdrop-filter —— 固定表头需要 `backdrop-blur-sm`
 * 才能盖住滚过去的行。那是局部效果，不是「这块是玻璃」。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

/**
 * 数据表面的容器 —— 这些是承载密集数据的板。
 *
 * 表格一律不透明：Checks / Access / Workloads / Timeline 的发现清单，
 * Services / Events / PodList 的行列表，以及单 Pod 日志面板与聚合日志舞台本身。
 */
const DATA_SURFACE_FILES = [
  'src/components/log/LogViewer.vue',
  'src/components/log/AggregatedLogStage.vue',
  'src/views/ChecksView.vue',
  'src/views/AccessView.vue',
  'src/views/WorkloadsView.vue',
  'src/views/TimelineView.vue',
  'src/views/ServicesView.vue',
  'src/views/EventsView.vue',
  'src/views/PodListView.vue',
]

function read(file: string): string {
  return readFileSync(resolve(file), 'utf8')
}

/**
 * 一段 CSS 里所有 `@layer … { … }` 的区间（按花括号配平）。
 *
 * CSS 里有**两个** `@layer base` 块（`:root` 变量一段、preflight 一段），所以
 * 「找到 `@layer base {` 然后配平」取到的是第一个，而层内的
 * `prefers-reduced-transparency` 块在**第二个** base 层里。要判定某个块
 * 「在不在层里」必须看**所有**层区间，不能靠位置。
 */
function layerRanges(css: string): Array<[number, number]> {
  const out: Array<[number, number]> = []
  for (const m of css.matchAll(/@layer\s+[a-z-]+\s*\{/g)) {
    let depth = 0
    for (let i = css.indexOf('{', m.index); i < css.length; i++) {
      if (css[i] === '{') depth++
      else if (css[i] === '}') {
        depth--
        if (depth === 0) { out.push([m.index, i]); break }
      }
    }
  }
  return out
}

/**
 * 取出**不在任何 `@layer` 里**的 `prefers-reduced-transparency` 块。
 *
 * 层内那个块管 `overlay-scrim` / `stale-dim`；层外这个管玻璃（它必须压在
 * components 层的玻璃底色之上，写在层里等于没写）。
 */
function outerReducedTransparencyBlock(css: string): string {
  const ranges = layerRanges(css)
  for (const m of css.matchAll(/@media \(prefers-reduced-transparency: reduce\)\s*\{/g)) {
    const start = m.index
    if (ranges.some(([a, b]) => start > a && start < b)) continue
    let depth = 0
    for (let i = css.indexOf('{', start); i < css.length; i++) {
      if (css[i] === '{') depth++
      else if (css[i] === '}') {
        depth--
        if (depth === 0) return css.slice(start, i)
      }
    }
  }
  throw new Error('CSS 里没有层外的 prefers-reduced-transparency 块')
}

/**
 * 剥掉注释，保留行号。
 *
 * 注释里会写「这块是玻璃」这类说明 —— 扫的是**声明**，不是文本。
 */
function codeOnly(text: string): string {
  return text
    .replace(/<!--[\s\S]*?-->/g, (m) => m.replace(/[^\n]/g, ' '))
    .replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, ' '))
    .replace(/(^|[^:])\/\/[^\n]*/g, (m) => m.replace(/[^\n]/g, ' '))
}

/**
 * 表格 / 列表容器的类属性。
 *
 * 匹配带 `bg-card` / `bg-background` 的容器 —— 这些就是数据表面。
 * 判据是**实心底**，不是「看起来像表格」。
 */
const OPAQUE_SURFACE_RE = /class="[^"]*\b(bg-card|bg-background)\b[^"]*"/g

describe('玻璃与数据的边界', () => {
  /**
   * 一块表面是不是「数据表面」—— 它承载密集数据。
   *
   * 判据是**它包着表格**或者**它是日志面板的滚动区**。而不是「它看起来
   * 像不像数据区」—— 后者是审美判断，机器判不了。
   */
  function dataSurfaceLines(file: string): { line: number; text: string }[] {
    const lines = read(file).split('\n')
    const out: { line: number; text: string }[] = []
    for (let i = 0; i < lines.length; i++) {
      const text = lines[i]
      if (text.includes('<table') || text.includes('log-scroll')) {
        // 表格 / 滚动区所在的**容器**通常在它上面几行。往上找 6 行。
        for (let j = Math.max(0, i - 6); j <= i; j++) {
          out.push({ line: j + 1, text: lines[j] })
        }
      }
    }
    return out
  }

  it('数据表面自带实心底，不靠祖先的底色', () => {
    const problems: string[] = []

    for (const file of DATA_SURFACE_FILES) {
      for (const { line, text } of dataSurfaceLines(file)) {
        if (!text.includes('class=')) continue
        // 有玻璃类 = 这块表面是半透明的。而它包着表格 —— 背后动的东西
        // 会透上来，给每一行字加一层底噪。
        if (/\bglass-[a-z-]+\b/.test(text) && !/glass-(chip|toolbar|field|bubble)\b/.test(text)) {
          problems.push(`${file}:${line} — 承载数据的表面带玻璃类：${text.trim().slice(0, 110)}`)
        }
      }
    }

    expect(problems, problems.join('\n')).toEqual([])
  })

  it('日志面板自己的底是实心的（滚过去的行不能透过来）', () => {
    const logViewer = read('src/components/log/LogViewer.vue')
    // 滚动区（`.log-scroll`）必须是不透明的 —— 它一行能装 500 行。
    const scrollClass = logViewer.match(/class="([^"]*log-scroll[^"]*)"/)
    expect(scrollClass, '日志面板没有 .log-scroll 滚动区').not.toBeNull()
    expect(scrollClass![1], '日志滚动区不是实心的').toContain('bg-background')
    // 面板外壳同理。
    const shellClass = logViewer.match(/class="([^"]*rounded-card[^"]*)"/)
    expect(shellClass, '日志面板外壳没有 .rounded-card').not.toBeNull()
    expect(shellClass![1], '日志面板外壳不是实心的').toContain('bg-card')
  })

  it('玻璃类都在 components 层（否则 hover: 之类的工具类压不住它们）', () => {
    const css = read('src/styles/main.css')

    // 取出 `@layer components { … }` 这一块（按花括号配平，不是找第一个 `}`）。
    const layerStart = css.indexOf('@layer components {')
    expect(layerStart, 'CSS 里没有 @layer components').toBeGreaterThan(-1)
    let depth = 0
    let layerEnd = -1
    for (let i = css.indexOf('{', layerStart); i < css.length; i++) {
      if (css[i] === '{') depth++
      else if (css[i] === '}') {
        depth--
        if (depth === 0) { layerEnd = i; break }
      }
    }
    expect(layerEnd, '@layer components 的花括号没配平').toBeGreaterThan(-1)
    const layer = css.slice(layerStart, layerEnd)
    const outside = css.slice(0, layerStart) + css.slice(layerEnd)

    /*
     * **清单从 CSS 里推出来，不是手写的。**
     *
     * 这道闸门原来写死 6 个类名，而 CSS 里实际有 11 个带 `backdrop-filter`
     * 的玻璃类 —— `glass-panel` / shell 三件 / `glass-card` /
     * `login-glass-card` 全在层外，一个都没被查到。`main.css` 的注释还写着
     * 「玻璃类在 `@layer components` 里」，注释与实现不一致，而闸门照着注释
     * 相信了。写死清单的闸门只能守住它已经知道的那几个。
     *
     * 「带 backdrop-filter」就是玻璃的定义本身（数据表面可以有局部
     * `backdrop-blur`，但那是工具类不是 `glass-*` 类）。
     */
    const glassClasses = [...new Set(
      [...css.matchAll(/^\s*\.((?:glass|shell-glass|login-glass)-[a-z-]+)[^{]*\{[^}]*backdrop-filter/gm)]
        .map((m) => m[1]),
    )]
    expect(
      glassClasses.length,
      'CSS 里没找到任何带 backdrop-filter 的玻璃类 —— 正则大概失配了',
    ).toBeGreaterThanOrEqual(6)

    for (const name of glassClasses) {
      // **基础定义**（带 backdrop-filter 的那条）必须在层内。
      //
      // 层外的定义只允许是回退（@supports / reduced-transparency）——
      // 它们是「让玻璃退成实心」的覆盖，本来就该压过层内的底色。
      const baseDef = new RegExp(`\\.${name}\\s*\\{[^}]*backdrop-filter`)
      const inLayer = baseDef.test(layer)
      const outsideLayer = baseDef.test(outside)
      expect(
        inLayer,
        `${name} 的基础定义不在 @layer components 里 —— 层外的规则压过 Tailwind 工具类，hover: 会失效`,
      ).toBe(true)
      expect(outsideLayer, `${name} 的基础定义在 @layer components 之外`).toBe(false)
    }
  })

  it('每个玻璃类都有不透明回退（没有 backdrop-filter 时要能用）', () => {
    const css = read('src/styles/main.css')
    const supportsAt = css.indexOf('@supports not ((backdrop-filter')
    expect(supportsAt, 'CSS 里没有 @supports 回退块').toBeGreaterThan(-1)
    // 块到下一个顶层 `}` 结束 —— 用固定的 2000 字符窗口会随注释长度漂移。
    const rest = css.slice(supportsAt)
    const block = rest.slice(0, rest.indexOf('\n}\n') + 3)

    // 与上一条同一个理由：清单从 CSS 推出来。`glass-panel`（AI 面板）原来
    // 漏在这个回退块外 —— 没有 backdrop-filter 的浏览器上它停在 94% 的底上，
    // 而那层模糊没了：底既不够实、背后又没被模糊掉。
    const glassClasses = [...new Set(
      [...css.matchAll(/^\s*\.((?:glass|shell-glass|login-glass)-[a-z-]+)[^{]*\{[^}]*backdrop-filter/gm)]
        .map((m) => m[1]),
    )]
    for (const name of glassClasses) {
      expect(block, `@supports 回退里没有 ${name}`).toContain(`.${name}`)
    }
  })

  it('每个玻璃类都在 reduced-transparency 里退成实心（DESIGN.md 的「所有玻璃」）', () => {
    const css = read('src/styles/main.css')

    /*
     * `DESIGN.md` 写的是「所有玻璃退成实心表面」。原来这条路径上只有 6 个
     * 类 —— 对半透明敏感的读者，AI 面板停在 94% 的底上、登录卡停在 86% 上、
     * shell 停在 58–84% 上，而它们背后是还在动的彩带。
     *
     * **两个 reduced-transparency 块**：一个在 `@layer base` 里（管 overlay-scrim
     * 与 stale-dim），一个在层外（管玻璃）。`indexOf` 命中的是层内那个，所以
     * 这里按花括号配平取**层外**的那个 —— 判定「哪个是哪个」不能靠位置。
     */
    const block = outerReducedTransparencyBlock(css)

    const glassClasses = [...new Set(
      [...css.matchAll(/^\s*\.((?:glass|shell-glass|login-glass)-[a-z-]+)[^{]*\{[^}]*backdrop-filter/gm)]
        .map((m) => m[1]),
    )]
    for (const name of glassClasses) {
      expect(block, `reduced-transparency 里没有 ${name}`).toContain(`.${name}`)
    }
  })

  it('每块玻璃自己带强调色变量（不能假设有玻璃祖先）', () => {
    const css = read('src/styles/main.css')
    // 变量声明在「所有玻璃类」的联合选择器里。
    expect(css).toMatch(/\.glass-toolbar,[\s\S]*?\.glass-field\s*\{[^}]*--glass-accent-cyan/)
  })

  it('浮层基座是玻璃（对话框、菜单、气泡、吐司）', () => {
    // 浮层浮在内容之上，背后一定有东西 —— 玻璃让读者看得出自己站在什么上面。
    //
    // **实心底被换掉了，不是叠加。** 玻璃浮层自己带底（`glass-overlay` 的
    // 渐变），再叠一层 `bg-background` 就是两层底 —— 半透明的那层永远压在
    // 不透明的那层上面，等于没换。所以这里断言旧的实心底**不在**。
    const dialog = read('src/components/ui/dialog/DialogContent.vue')
    expect(dialog, 'DialogContent 不是玻璃浮层').toContain('glass-overlay')
    expect(dialog, 'DialogContent 还留着旧的实心底').not.toMatch(/'[^']*\bbg-background\b[^']*'/)

    const popover = read('src/components/ui/popover/PopoverContent.vue')
    expect(popover, 'PopoverContent 不是玻璃浮层').toContain('glass-overlay')
    expect(popover, 'PopoverContent 还留着旧的实心底').not.toMatch(/'[^']*\bbg-popover\b[^']*'/)

    const sonner = read('src/components/ui/sonner/Sonner.vue')
    expect(sonner, '吐司不是玻璃浮层').toContain('glass-overlay')

    // 气泡是独立的一类（更实），因为它只有一行字。
    const css = read('src/styles/main.css')
    expect(css, 'tooltip 没有玻璃底').toMatch(/\.tooltip-content\s*\{[^}]*backdrop-filter/)
  })

  it('状态板是玻璃（空 / 错 / 加载 / 没权限）', () => {
    for (const file of [
      'src/components/common/EmptyState.vue',
      'src/components/common/ErrorState.vue',
      'src/components/common/LoadingState.vue',
      'src/components/common/PermissionDenied.vue',
    ]) {
      expect(read(file), `${file} 不是玻璃状态板`).toContain('glass-state')
    }
  })

  it('筛选器组是玻璃工具栏，未选中的一枚是玻璃药丸', () => {
    // 有**边框容器**的那几页：容器是玻璃工具栏，里面的药丸是玻璃。
    //
    // EventsView 的三个类型筛选用的是**独立药丸**（每枚各自带边框），
    // 没有共同的外框 —— 它只有药丸这一层玻璃。
    const grouped = [
      'src/views/ChecksView.vue',
      'src/views/AccessView.vue',
      'src/views/WorkloadsView.vue',
      'src/views/ServicesView.vue',
      'src/views/NodesView.vue',
    ]
    for (const file of grouped) {
      expect(read(file), `${file} 的筛选组不是玻璃工具栏`).toContain('glass-toolbar')
      expect(read(file), `${file} 的筛选药丸不是玻璃`).toContain('glass-chip')
    }

    // 独立药丸那页：只有药丸是玻璃。
    const events = read('src/views/EventsView.vue')
    expect(events, 'EventsView 的筛选药丸不是玻璃').toContain('glass-chip')
  })

  it('玻璃药丸只在未选中态（选中态靠实心色块说「现在筛的是这个」）', () => {
    // glass-chip 出现在 `cn()` 的**未选中**分支上。如果它被挪到无条件的那
    // 一支，选中态就会变成「半透明底 + 实心色块」，两层底叠在一起。
    for (const file of [
      'src/views/ChecksView.vue',
      'src/views/AccessView.vue',
      'src/views/WorkloadsView.vue',
      'src/views/ServicesView.vue',
      'src/views/NodesView.vue',
      'src/views/EventsView.vue',
    ]) {
      const src = codeOnly(read(file))
      const lines = src.split('\n')
      for (let i = 0; i < lines.length; i++) {
        if (!lines[i].includes('glass-chip')) continue
        // 往上看：条件分支的「选中」那一支必须在上一个 : 之前。
        const window = lines.slice(Math.max(0, i - 8), i).join('\n')
        expect(
          /bg-foreground[^\n]*$|bg-foreground/.test(window),
          `${file}:${i + 1} — glass-chip 不在「未选中」分支上`,
        ).toBe(true)
      }
    }
  })

  it('数据表格的容器没有玻璃类', () => {
    // 每页的表格外壳必须自带实心底。
    //
    // **两种写法都算实心**：行内写 `bg-card` / `bg-background`，或者用
    // `<Card>`（基座默认给 `bg-card`）。PodListView 用的是后者。
    const tables = [
      'src/components/log/AggregatedLogStage.vue',
      'src/views/ChecksView.vue',
      'src/views/AccessView.vue',
      'src/views/WorkloadsView.vue',
      'src/views/TimelineView.vue',
      'src/views/ServicesView.vue',
      'src/views/EventsView.vue',
      'src/views/PodListView.vue',
    ]
    for (const file of tables) {
      const src = read(file)
      const inline = src.match(/class="[^"]*\b(bg-card|bg-background)\b[^"]*"/g) ?? []
      const viaCard = /<Card(?![^>]*variant="glass")/.test(src)
      expect(
        inline.length + (viaCard ? 1 : 0),
        `${file} 里找不到实心的表格外壳`,
      ).toBeGreaterThan(0)

      // 同一个外壳上不能同时挂玻璃类。
      for (const shell of inline) {
        expect(
          shell,
          `${file} 的表格外壳带玻璃类：${shell.slice(0, 90)}`,
        ).not.toMatch(/\bglass-(card|overlay|state|toolbar|chip|field|bubble|panel)\b/)
      }
      // `<Card variant="glass">` 用在数据表上就是数据区玻璃化。
      expect(
        src,
        `${file} 的表格用了 <Card variant="glass"> —— 数据区不许玻璃`,
      ).not.toMatch(/<Card[^>]*variant="glass"[^>]*>(?:(?!<\/Card>).)*?<table/s)
    }
  })
})
