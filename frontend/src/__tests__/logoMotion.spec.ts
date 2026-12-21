/**
 * 标志的那道扫描光，几何必须与标志自己算得出来。
 *
 * 这个仓库有过一次「同一个标志两个样子」：应用内的环是平的（`currentColor`），
 * 而头图的环是品牌渐变。理由当时写得很完整 —— 平环跟着主题走、界面不花状态色
 * 的色相 —— 理由成立，结论仍然让产品长成两张脸：浏览器标签页是渐变的，
 * 打开应用却看到素色环。
 *
 * `brandMark.spec.ts` 守的是**标志本身**（环的路径、四段色标、渐变 id）。
 * 这一份守的是**扫描光**：它是环带中线上的一段弧，画错了就会骑到环的外沿
 * 上、或者掉进内圈的空白里 —— 那道光于是读成一根浮在标志旁边的线，而不是
 * 环自己被照亮的那一段。
 *
 * 同样的形状：不去执行 Python 生成器（那要 CI 装 fonttools），改成**读生成
 * 器源码**，照着算一遍。生成器改了这里就红。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { MARK, MARK_CENTER, SCAN_R, SWEEP_Y0, SWEEP_Y1, scanArcPath } from '@/lib/logoMotion'

const generator = readFileSync(resolve('../scripts/gen-brand-assets.py'), 'utf8')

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
 * 与生成器 `n()` 同一个格式化：最多两位小数、不留尾零。
 *
 * 抄的是**算法**而不是输出 —— 常数改了这里会跟着改，而组件里的字面量不会。
 * 那正是这条测试要抓的漂移。
 */
function n(v: number): string {
  const s = v.toFixed(2).replace(/0+$/, '').replace(/\.$/, '')
  return s === '-0' ? '0' : s
}

describe('扫描光与标志出自同一套构造', () => {
  it('镜像的常数与生成器一致', () => {
    const g = generatorGeometry()
    expect(MARK.vb).toBe(g.MARK_VB)
    expect(MARK.ringR).toBe(g.RING_R)
    expect(MARK.ringW).toBe(g.RING_W)
    expect(MARK.cutX).toBe(g.CUT_X)
    expect(MARK.cell).toBe(g.CELL)
    expect(MARK_CENTER).toBe(g.MARK_VB / 2)
  })

  it('扫描线跑在环带的中线上（在带子里面，不在外沿、也不在内圈的空白）', () => {
    const g = generatorGeometry()
    const inner = g.RING_R - g.RING_W
    // 中线必须在带子之内 —— 不在带子里的光，读起来是浮在标志旁边的一根线。
    expect(SCAN_R).toBeGreaterThan(inner)
    expect(SCAN_R).toBeLessThan(g.RING_R)
    expect(SCAN_R).toBe(g.RING_R - g.RING_W / 2)
  })

  it('扫描线的弧两端落在环的同一道竖切面上', () => {
    const g = generatorGeometry()
    const d = g.CUT_X - g.MARK_VB / 2
    const y = Math.sqrt(SCAN_R * SCAN_R - d * d)
    expect(scanArcPath()).toBe(
      `M${n(g.CUT_X)} ${n(g.MARK_VB / 2 - y)} ` +
        `A${n(SCAN_R)} ${n(SCAN_R)} 0 1 0 ${n(g.CUT_X)} ${n(g.MARK_VB / 2 + y)}`,
    )
  })

  it('扫描线的渐变画在环的包围盒那一段 y 上（于是光与它底下的环逐点同色）', () => {
    const g = generatorGeometry()
    // 环的包围盒：外半径上下。
    expect(SWEEP_Y0).toBe(g.MARK_VB / 2 - g.RING_R)
    expect(SWEEP_Y1).toBe(g.MARK_VB / 2 + g.RING_R)
  })

  it('扫描线没有画到环外面去', () => {
    // 弧的端点 y 必须落在环的包围盒之内 —— 这是「光在带子里」的另一个说法，
    // 也是唯一一个**看渲染结果**就能验的形状。
    const g = generatorGeometry()
    const m = scanArcPath().match(/M[\d.]+ ([\d.]+)/)
    expect(m, '扫描线的路径里读不出起点').toBeTruthy()
    const startY = Number(m![1])
    expect(startY).toBeGreaterThanOrEqual(SWEEP_Y0)
    expect(startY).toBeLessThanOrEqual(SWEEP_Y1)
  })
})
