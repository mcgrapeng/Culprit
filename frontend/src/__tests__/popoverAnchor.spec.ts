/**
 * Tooltip 包住 PopoverTrigger 时，必须有显式的 PopoverAnchor。
 *
 * ## 为什么需要
 *
 * `PopoverTrigger` 内部渲染 `PopperAnchor`，而 `PopperAnchor` 用
 * `injectPopperRootContext()` **无参数** —— 它拿**最近的祖先** PopperRoot。
 * `TooltipRoot` 自己也渲染一个 PopperRoot。
 *
 * 所以 `Popover > Tooltip > PopoverTrigger` 这个顺序下，anchor 被注册进
 * **Tooltip 的**那个，Popover 的 anchor 永远是 `undefined`：`PopperContent`
 * 读不到 reference，`isPositioned` 恒为 false，菜单停在
 * `translate(0, -200%)` —— 屏幕上方两倍处，**视口外**。
 *
 * 实测（CI 的 8 个 e2e 失败）：`popoverAnchor` 从 `BUTTON` 变成 `undefined`；
 * trace 里 15/15 快照停在那个占位 transform，`--reka-popper-anchor-width`
 * 缺失（floating-ui 从未拿到 reference）。
 *
 * 最难发现的地方是它**不报错**：菜单能开、每一项都在（Playwright 的
 * `toBeVisible` 不看视口），只是永远点不到。而单元测试的 happy-dom 没有布局，
 * 这个缺陷完全逃过了 1103 条单测 —— 只有真浏览器的 e2e 抓到了它。
 *
 * ## 守什么
 *
 * 源码结构：`LogViewer.vue` 里每一个 `<PopoverTrigger` 之前（同一个 `<Popover>`
 * 内）必须有一个 `<PopoverAnchor`。有人为了「少一层」把它删掉，菜单就又飞出去了。
 *
 * 只读源码：这是结构约束，不依赖布局。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const logViewer = readFileSync(resolve('src/components/log/LogViewer.vue'), 'utf8')

/**
 * 每个 `<Popover>` 块里 `<PopoverTrigger` 与 `<PopoverAnchor` 的出现次数。
 *
 * 按 `<Popover ` 开标签切（不是 `<PopoverTrigger` / `<PopoverContent`，它们也以
 * `<Popover` 开头但后面跟着 Trigger / Content）。
 *
 * **块的范围是「开标签到配对的 `</Popover>`」，不是「到下一个 `<Popover`」。**
 * 后者会把两个 Popover 之间的东西（工具栏上的其它 `<Tooltip>`）算进前一个
 * 块，于是「这个 Popover 里有没有 Tooltip」这个问题被答错 —— 门禁自己
 * 变红，挡不住真正的回归。配平切块问的才是「这个 Popover 里面有没有
 * Tooltip 包着它的 trigger」。
 */
function popoverBlocks(): string[] {
  const code = logViewer.replace(/<!--[\s\S]*?-->/g, '')
  const blocks: string[] = []
  const open = /<Popover\s[^>]*>/g
  let m: RegExpExecArray | null
  while ((m = open.exec(code)) !== null) {
    // 从开标签往后找配平的 </Popover>。模板里 Popover 不自嵌套，
    // 第一个 </Popover> 就是配对的那个。
    const close = code.indexOf('</Popover>', m.index)
    if (close === -1) break
    blocks.push(code.slice(m.index, close + '</Popover>'.length))
    open.lastIndex = close + '</Popover>'.length
  }
  return blocks
}

describe('Tooltip 包住 PopoverTrigger 的那两处', () => {
  it('LogViewer 里有这样的组合（否则这条守卫是空的）', () => {
    const withTooltip = popoverBlocks().filter((b) => b.includes('<Tooltip'))
    expect(
      withTooltip.length,
      'LogViewer 里找不到 Tooltip 与 Popover 的组合',
    ).toBeGreaterThan(0)
  })

  it('每一处都有显式的 PopoverAnchor', () => {
    for (const block of popoverBlocks()) {
      if (!block.includes('<Tooltip')) continue
      // Tooltip 的 PopperRoot 会截走 PopoverTrigger 的 anchor；PopoverAnchor
      // 让 PopoverTrigger 不再自建（hasCustomAnchor），而它自己在 Popover 上下文里。
      expect(
        block.includes('<PopoverAnchor'),
        '一个 <Popover> 里 Tooltip 包住了 PopoverTrigger，却没有 <PopoverAnchor> —— '
        + 'Popover 的 anchor 会被 Tooltip 的 PopperRoot 截走，菜单落在视口外（点不到）',
      ).toBe(true)
    }
  })

  it('块的范围是配对的 </Popover>，不是到下一个 <Popover', () => {
    // 时间窗口那个 Popover 的 trigger 上没有 Tooltip —— 它的块里就不该有
    // Tooltip。若切块越界（把两个 Popover 之间的工具栏吞进来），这条会红。
    const blocks = popoverBlocks()
    const timeRange = blocks.find((b) => b.includes('v-model:open="timeOpen"'))
    expect(timeRange, '找不到时间窗口那个 Popover 块').toBeTruthy()
    expect(
      timeRange!.includes('<Tooltip'),
      '时间窗口的 Popover 块里混进了别的 Tooltip —— 切块范围越界了',
    ).toBe(false)
    expect(timeRange!.includes('<PopoverTrigger')).toBe(true)
  })

  it('导入里有 PopoverAnchor', () => {
    expect(logViewer).toMatch(/import\s*\{[^}]*\bPopoverAnchor\b[^}]*\}\s*from\s*'reka-ui'/)
  })
})
