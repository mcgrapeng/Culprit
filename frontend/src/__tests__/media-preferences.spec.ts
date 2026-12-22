/**
 * 媒体偏好规则的存在性。
 *
 * 这两条规则（prefers-contrast / prefers-reduced-transparency）在 happy-dom
 * 里永远不会生效 —— 它不实现这两个媒体特性。所以这里守的是**规则还在、
 * 且朝着正确的方向**：有人删掉它们或者把值改反，测试会红。
 *
 * 真正的对比度数值在浏览器里量过（边框对页面底从 1.3:1 抬到 10.01:1，
 * WCAG 1.4.11 的要求是 3:1）；这里不重算，只断言 token 指向。
 *
 * main.css 的原文用 readFileSync 读 —— Vite 的 `?raw` 对 CSS 返回空串（它先
 * 被 PostCSS 处理过），而测试跑在 Vite 的模块图里时 `import.meta.url` 也不
 * 一定是 file: URL，所以路径相对 cwd（vitest 从 frontend/ 启动）。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const css = readFileSync(resolve('src/styles/main.css'), 'utf8')
const podListView = readFileSync(resolve('src/views/PodListView.vue'), 'utf8')

describe('提高对比度（prefers-contrast: more）', () => {
  it('声明了这条媒体查询', () => {
    expect(css).toContain('@media (prefers-contrast: more)')
  })

  // 大量控件的唯一边界是 1px 的 --border，而它对页面底只有 1.3:1（亮）/
  // 1.6:1（暗）。低视力的读者把对比度调高时，这些边会消失在背景里。
  it('把边框和输入描边抬到次要文字的色（两个主题都）', () => {
    const block = css.slice(css.indexOf('@media (prefers-contrast: more)'))
    const scoped = block.slice(0, block.indexOf('\n  }\n}') + 6)
    const roots = scoped.match(/:root\s*\{[^}]*\}|\.dark\s*\{[^}]*\}/g) ?? []
    expect(roots.length, '两个主题各一条').toBe(2)
    for (const rule of roots) {
      expect(rule).toContain('--border: var(--muted-foreground)')
      expect(rule).toContain('--input: var(--muted-foreground)')
    }
  })

  // 灯光行 / 告警行的暖底在提高对比度下几乎看不见。
  it('抬高了被灯照亮的那一行的底色', () => {
    const block = css.slice(css.indexOf('@media (prefers-contrast: more)'))
    expect(block).toContain('.lamp-row')
    expect(block).toMatch(/hsl\(var\(--lamp\) \/ 0\.14\)/)
  })
})

describe('减少透明度（prefers-reduced-transparency: reduce）', () => {
  it('声明了这条媒体查询', () => {
    expect(css).toContain('@media (prefers-reduced-transparency: reduce)')
  })

  /**
   * 只取这条媒体查询**自己的块**，而不是从它往后的一切。
   *
   * `css.slice(css.indexOf(...))` 取的是「从这条媒体查询到文件末尾」——
   * 块外面的一切（别的层、别的媒体查询）都会被算进来。之前一直没出事，
   * 是因为块后面的 CSS 里没有第二处 `.overlay-scrim`；浮层动画改成
   * `transition` + `@starting-style` 之后，`.overlay-enter.overlay-scrim`
   * 这类规则出现在后面，于是「亮暗各一条」数成了四条。
   *
   * 数错了不是最要紧的 —— 要紧的是它**测的不是它声称测的东西**。
   */
  function reducedTransparencyBlock(): string {
    const start = css.indexOf('@media (prefers-reduced-transparency: reduce)')
    expect(start, 'main.css 里没有这条媒体查询').toBeGreaterThan(-1)
    // 从 `{` 开始数括号深度，找到与它配对的 `}`。
    let depth = 0
    let opened = false
    for (let i = start; i < css.length; i++) {
      const ch = css[i]
      if (ch === '{') {
        depth++
        opened = true
      } else if (ch === '}') {
        depth--
        if (opened && depth === 0) return css.slice(start, i + 1)
      }
    }
    throw new Error('这条媒体查询的块没有闭合')
  }

  // 浮层遮罩是 45%/68% 的半透明黑 —— 对光敏感或前庭功能受影响的读者会把
  // 一屏突变的半透明黑读成闪烁。
  it('把浮层遮罩换成实色底', () => {
    const block = reducedTransparencyBlock()
    const scrims = block.match(/\.overlay-scrim\s*\{[^}]*\}/g) ?? []
    expect(scrims.length, '亮暗各一条').toBe(2)
    for (const rule of scrims) {
      expect(rule).toContain('background-color: hsl(var(--background))')
      expect(rule).not.toContain('rgb(0 0 0')
    }
  })

  // 刷新时整块降的 opacity-60 把字一起拉淡了。「旧数据」改由刷新按钮的
  // loading 态说。
  it('关掉了刷新时的整块降透明度', () => {
    expect(reducedTransparencyBlock()).toMatch(/\.stale-dim\s*\{\s*opacity:\s*1;/)
  })
})

