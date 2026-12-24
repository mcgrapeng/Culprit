/**
 * 登录页的两条**动态光带**。
 *
 * 2026-12-23 那次把彩带「收成细线」是错的方向：22px 的细线在登录页的交互
 * 网格上读作一道又细又暗的斜杠 —— 渲染瑕疵，不是光。后来又试过 44px 的厚
 * 彩带，仍然不对，因为两处毛病没被触及：
 *
 * 1. 网格线压在彩带**上面**，一道光被切成一段段方块；
 * 2. 形状永远不变，只有位置在动 —— 静态贴图在滑动。
 *
 * 现在换成 SVG 路径 + 沿路径流动的高光。下面守的是那三件事：
 *
 * - 光带是**路径**，且形状会变（`d: path()` 关键帧）；
 * - 有高光**沿路径流动**（dasharray + dashoffset）；
 * - 光带画在网格**上面**（z-1），并且用加色混合 —— 否则网格把它切碎。
 */
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import GlassAmbient from '@/components/common/GlassAmbient.vue'
import LoginLightLines from '@/components/common/LoginLightLines.vue'

const css = readFileSync(resolve('src/styles/main.css'), 'utf8')
const loginView = readFileSync(resolve('src/views/LoginView.vue'), 'utf8')

describe('登录页的动态光带', () => {
  it('光带是两条 SVG 路径，每条都带一层沿路径跑的高光', () => {
    const wrapper = mount(LoginLightLines)
    const paths = wrapper.findAll('path')
    // 两条光带 × 三层（辉光 / 主干 / 细芯）+ 一段高光
    expect(paths.length).toBe(8)
    expect(wrapper.findAll('.login-lightlines__spark')).toHaveLength(2)
    expect(wrapper.findAll('.login-lightlines__halo')).toHaveLength(2)
  })

  it('形状本身在动 —— 路径用 d: path() 做关键帧插值', () => {
    // 关键帧块：从本关键帧的起点到下一个 @keyframes（或文件末尾）
    const blockOf = (name: string) => {
      const start = css.indexOf(`@keyframes ${name}`)
      const next = css.indexOf('\n@keyframes ', start + 1)
      return css.slice(start, next === -1 ? css.length : next)
    }
    // 每帧都得是 path()：关键帧插值要求命令结构一致，否则浏览器瞬变。
    // `0%, 100%` 共享一个声明块，所以这里是 2 个 path() —— 起止帧 + 中间帧。
    expect(blockOf('login-lightline-sway-one').match(/d:\s*path\(/g)?.length)
      .toBeGreaterThanOrEqual(2)
    expect(blockOf('login-lightline-sway-two')).toMatch(/d:\s*path\(/)
  })

  it('高光沿着路径流动，不是整条平移', () => {
    const flow = css.slice(css.indexOf('@keyframes login-lightline-flow'))
    expect(flow.slice(0, flow.indexOf('}'))).toMatch(/stroke-dashoffset:\s*-\d/)
    const spark = css.slice(css.indexOf('.login-lightlines__spark {'))
    expect(spark.slice(0, spark.indexOf('}'))).toMatch(/stroke-dasharray:/)
  })

  it('光带画在网格上面，且用加色混合 —— 否则网格把它切碎', () => {
    // 网格是 z-0，光带是 z-1：网格的描边若压在上面，光就变成方块
    expect(loginView).toMatch(/<LoginLightLines class="z-1"/)
    const layer = css.slice(css.indexOf('.login-lightlines {'))
    expect(layer.slice(0, layer.indexOf('}'))).toMatch(/mix-blend-mode:\s*screen/)
  })

  it('用品牌渐变，不引用状态色（Signal Rule）', () => {
    const comp = readFileSync(resolve('src/components/common/LoginLightLines.vue'), 'utf8')
    for (const hex of ['#e5482c', '#e0407f', '#9b4dff', '#3a78ff']) {
      expect(comp.toLowerCase()).toContain(hex)
    }
    expect(comp).not.toMatch(/var\(--(info|success|warning|error)\)/)
  })

  it('整层 pointer-events-none，永不拦截输入', () => {
    const wrapper = mount(LoginLightLines)
    expect(wrapper.attributes('aria-hidden')).toBe('true')
    expect(wrapper.classes()).toContain('pointer-events-none')
  })

  it('reduced-motion 下光带静止（静态仍在）', () => {
    const rm = css.slice(css.indexOf('@media (prefers-reduced-motion: reduce)'))
    // 形变与流动都要停：两条光带的 sway，加上沿路径跑的高光
    const block = rm.slice(rm.indexOf('.login-lightlines__one,'))
    const rule = block.slice(0, block.indexOf('}'))
    expect(rule).toMatch(/animation-name:\s*none\s*!important/)
    for (const sel of ['.login-lightlines__one', '.login-lightlines__two', '.login-lightlines__spark']) {
      expect(rule).toContain(sel)
    }
  })
})

describe('GlassAmbient 的环境层', () => {
  it('外壳渲染两条 glass-ribbon，登录页不渲染', () => {
    // 登录页的两条动线由 LoginLightLines 负责 —— 那里是 SVG 路径 +
    // 流动高光，与这套 CSS 盒子的做法不同。
    const shell = mount(GlassAmbient, { props: { variant: 'shell' } })
    expect(shell.findAll('.glass-ribbon')).toHaveLength(2)
    expect(shell.find('.glass-ambient__glow').exists()).toBe(true)

    const login = mount(GlassAmbient, { props: { variant: 'login' } })
    expect(login.findAll('.glass-ribbon')).toHaveLength(0)
    expect(login.find('.glass-ambient__glow').exists()).toBe(true)
  })

  it('登录卡的玻璃不把环境层折进取景 —— 否则整张卡面被提亮成一团雾', () => {
    expect(loginView).toMatch(/except:\s*'\.glass-ambient'/)
  })
})
