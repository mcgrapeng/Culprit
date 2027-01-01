import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import FilterChip from '../FilterChip.vue'

/**
 * 抽这个组件的原因写在它自己的注释里（全仓 15 处手写同一串 class）。
 * 这几条测试守的是**它替调用方保证的那三件事**：两态由 `pressed` 决定、
 * `aria-pressed` 一定在根元素上、`data-*` 落到真正的 `<button>` 上。
 */
describe('FilterChip', () => {
  it('根元素就是 button，且带 aria-pressed', () => {
    const w = mount(FilterChip, { props: { pressed: true }, slots: { default: 'ERROR+' } })
    expect(w.element.tagName, '根必须是 button —— 键盘、aria、测试都按它定位').toBe('BUTTON')
    expect(w.attributes('aria-pressed')).toBe('true')
    expect(w.text()).toBe('ERROR+')
  })

  it('pressed 变化只改颜色类，底子不变', async () => {
    const w = mount(FilterChip, { props: { pressed: false }, slots: { default: 'x' } })
    const base = 'min-h-6'
    expect(w.classes().includes(base), '未选中态也得有底子').toBe(true)
    const idle = w.classes().join(' ')

    await w.setProps({ pressed: true })
    expect(w.classes().includes(base)).toBe(true)
    expect(w.classes().join(' '), '两态的 class 必须不同').not.toBe(idle)
    expect(w.classes().join(' ')).toContain('bg-foreground')
  })

  it('透传 data-* 与 title，并合并额外 class', () => {
    const w = mount(FilterChip, {
      props: { pressed: false, title: '按 method 筛', class: 'max-w-[180px] truncate' },
      attrs: { 'data-field-chip': 'http.method' },
      slots: { default: 'x' },
    })
    // 三个日志页都按这个属性定位字段芯片（AI 引用也是）。
    expect(w.attributes('data-field-chip')).toBe('http.method')
    expect(w.attributes('title')).toBe('按 method 筛')
    expect(w.classes()).toContain('max-w-[180px]')
  })

  it('点击会冒泡出去（调用方靠 @click 干活）', async () => {
    const w = mount(FilterChip, { slots: { default: 'x' } })
    await w.trigger('click')
    expect(w.emitted('click')).toBeTruthy()
  })
})