describe('刷新时的整块降透明度用的是 .stale-dim', () => {
  // 那两处内联的 `opacity-60 transition-opacity` 换成类之后，媒体查询才够得
  // 着它们。留一处内联写法，这条规则就静默地失效。
  it('PodListView 不再内联写 opacity-60', () => {
    expect(podListView).not.toContain('opacity-60 transition-opacity')
    expect(podListView).toContain('stale-dim')
  })
})

// 02-P2-14：日志面板的两处 hover 反馈要包在 hover 能力查询里。
//
// tailwind 的 `future.hoverOnlyWhenSupported` 不覆盖 `group-hover:` 变体
// （它是 `.group:hover &`，不走 pseudoVariants 表）—— iOS 把点一下当 sticky
// hover：点折叠行，250ms 后 320–640px 的预览浮层出现并粘着不走；点 trace
// 竖条，1.5 倍宽常驻。
describe('日志面板的 hover 门禁', () => {
  const logViewer = readFileSync(resolve('src/components/log/LogViewer.vue'), 'utf8')

  it('fold-tip 的 hover 规则在 (hover: hover) 块内', () => {
    // 带花括号 —— 源码里有注释也在提这个名字（`.fold-row:hover .fold-tip`），
    // 裸 indexOf 会先撞上注释而不是规则。
    const at = logViewer.indexOf('.fold-row:hover .fold-tip {')
    expect(at, 'fold-tip 的 hover 规则不见了').toBeGreaterThan(-1)
    const before = logViewer.slice(Math.max(0, at - 400), at)
    // 最近的一个媒体查询必须是 hover 能力查询，且它还没闭合。
    const lastMedia = before.lastIndexOf('@media (hover: hover) and (pointer: fine)')
    expect(lastMedia, 'hover 规则没包在能力查询里').toBeGreaterThan(-1)
    expect(before.slice(lastMedia)).not.toContain('\n}')
  })

  it('trace 竖条的 hover 反馈走 CSS 门禁，类名里不再有 group-hover:', () => {
    expect(logViewer).not.toContain('group-hover:scale-x-150')
    expect(logViewer).not.toContain('group-hover:opacity-100')
    const at = logViewer.indexOf('.group:hover .trace-visual {')
    expect(at, 'trace 的 hover 规则不见了').toBeGreaterThan(-1)
    const before = logViewer.slice(Math.max(0, at - 400), at)
    expect(before.lastIndexOf('@media (hover: hover) and (pointer: fine)')).toBeGreaterThan(-1)
  })

  it('键盘 focus-visible 的路径不受门禁影响（Tab 是完成的动作）', () => {
    // 门禁不能误伤键盘：两条 focus-visible 规则都还在门外。
    expect(logViewer).toContain('.fold-row:focus-visible .fold-tip')
    expect(logViewer).toContain('group-focus-visible:scale-x-150')
  })
})
