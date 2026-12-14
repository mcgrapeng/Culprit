/**
 * CSS 里那些「值 = 注释里的 HEX」—— 注释不能比代码更权威。
 *
 * `main.css` 的 token 写成 `--error: 0 72% 48%; /* #D32222 *\/`，而 HSL 整数
 * 渲染出来的 HEX 是算出来的，不是写出来的。这个仓库的整个设计系统都建立在这
 * 种「注释告诉你它是什么颜色」的习惯上 —— 而实测 **11 条注释写错了**：
 *
 *   --muted-foreground   注释 #52525B → 实际 #4E4E56
 *   --error              注释 #D22222 → 实际 #D32222
 *   --info               注释 #3066C4 → 实际 #0B60EA
 *   --lamp (dark)        注释 #FFD9A8 → 实际 #FFD8A8
 *   … 共 11 条
 *
 * 这不是排版细节。DESIGN.md 的 frontmatter 写的是「20 个值里 19 个与实现逐字
 * 相符」，而它说的那第 20 个例外（`cockpit-lamp`）在 DESIGN.md 里已经改成
 * `#FFD8A8` 了，**main.css 的注释还留着 `#FFD9A8`** —— 于是两份文件对同一个
 * token 说了两个值，而其中一份自称是权威。
 *
 * 同一个失败模式这个仓库已经修过四次（描边宽度、动效 token、字号档、Card 的
 * 阴影），每一次都是靠人读出来的。这次让 CI 读。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const css = readFileSync(resolve('src/styles/main.css'), 'utf8')
const design = readFileSync(resolve('../DESIGN.md'), 'utf8')

/** HSL 整数三元组 → `#RRGGBB`。与浏览器的换算一致（四舍五入到 8 位）。 */
function hslToHex(h: number, s: number, l: number): string {
  const hh = ((h % 360) + 360) % 360
  const ss = s / 100
  const ll = l / 100
  const c = (1 - Math.abs(2 * ll - 1)) * ss
  const x = c * (1 - Math.abs(((hh / 60) % 2) - 1))
  const m = ll - c / 2
  const [r, g, b] = (
    [
      [c, x, 0],
      [x, c, 0],
      [0, c, x],
      [0, x, c],
      [x, 0, c],
      [c, 0, x],
    ] as const
  )[Math.floor(hh / 60) % 6]
  return (
    '#' +
    [r, g, b]
      .map((v) =>
        Math.round((v + m) * 255)
          .toString(16)
          .padStart(2, '0'),
      )
      .join('')
      .toUpperCase()
  )
}

interface Claim {
  name: string
  line: number
  claimed: string
  rendered: string
}

