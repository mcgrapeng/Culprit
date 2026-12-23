/**
 * 环境层（登录页 / 外壳）的两条动线。
 *
 * 2026-12-22 那次「环境层清理」把登录页的彩带撤了，只剩交互网格；现在把
 * 两条线放回来，但换了做法：用**品牌渐变**（与标志同一套颜料：朱红 →
 * 品红 → 紫 → 蓝）而不是状态色，收成细线而不是 52px 厚的彩条。下面守三件
 * 事：两条线都在、不花状态色、卡面不把它折进玻璃（`except`）。
 */
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import GlassAmbient from '@/components/common/GlassAmbient.vue'

const css = readFileSync(resolve('src/styles/main.css'), 'utf8')
const loginView = readFileSync(resolve('src/views/LoginView.vue'), 'utf8')

describe('GlassAmbient 的两条动线', () => {
  it('登录页与外壳都渲染两条 glass-ribbon', () => {
    for (const variant of ['login', 'shell'] as const) {
      const wrapper = mount(GlassAmbient, { props: { variant } })
      expect(wrapper.findAll('.glass-ribbon')).toHaveLength(2)
      expect(wrapper.find('.glass-ambient__glow').exists()).toBe(true)
    }
  })

  it('登录页的线用品牌渐变，不引用状态色（Signal Rule）', () => {
    const start = css.indexOf('.glass-ambient--login .glass-ribbon {')
    expect(start, '登录页的 ribbon 规则不见了').toBeGreaterThan(-1)
    const block = css.slice(start, css.indexOf('}', start))
    expect(block).toMatch(/animation:\s*glass-ribbon-drift/)
    // 品牌四色：朱红 / 品红 / 紫 / 蓝
    for (const hex of ['#e5482c', '#e0407f', '#9b4dff', '#3a78ff']) {
      expect(block.toLowerCase()).toContain(hex)
    }
    // 状态色只表达状态，不当装饰
    expect(block).not.toMatch(/var\(--(info|success|warning|error)\)/)
  })

  it('两条线速度不同，相位不会锁在一起', () => {
    const one = css.slice(css.indexOf('.glass-ambient--login .glass-ribbon--one'))
    const two = css.slice(css.indexOf('.glass-ambient--login .glass-ribbon--two'))
    expect(two.slice(0, two.indexOf('}'))).toMatch(/animation-duration:/)
    expect(one.slice(0, one.indexOf('}'))).toMatch(/--ribbon-angle:/)
    expect(two.slice(0, two.indexOf('}'))).toMatch(/--ribbon-angle:/)
  })

  it('reduced-motion 下两条线停住（静态仍在）', () => {
    const rm = css.slice(css.indexOf('@media (prefers-reduced-motion: reduce)'))
    const block = rm.slice(rm.indexOf('.glass-ribbon'))
    expect(block.slice(0, block.indexOf('}'))).toMatch(/animation:\s*none/)
  })

  it('登录卡的玻璃不把环境层折进取景 —— 否则整张卡面被提亮成一团雾', () => {
    expect(loginView).toMatch(/except:\s*'\.glass-ambient'/)
  })
})
