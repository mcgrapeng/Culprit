/**
 * 标志的悬停手势：扫一遍，然后点名。
 *
 * 这条测试守的是**行为契约**，不是实现细节：
 *
 *   1. 静止时扫描线**不在 DOM 里** —— 不是「opacity: 0 地在那儿等着」。
 *      顶栏是全站每一次滚动都会经过的地方，在那儿放一条永远看不见的路径
 *      是不必要的开销。
 *   2. 悬停才挂上去，离开就摘下来。
 *   3. 触屏上**永远**不挂 —— 触屏的点按会留下一个粘住的 `:hover`，标志会
 *      自己扫一遍然后停住，而读者没要求过任何东西。
 *   4. reduced-motion 下**永远**不挂。
 *   5. 环变暗走 CSS 过渡，不走 motion —— `opacity` 在 motion 里走 WAAPI
 *      加速路径，而 happy-dom 的 WAAPI 垫片在动画结束时会抛，那会让每个
 *      渲染顶栏的测试都多一条 unhandled error。
 */
import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { defineComponent, nextTick } from 'vue'
import LogoMark from '@/components/common/LogoMark.vue'
import { SCAN_MS } from '@/lib/logoMotion'

/**
 * 装一个 matchMedia。
 *
 * happy-dom 21 实现了 matchMedia，但它对**任何**查询都返回 matches=true
 * —— 那会让「触屏上不挂扫描线」这条断言在测试里永远是假的。所以这里
 * 自己装一个，按查询串回答。
 */
function stubMatchMedia(matches: (query: string) => boolean) {
  const original = window.matchMedia
  window.matchMedia = ((query: string) => ({
    matches: matches(query),
    media: query,
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  })) as typeof window.matchMedia
  return () => {
    window.matchMedia = original
  }
}

/** 精细指针 + 不要求 reduced-motion。 */
function withEnvironment(
  fn: () => void | Promise<void>,
  opts: { fine?: boolean; reduce?: boolean } = {},
) {
  const restore = stubMatchMedia((q) => {
    if (q.includes('prefers-reduced-motion')) return opts.reduce ?? false
    if (q.includes('hover')) return opts.fine ?? true
    return true
  })
  return Promise.resolve()
    .then(fn)
    .finally(restore)
}

