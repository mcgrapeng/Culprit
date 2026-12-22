/**
 * 装饰网格不得拦截输入。
 *
 * 回归：登录页 1440×900 下语言切换 / 主题切换不可点 —— 铺满视口的
 * `<svg>` 命中测试返回 `rect`，`document.elementFromPoint` 落在按钮上的
 * 是透明格子而不是按钮。指针跟随监听在 window 上，所以整层
 * `pointer-events-none` 既不影响光斑，也不会挡住表单。
 */
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import InteractiveGridPattern from '../interactive-grid-pattern/InteractiveGridPattern.vue'

describe('InteractiveGridPattern 不拦截输入', () => {
  it('SVG 根节点 pointer-events-none，且格子不重新打开命中', () => {
    const w = mount(InteractiveGridPattern, {
      props: { squares: [4, 4] as [number, number] },
    })
    const svg = w.find('svg')
    expect(svg.exists()).toBe(true)
    expect(svg.classes()).toContain('pointer-events-none')
    expect(svg.attributes('aria-hidden')).toBe('true')
    expect(svg.attributes('focusable')).toBe('false')

    const rects = w.findAll('rect')
    expect(rects).toHaveLength(16)
    for (const rect of rects) {
      expect(rect.classes()).not.toContain('pointer-events-auto')
    }
  })
})