/** `--x: H S% L%;  /* #HEX *\/` —— 声明与它紧跟的注释。 */
function tokenClaims(): Claim[] {
  const out: Claim[] = []
  const lines = css.split('\n')
  const re = /(--[a-z0-9-]+):\s*([\d.]+)\s+([\d.]+)%\s+([\d.]+)%;\s*\/\*\s*(#[0-9A-Fa-f]{6})/
  lines.forEach((line, i) => {
    const m = line.match(re)
    if (!m) return
    out.push({
      name: m[1],
      line: i + 1,
      claimed: m[5].toUpperCase(),
      rendered: hslToHex(Number(m[2]), Number(m[3]), Number(m[4])),
    })
  })
  return out
}

describe('main.css 的 token 注释', () => {
  it('扫得到 token 声明（扫描器没瞎）', () => {
    const claims = tokenClaims()
    expect(claims.length, '一条 token 声明都没扫到 —— 扫描器的正则坏了').toBeGreaterThan(30)
  })

  it('注释里的 HEX = HSL 实际渲染出来的 HEX', () => {
    const wrong = tokenClaims().filter((c) => c.claimed !== c.rendered)
    expect(
      wrong.map((c) => `${c.name} (main.css:${c.line}) 注释 ${c.claimed} → 实际 ${c.rendered}`),
      '注释写了一个渲染不出来的颜色',
    ).toEqual([])
  })

  it('换算函数本身是对的（否则上面那条通过只是因为两边都错）', () => {
    expect(hslToHex(0, 0, 0)).toBe('#000000')
    expect(hslToHex(0, 0, 100)).toBe('#FFFFFF')
    expect(hslToHex(0, 100, 50)).toBe('#FF0000')
    expect(hslToHex(120, 100, 50)).toBe('#00FF00')
    expect(hslToHex(240, 100, 50)).toBe('#0000FF')
    // 一个真的 token：--background 暗色 216 27% 6% = #0B0E13
    expect(hslToHex(216, 27, 6)).toBe('#0B0E13')
  })
})

describe('DESIGN.md 的 frontmatter 色板 = main.css 的 token', () => {
  /**
   * DESIGN.md 的 frontmatter 是一张机器可读的色板，而它自己写着「这里的 HEX 是
   * main.css 渲染出的值」。那句话以前没有东西核 —— 现在每个色都能对上一个
   * token，并且值要相等。
   *
   * 映射是**手写的**：frontmatter 里的名字（`cockpit-dark`）和 CSS 变量名
   * （`--background`）是两套词汇，没有机械的办法推出来。而这张表本身就是
   * 「文档怎么读代码」的说明 —— 写错一个，测试会告诉你是哪个色对不上。
   */
  const MAP: Array<[string, string, 'root' | 'dark']> = [
    ['cockpit-dark', '--background', 'dark'],
    ['cockpit-card', '--card', 'dark'],
    ['cockpit-muted', '--muted', 'dark'],
    ['cockpit-ink', '--foreground', 'dark'],
    ['cockpit-ink-dim', '--muted-foreground', 'dark'],
    ['cockpit-line', '--border', 'dark'],
    ['cockpit-rail', '--sidebar-background', 'dark'],
    ['cockpit-lamp', '--lamp', 'dark'],
    ['signal-ok', '--success', 'dark'],
    ['signal-watch', '--warning', 'dark'],
    ['signal-fault', '--error', 'dark'],
    ['signal-info', '--info', 'dark'],
    ['daylight-ground', '--background', 'root'],
    ['daylight-panel', '--card', 'root'],
    ['daylight-ink', '--foreground', 'root'],
    ['daylight-ink-dim', '--muted-foreground', 'root'],
    ['daylight-line', '--border', 'root'],
    ['daylight-ok', '--success', 'root'],
    ['daylight-watch', '--warning', 'root'],
    ['daylight-fault', '--error', 'root'],
    ['daylight-lamp', '--lamp', 'root'],
  ]

  function block(marker: string): string {
    const start = css.indexOf(marker)
    expect(start, `main.css 里找不到 ${marker}`).toBeGreaterThan(-1)
    let depth = 0
    for (let i = css.indexOf('{', start); i < css.length; i++) {
      if (css[i] === '{') depth++
      else if (css[i] === '}') {
        depth--
        if (depth === 0) return css.slice(start, i + 1)
      }
    }
    throw new Error(`${marker} 没有收尾`)
  }

  function declared(scope: 'root' | 'dark', name: string): string {
    const src = block(scope === 'root' ? ':root {' : '.dark {')
    const m = src.match(
      new RegExp(`(${name}):\\s*([\\d.]+)\\s+([\\d.]+)%\\s+([\\d.]+)%`),
    )
    expect(m, `${scope} 里读不到 ${name}`).not.toBeNull()
    return hslToHex(Number(m![2]), Number(m![3]), Number(m![4]))
  }

  function frontmatter(): Record<string, string> {
    const fm = design.split('---')[1] ?? ''
    const out: Record<string, string> = {}
    for (const m of fm.matchAll(/^\s+([a-z0-9-]+):\s*"(#[0-9A-Fa-f]{6})"/gm)) {
      out[m[1]] = m[2].toUpperCase()
    }
    return out
  }

  it('frontmatter 里扫得到色板', () => {
    expect(Object.keys(frontmatter()).length, 'frontmatter 里没扫到颜色').toBeGreaterThan(15)
  })

  it('每个映射到的色 = 对应 token 在对应主题下渲染出来的值', () => {
    const fm = frontmatter()
    const wrong: string[] = []
    for (const [key, cssVar, scope] of MAP) {
      const doc = fm[key]
      if (!doc) {
        wrong.push(`frontmatter 里没有 ${key}`)
        continue
      }
      const actual = declared(scope, cssVar)
      if (doc !== actual) wrong.push(`${key}: 文档 ${doc} ≠ ${scope} ${cssVar} 的 ${actual}`)
    }
    expect(wrong, 'DESIGN.md 的色板和实现不一致').toEqual([])
  })

  it('映射表没有漏掉 frontmatter 里的语义色（新增色必须登记）', () => {
    // frontmatter 里还有 ANSI 八色，它们通过 `{colors.x}` 引用别的色而不是直接写
    // HEX —— 那些不在本表的射程内。所以这里核的是「直接写了 HEX 且不是 ANSI
    // 的色」，防止有人加一个 `signal-new: "#XXXXXX"` 而不登记它对应哪个 token。
    const fm = frontmatter()
    const mapped = new Set(MAP.map(([key]) => key))
    const unmapped = Object.keys(fm).filter(
      (key) => !mapped.has(key) && !key.startsWith('ansi-') && !key.startsWith('daylight-ansi-'),
    )
    expect(unmapped, 'frontmatter 里有色没登记在映射表里').toEqual([])
  })
})