describe('标志的悬停手势', () => {
  it('静止时扫描线不在 DOM 里（只有环与方块）', async () => {
    await withEnvironment(() => {
      const wrapper = mount(LogoMark)
      // 一条 path（环）+ 一个 rect（方块）。扫描线不在其中。
      expect(wrapper.findAll('path')).toHaveLength(1)
      expect(wrapper.findAll('rect')).toHaveLength(1)
      // 环没有被压暗。
      expect(wrapper.find('path').classes()).not.toContain('logo-mark__ring--dim')
    })
  })

  it('悬停时扫描线挂上去，离开时摘下来', async () => {
    await withEnvironment(async () => {
      const wrapper = mount(LogoMark, { attachTo: document.body })
      expect(wrapper.findAll('path')).toHaveLength(1)

      await wrapper.find('svg').trigger('pointerenter')
      await nextTick()
      // 环 + 扫描线。
      expect(wrapper.findAll('path')).toHaveLength(2)
      // 环被压暗了（那个 class 走 CSS 过渡）。
      expect(wrapper.find('path').classes()).toContain('logo-mark__ring--dim')

      await wrapper.find('svg').trigger('pointerleave')
      await nextTick()
      expect(wrapper.findAll('path')).toHaveLength(1)
      expect(wrapper.find('path').classes()).not.toContain('logo-mark__ring--dim')
    })
  })

  it('触屏上永远不挂扫描线（点按会留下粘住的 :hover）', async () => {
    await withEnvironment(
      async () => {
        const wrapper = mount(LogoMark)
        await wrapper.find('svg').trigger('pointerenter')
        await nextTick()
        expect(wrapper.findAll('path'), '触屏上不该有扫描线').toHaveLength(1)
      },
      { fine: false },
    )
  })

  it('reduced-motion 下永远不挂扫描线', async () => {
    await withEnvironment(
      async () => {
        const wrapper = mount(LogoMark)
        await wrapper.find('svg').trigger('pointerenter')
        await nextTick()
        expect(wrapper.findAll('path'), 'reduced-motion 下不该有扫描线').toHaveLength(1)
      },
      { reduce: true },
    )
  })

  it('still 模式下不挂扫描线', async () => {
    await withEnvironment(async () => {
      const wrapper = mount(LogoMark, { props: { still: true } })
      await wrapper.find('svg').trigger('pointerenter')
      await nextTick()
      expect(wrapper.findAll('path')).toHaveLength(1)
    })
  })

  it('扫描线挂上去时写出了 motion 的 SVG 归一化属性（弧长由浏览器算）', async () => {
    await withEnvironment(async () => {
      const wrapper = mount(LogoMark, { attachTo: document.body })
      await wrapper.find('svg').trigger('pointerenter')
      await nextTick()
      const scan = wrapper.findAll('path')[1]!
      // motion-dom 把路径的 pathLength 写成 1，于是 pathLength/pathSpacing/
      // pathOffset 都是 0–1 的归一化数。
      expect(scan.attributes('pathLength')).toBe('1')
      expect(scan.attributes('stroke-dasharray')).toBeTruthy()
      expect(scan.attributes('stroke-dashoffset')).toBeTruthy()
    })
  })

  it('环变暗走 CSS 过渡，不走 motion（WAAPI 加速路径在 happy-dom 下会抛）', async () => {
    await withEnvironment(async () => {
      const wrapper = mount(LogoMark, { attachTo: document.body })
      await wrapper.find('svg').trigger('pointerenter')
      await nextTick()

      // 环是**普通** `<path>`，不是 `motion.path` —— 所以它的暗灭是 CSS
      // 过渡，不是 WAAPI。
      const ring = wrapper.find('path')
      expect(ring.element.tagName).toBe('path')
      // 暗灭走一条 CSS 类 + 一个 CSS 变量（目标值与时长由 lib/logoMotion 说了算）。
      expect(ring.classes()).toContain('logo-mark__ring--dim')
      const style = ring.attributes('style') ?? ''
      expect(style).toContain('--ring-dim')

      // **不能**有 motion 的 transform 内联样式 —— 那是 WAAPI 会接管的形状。
      expect(style).not.toContain('transform')
    })
  })

  it('扫完之后扫描线自己摘下来（不是停在半路）', async () => {
    await withEnvironment(async () => {
      const wrapper = mount(LogoMark, { attachTo: document.body })
      await wrapper.find('svg').trigger('pointerenter')
      await nextTick()
      expect(wrapper.findAll('path')).toHaveLength(2)

      // 等扫描真的跑完（`SCAN_MS` 900ms + 一点余量）。
      //
      // 这里等的是**真的动画**，不是手工触发回调 —— 手工触发验的是「回调
      // 被调用了」，而这里要验的是「扫完之后扫描线不在了」。后者才是读者
      // 看到的东西。
      await new Promise((r) => setTimeout(r, SCAN_MS + 300))
      await nextTick()
      expect(wrapper.findAll('path'), '扫完之后扫描线应该摘下来').toHaveLength(1)
      // 环也暗回去了。
      expect(wrapper.find('path').classes()).not.toContain('logo-mark__ring--dim')
    })
  })

  it('环的暗灭值与时长来自 lib/logoMotion（这套手感只有一个地方说了算）', async () => {
    await withEnvironment(async () => {
      const wrapper = mount(LogoMark, { attachTo: document.body })
      await wrapper.find('svg').trigger('pointerenter')
      await nextTick()
      const style = wrapper.find('path').attributes('style') ?? ''
      expect(style).toMatch(/--ring-dim:\s*0?\.\d+/)
      expect(style).toMatch(/--ring-dim-ms:\s*\d+ms/)
    })
  })

  it('标志不进入键盘 Tab 序（aria-hidden 内的 rect 也不能成为焦点停靠）', async () => {
    await withEnvironment(() => {
      const wrapper = mount(LogoMark)
      const svg = wrapper.find('svg')
      expect(svg.attributes('aria-hidden')).toBe('true')
      expect(svg.attributes('focusable')).toBe('false')
      const rect = wrapper.find('rect')
      expect(rect.attributes('tabindex')).toBe('-1')
      expect(rect.attributes('focusable')).toBe('false')
    })
  })
})
