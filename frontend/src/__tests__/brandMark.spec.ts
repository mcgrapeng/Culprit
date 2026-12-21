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
 *   - 几何：应用里的路径必须由生成器的 256 单位构造算出来的那一条。
 *   - 颜料：四段色标必须与生成器里的 `SWEEP` 相同，顺序也不能换。
 *   - id：两个实例的渐变 id 必须不同（SVG 渐变靠 id 寻址，撞了第二个会解析到
 *     第一个的渐变）。
 *
 * 生成器是 Python，测试是 TypeScript，所以这里不去执行它 —— 那需要 CI 装
 * fonttools，而且品牌资产本来就不在测试的职责范围里。改成**读生成器源码**：
 * 它的 `SWEEP` 常量和 256 单位构造是权威来源，测试照着算一遍。这样生成器改了
 * 就红，而不是等到有人发现应用和头图对不上。
 */
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { defineComponent } from 'vue'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import LogoMark from '@/components/common/LogoMark.vue'

const generator = readFileSync(resolve('../scripts/gen-brand-assets.py'), 'utf8')

/** 生成器里的 `SWEEP` 元组。 */
function generatorSweep(): string[] {
  const m = generator.match(/^SWEEP = \((.*)\)$/m)
  expect(m, '生成器里没有找到 SWEEP 常量').toBeTruthy()
  return [...m![1].matchAll(/"(#[0-9A-Fa-f]{6})"/g)].map((x) => x[1])
}

/** 生成器里的 256 单位构造。 */
function generatorGeometry() {
  const read = (name: string) => {
    // 常量行后面带注释（`# outer radius`），所以只取分号前的数。
    const m = generator.match(new RegExp(`^${name} = ([\\d.]+)`, 'm'))
    expect(m, `生成器里没有找到 ${name}`).toBeTruthy()
    return Number(m![1])
  }
  return {
    MARK_VB: read('MARK_VB'),
    RING_R: read('RING_R'),
    RING_W: read('RING_W'),
    CUT_X: read('CUT_X'),
    CELL: read('CELL'),
  }
}

/**
 * 照着生成器的 `ring_path()` 算一遍那条 d。
 *
 * 逐字照抄生成器的算法，而不是抄它的输出：常数改了，这里会跟着改，
 * 而组件里的字面量不会 —— 那正是这条测试要抓的漂移。
 */
function generatorRingPath(): string {
  const { MARK_VB, RING_R, RING_W, CUT_X } = generatorGeometry()
  const M = MARK_VB / 2
  const n = (v: number) => {
    const s = `${v.toFixed(2)}`.replace(/0+$/, '').replace(/\.$/, '')
    return s === '-0' ? '0' : s
  }
  const ri = RING_R - RING_W
  const d = CUT_X - M
  const yo = Math.sqrt(RING_R * RING_R - d * d)
  const yi = Math.sqrt(ri * ri - d * d)
  return (
    `M${n(CUT_X)} ${n(M - yo)} A${n(RING_R)} ${n(RING_R)} 0 1 0 ${n(CUT_X)} ${n(M + yo)} ` +
    `L${n(CUT_X)} ${n(M + yi)} A${n(ri)} ${n(ri)} 0 1 1 ${n(CUT_X)} ${n(M - yi)} Z`
  )
}

