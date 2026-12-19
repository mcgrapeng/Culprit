/**
 * 标志只有一套：应用里那个和 README 头图那个必须是同一个标志。
 *
 * 这个仓库有过一次「同一个标志两个样子」：应用内的环是平的（`currentColor`），
 * 而头图的环是品牌渐变。理由当时写得很完整 —— 平环跟着主题走、界面不花状态色
 * 的色相 —— 理由成立，结论仍然让产品长成两张脸：浏览器标签页是渐变的，
 * 打开应用却看到素色环。
 *
 * 这条测试守的是「同一个标志」这件事本身：
 *
 *   - 几何：应用里的路径必须由生成器的 256 单位构造算出来的那一条；生成出来的
 *     五个 SVG（favicon、头像板、lockup、两张头图）里也必须是这一条。
 *   - 颜料：C 跟着主题走（`currentColor`），方块是生成器里的 `RED`，标志里没有渐变。
 *
 * 生成器是 Python，测试是 TypeScript，所以这里不去执行它 —— 那需要 CI 装
 * fonttools，而且品牌资产本来就不在测试的职责范围里。改成**读生成器源码**：
 * 它的常量和 256 单位构造是权威来源，测试照着算一遍。这样生成器改了
 * 就红，而不是等到有人发现应用和头图对不上。
 */
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import LogoMark from '@/components/common/LogoMark.vue'

const generator = readFileSync(resolve('../scripts/gen-brand-assets.py'), 'utf8')

/** 生成器产出的 SVG —— 每一处都带着同一条路径、同一块方块。 */
const GENERATED = [
  '../frontend/public/logo.svg',
  '../assets/logo-mark.svg',
  '../assets/logo-lockup.svg',
  '../assets/readme-header-light.svg',
  '../assets/readme-header-dark.svg',
]

/** 生成器里的 `RED` 常量。 */
function generatorRed(): string {
  const m = generator.match(/^RED = "(#[0-9A-Fa-f]{6})"/m)
  expect(m, '生成器里没有找到 RED 常量').toBeTruthy()
  return m![1]
}

/** 生成器里的 256 单位构造。 */
function generatorGeometry() {
  const read = (name: string) => {
    // 常量行后面带注释（`# the arm's width`），所以只取注释前的数。
    const m = generator.match(new RegExp(`^${name} = ([\\d.]+)`, 'm'))
    expect(m, `生成器里没有找到 ${name}`).toBeTruthy()
    return Number(m![1])
  }
  return {
    MARK_VB: read('MARK_VB'),
    STROKE: read('STROKE'),
    EXTENT: read('EXTENT'),
    INSET: read('INSET'),
    RADIUS: read('RADIUS'),
    GAP: read('GAP'),
  }
}

/** 与生成器的 `n()` 同一种写法：最多两位小数，不留尾零。 */
function n(v: number): string {
  const s = v.toFixed(2).replace(/0+$/, '').replace(/\.$/, '')
  return s === '-0' ? '0' : s
}

/**
 * 照着生成器的 `track_path()` 算一遍那条 d。
 *
 * 逐字照抄生成器的算法，而不是抄它的输出：常数改了，这里会跟着改，
 * 而组件里的字面量不会 —— 那正是这条测试要抓的漂移。
 */
function generatorTrackPath(): string {
  const { STROKE, EXTENT, INSET, RADIUS, GAP } = generatorGeometry()
  const x0 = INSET
  const y0 = INSET
  const x1 = INSET + EXTENT
  const y1 = INSET + EXTENT
  const ri = RADIUS - STROKE
  const xo = x1 - STROKE - GAP
  return (
    `M${n(x1)} ${n(y0)} H${n(x0 + RADIUS)} A${n(RADIUS)} ${n(RADIUS)} 0 0 0 ${n(x0)} ${n(y0 + RADIUS)} ` +
    `V${n(y1 - RADIUS)} A${n(RADIUS)} ${n(RADIUS)} 0 0 0 ${n(x0 + RADIUS)} ${n(y1)} H${n(xo)} V${n(y1 - STROKE)} ` +
    `H${n(x0 + RADIUS)} A${n(ri)} ${n(ri)} 0 0 1 ${n(x0 + STROKE)} ${n(y1 - RADIUS)} V${n(y0 + RADIUS)} ` +
    `A${n(ri)} ${n(ri)} 0 0 1 ${n(x0 + RADIUS)} ${n(y0 + STROKE)} H${n(x1)} Z`
  )
}

/** 那块方块：右下角，边长等于笔画宽。 */
function generatorCell() {
  const { STROKE, EXTENT, INSET } = generatorGeometry()
  return { x: INSET + EXTENT - STROKE, y: INSET + EXTENT - STROKE, width: STROKE, height: STROKE }
}

describe('标志只有一套：应用里的和 README 头图里的必须一致', () => {
  it('应用里的路径与生成器的 256 单位构造算出的一致', () => {
    const { MARK_VB } = generatorGeometry()
    const wrapper = mount(LogoMark)
    expect(wrapper.find('svg').attributes('viewBox')).toBe(`0 0 ${MARK_VB} ${MARK_VB}`)
    expect(wrapper.find('path').attributes('d')).toBe(generatorTrackPath())
  })

  it('方块是生成器里的那个朱红，位置和边长由构造算出', () => {
    const wrapper = mount(LogoMark)
    const rect = wrapper.find('rect').attributes()
    expect(rect.fill).toBe(generatorRed())
    expect({
      x: Number(rect.x),
      y: Number(rect.y),
      width: Number(rect.width),
      height: Number(rect.height),
    }).toEqual(generatorCell())
  })

  it('C 跟着主题走，标志里没有渐变', () => {
    const wrapper = mount(LogoMark)
    expect(wrapper.find('path').attributes('fill')).toBe('currentColor')
    expect(wrapper.find('defs').exists()).toBe(false)
    expect(wrapper.html()).not.toContain('url(#')
  })

  it('生成出来的 SVG 带着同一条路径、同一块方块', () => {
    const d = generatorTrackPath()
    const cell = generatorCell()
    const red = generatorRed()
    for (const file of GENERATED) {
      const svg = readFileSync(resolve(file), 'utf8')
      expect(svg, `${file} 里的路径不是构造算出来的那一条`).toContain(`d="${d}"`)
      expect(svg, `${file} 里的方块不是构造算出来的那一块`).toContain(
        `x="${n(cell.x)}" y="${n(cell.y)}" width="${n(cell.width)}" height="${n(cell.height)}" fill="${red}"`,
      )
    }
  })
})
