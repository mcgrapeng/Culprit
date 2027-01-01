/**
 * 外壳品牌层的**指针环境光**（DESIGN.md 2027-01-01 放宽的那一条）。
 *
 * 守四件事 —— 放宽的边界必须能被门禁守住，否则下一次就有人顺手把它做成
 * 循环、或者挂到数据表面背后：
 *
 * 1. 整层 `aria-hidden` + `pointer-events-none`，永不拦截输入；
 * 2. **不循环** —— CSS 里没有 `@keyframes` 驱动的无限动画（它是指针驱动，
 *    不是常驻摆动）；
 * 3. reduced-motion / 触屏不挂载；
 * 4. 外壳真的挂了它，而且它在不透明数据表面**之下**（`z-0`）。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import ShellPointerAmbient from '@/components/common/ShellPointerAmbient.vue'

const css = readFileSync(resolve('src/styles/main.css'), 'utf8')
const layout = readFileSync(resolve('src/components/layout/AppLayout.vue'), 'utf8')
const design = readFileSync(resolve('../DESIGN.md'), 'utf8')

function setMatchMedia({ reduced = false, fine = true }) {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query.includes('reduce') ? reduced : query.includes('pointer: fine') ? fine : false,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  }))
}

beforeEach(() => { setMatchMedia({}) })
afterEach(() => vi.unstubAllGlobals())

describe('ShellPointerAmbient', () => {
  it('整层 aria-hidden 且 pointer-events-none，永不拦截输入', async () => {
    const w = mount(ShellPointerAmbient)
    await w.vm.$nextTick()
    expect(w.attributes('aria-hidden')).toBe('true')
    expect(w.classes()).toContain('pointer-events-none')
  })

  it('reduced-motion 下不挂载（连静态层也不渲染）', async () => {
    setMatchMedia({ reduced: true, fine: true })
    const w = mount(ShellPointerAmbient)
    await w.vm.$nextTick()
    expect(w.find('.shell-pointer-ambient').exists()).toBe(false)
  })

  it('触屏（没有精细指针）下不挂载', async () => {
    setMatchMedia({ reduced: false, fine: false })
    const w = mount(ShellPointerAmbient)
    await w.vm.$nextTick()
    expect(w.find('.shell-pointer-ambient').exists()).toBe(false)
  })

  it('不循环 —— 这条 CSS 里没有任何常驻 animation', () => {
    const block = css.slice(css.indexOf('.shell-pointer-ambient {'))
    const light = css.slice(css.indexOf('.shell-pointer-ambient__light {'))
    for (const part of [block.slice(0, block.indexOf('}')), light.slice(0, light.indexOf('}'))]) {
      expect(part).not.toMatch(/animation\s*:/)
      expect(part).not.toMatch(/infinite/)
    }
  })

  it('外壳挂了它，且在数据表面之下（z-0）', () => {
    expect(layout).toContain('<ShellPointerAmbient')
    // 它在 GlassAmbient 之后、header/main（z-20 / z-10）之下。
    expect(layout).toMatch(/GlassAmbient[\s\S]{0,400}<ShellPointerAmbient/)
    const comp = readFileSync(
      resolve('src/components/common/ShellPointerAmbient.vue'), 'utf8',
    )
    expect(comp).toContain('z-0')
  })

  it('DESIGN.md 登记了这条放宽，且护栏写清了', () => {
    expect(design).toContain('ShellPointerAmbient')
    expect(design).toContain('2027-01-01 放宽')
    // 放宽不等于取消禁令：数据表面背后仍然没有循环。
    expect(design).toContain('数据表面背后的循环禁令不变')
  })
})