describe('标志只有一套：应用里的和 README 头图里的必须一致', () => {
  it('应用的环戴的是生成器里那四段色标，顺序一样', () => {
    const sweep = generatorSweep()
    expect(sweep, '生成器的 SWEEP 应该有四段').toHaveLength(4)

    const wrapper = mount(LogoMark)
    // **环的那一个渐变**，不是「所有渐变」。
    //
    // 标志现在有两条渐变：环自己的（`objectBoundingBox`，竖直）与扫描线
    // 自己的（`userSpaceOnUse`，画在与环同一段 y 上）。后者是同一套四段色标
    // 的另一份拷贝 —— 它必须存在（那道光要与它底下的环逐点同色），但它是
    // 环的**派生**，不是「环的第二份定义」。
    //
    // 所以这里断言的是：环引用的那条渐变，色标与生成器一致。而「每一条渐变
    // 的色标都与生成器一致」是另一条断言（下面那条），它比这条强 ——
    // 少了任何一条，扫描线就会用上一套颜色，光与环就对不上了。
    const stops = wrapper.findAll('linearGradient')[0]!.findAll('stop')
    expect(stops.map((s) => s.attributes('stop-color'))).toEqual(sweep)
  })

  it('每一条渐变的色标都与生成器一致（扫描线的是环的派生，不是另一套颜色）', () => {
    const sweep = generatorSweep()
    const wrapper = mount(LogoMark)
    for (const g of wrapper.findAll('linearGradient')) {
      const stops = g.findAll('stop')
      expect(
        stops.map((s) => s.attributes('stop-color')),
        `渐变 ${g.attributes('id')} 的色标与生成器不一致`,
      ).toEqual(sweep)
    }
  })

  it('应用里的路径与生成器的 256 单位构造算出的一致', () => {
    const wrapper = mount(LogoMark)
    expect(wrapper.find('path').attributes('d')).toBe(generatorRingPath())
  })

  it('方块是渐变起点的那个朱红', () => {
    const sweep = generatorSweep()
    const wrapper = mount(LogoMark)
    expect(wrapper.find('rect').attributes('fill')).toBe(sweep[0])
  })

  it('同一个应用里的两个实例，渐变 id 不同', () => {
    // id 是**每个应用**递增的，不是每次挂载递增：Vue 的 `useId()` 取的是
    // 组件树里的 `ids[1]++`，而 `ids` 是整棵树共享的。所以两个 `LogoMark`
    // 必须挂在**同一个应用**里测 —— 两次独立的 `mount()` 是两个应用，
    // 各自从 `v-0` 开始，撞号是那两次 mount 的性质，不是页面上的。
    //
    // 页面上的真实情形：顶栏和登录卡今天不会同时在场（`/login` 是裸路由），
    // 所以现在撞不上。但组件不该依赖这个巧合 —— 同一棵树里挂两个也必须各画各的。
    const Host = defineComponent({
      components: { LogoMark },
      template: '<div><LogoMark /><LogoMark /></div>',
    })
    const wrapper = mount(Host)
    // 每个实例有**两条**渐变：环自己的（`objectBoundingBox`）与扫描线自己
    // 的（`userSpaceOnUse`）。所以 id 要**按实例配对**，而不是“第一条对
    // 第二条”。
    //
    // 配对的办法是 id 的前缀：环的是 `cmark-v-N`，扫描线的是
    // `cmark-scan-v-N`。同一条 `useId()` 的计数。
    const gradients = wrapper.findAll('linearGradient')
    expect(gradients.length, '两个实例应该有四条渐变').toBe(4)

    const ringIds = gradients
      .map((g) => g.attributes('id')!)
      .filter((id) => id.startsWith('cmark-v-'))
    expect(ringIds.length, '环的渐变应该是两条').toBe(2)
    expect(ringIds[0]).not.toBe(ringIds[1])

    // 环必须指向**自己那个**渐变，不是对方的。
    const [pa, pb] = wrapper.findAll('path').map((p) => p.attributes('fill'))
    expect(pa).toBe(`url(#${ringIds[0]})`)
    expect(pb).toBe(`url(#${ringIds[1]})`)
  })

  it('渐变画在形状自己的包围盒上，不是 viewBox 上', () => {
    // 用户空间渐变在缩放过的 <g> 里会按组的坐标量，四段色标就落到错的位置。
    //
    // 只看**环的那一个**渐变（第一条）。扫描线的那条是故意用
    // `userSpaceOnUse` 的 —— 它要画在与环**同一段 y** 上（弧长归一化之后
    // 的世界坐标），才能与它底下的环逐点同色。那是扫描线自己的坐标系，
    // 与环的「画在自己的包围盒上」不冲突。
    const wrapper = mount(LogoMark)
    const g = wrapper.findAll('linearGradient')[0]!.attributes()
    expect(g.x1).toBe('0.5')
    expect(g.y1).toBe('0')
    expect(g.x2).toBe('0.5')
    expect(g.y2).toBe('1')
    // 没有 gradientUnits="userSpaceOnUse"
    expect(g.gradientUnits).toBeUndefined()
  })

  it('扫描线的渐变是 userSpaceOnUse，且画在与环同一段 y 上', () => {
    // 这条是「光与环逐点同色」的前提：环的包围盒是
    // `MARK_CENTER ± RING_R`，环自己的渐变是竖直的 `objectBoundingBox`
    // —— 所以环上任意一点 y 的颜色是确定的。扫描线用同一段 y、同一套色标，
    // 于是那道光就是环自己被照亮的那一段，而不是「另一条彩色的线」。
    const wrapper = mount(LogoMark)
    const scan = wrapper.findAll('linearGradient')[1]
    expect(scan, '扫描线没有自己的渐变').toBeDefined()
    const g = scan!.attributes()
    expect(g.gradientUnits).toBe('userSpaceOnUse')
    expect(Number(g.y1)).toBe(128 - 112)
    expect(Number(g.y2)).toBe(128 + 112)
  })
})
