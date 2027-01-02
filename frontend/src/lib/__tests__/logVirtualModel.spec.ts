import { describe, expect, it } from 'vitest'
import {
  createHeightModel,
  DATE_GROUP_HEIGHT,
  INITIAL_ESTIMATE,
  type VirtualGroupLike,
} from '../logVirtualModel'

const single = (key: string): VirtualGroupLike => ({ kind: 'single', key, expanded: false })
const date = (key: string): VirtualGroupLike => ({ kind: 'date', key, expanded: false })

/**
 * 这四条守的是「窗口外的像素由占位条代表」这句承诺兑现得对不对 —— 它一旦
 * 不成立，表现是滚动条呼吸或读者被拽回原地。
 */
describe('createHeightModel', () => {
  it('没量过的组按种类估，量过的用实测值', () => {
    const m = createHeightModel()
    const g = single('a')
    expect(m.heightOf(g)).toBe(INITIAL_ESTIMATE)

    m.setHeights([{ key: 'a', h: 30, kind: 'single', expanded: false }])
    expect(m.heightOf(g)).toBe(30)
  })

  it('日期条不进估算样本 —— 它的高度与日志行无关', () => {
    const m = createHeightModel()
    // 只量一个日期条：估算值不该被它带偏。
    m.setHeights([{ key: 'd', h: 90, kind: 'date', expanded: false }])
    expect(m.estimates().single).toBe(INITIAL_ESTIMATE)
    // 但它自己有实测高度。
    expect(m.heightOf(date('d'))).toBe(90)
    // 没有实测的日期条退回那个固定估算。
    expect(m.heightOf(date('other'))).toBe(DATE_GROUP_HEIGHT)
  })

  it('展开的组不进估算样本 —— 它每折一行就多一行', () => {
    const m = createHeightModel()
    m.setHeights([{ key: 'r', h: 400, kind: 'run', expanded: true }])
    expect(m.estimates().run).toBe(INITIAL_ESTIMATE)
    // 折起来的同款组是公平样本。
    m.setHeights([{ key: 'r2', h: 24, kind: 'run', expanded: false }])
    expect(m.estimates().run).toBe(24)
  })

  it('估算走运行平均，不是冻结的常数（偏差会累积到滚动条上）', () => {
    const m = createHeightModel()
    m.setHeights([{ key: 'a', h: 20, kind: 'single', expanded: false }])
    expect(m.estimates().single).toBe(20)
    m.setHeights([{ key: 'b', h: 30, kind: 'single', expanded: false }])
    expect(m.estimates().single).toBe(25)
  })

  it('同一个组每帧都被量只贡献一次（样本按组记）', () => {
    const m = createHeightModel()
    m.setHeights([{ key: 'a', h: 20, kind: 'single', expanded: false }])
    m.setHeights([{ key: 'a', h: 20, kind: 'single', expanded: false }])
    m.setHeights([{ key: 'a', h: 20, kind: 'single', expanded: false }])
    expect(m.estimates().single).toBe(20)
  })

  it('偏移表是前缀和，最后一格是总高', () => {
    const m = createHeightModel()
    const gs = [single('a'), single('b'), single('c')]
    m.setHeights([
      { key: 'a', h: 20, kind: 'single', expanded: false },
      { key: 'b', h: 30, kind: 'single', expanded: false },
      { key: 'c', h: 40, kind: 'single', expanded: false },
    ])
    const off = m.offsets(gs)
    expect([off[0], off[1], off[2], off[3]]).toEqual([0, 20, 50, 90])
  })

  it('indexAt 在偏移表上二分 —— 顶边在 px 或之上的最大组', () => {
    const m = createHeightModel()
    const gs = [single('a'), single('b'), single('c')]
    m.setHeights([
      { key: 'a', h: 20, kind: 'single', expanded: false },
      { key: 'b', h: 30, kind: 'single', expanded: false },
      { key: 'c', h: 40, kind: 'single', expanded: false },
    ])
    m.offsets(gs)
    expect(m.indexAt(gs, 0)).toBe(0)
    expect(m.indexAt(gs, 19)).toBe(0)
    expect(m.indexAt(gs, 20)).toBe(1)
    expect(m.indexAt(gs, 49)).toBe(1)
    expect(m.indexAt(gs, 50)).toBe(2)
    expect(m.indexAt(gs, 999)).toBe(3)
  })

  it('reset 之后同一个组再被量到不改变估算 —— 估算停在播种值上', () => {
    // 这一条钉的是一个**看起来像漏了**的行为：`reset` 清掉累加器（count 归零）
    // 却**不清样本表**，于是同一个 key 再被量到新高度时走「已存在」分支 ——
    // 只做 `sum += h - prev.h`，`count` 不加一，`sum / count` 这个不变式破了。
    //
    // 把它「修好」（`samples.clear()`）实测会让 `e2e/log-scroll-flicker` 的
    // 「内容移动量必须正好等于滚动量」漂移 2.9px（阈值 1.5px）。原因是：
    // 换折行模式后折起来的行更高，清掉样本会让估算值在滚动过程中从 22 直接
    // 跳到真实高度（约 48），于是视口上方每一个还没被量到的组都变了高度。
    // 留着旧样本，估算就停在播种值上，直到有一个**新的**组被量到。
    const m = createHeightModel()
    m.setHeights([{ key: 'a', h: 30, kind: 'single', expanded: false }])
    m.reset(22)

    m.setHeights([{ key: 'a', h: 48, kind: 'single', expanded: false }])
    expect(m.estimates().single, '同一个组再量到：估算停在播种值').toBe(22)

    // 新组才是新样本，这时候估算才动。
    m.setHeights([{ key: 'b', h: 48, kind: 'single', expanded: false }])
    expect(m.estimates().single).toBeGreaterThan(22)
  })

  it('reset 丢掉全部测量并重新播种（换折行模式时用）', () => {
    const m = createHeightModel()
    m.setHeights([{ key: 'a', h: 30, kind: 'single', expanded: false }])
    expect(m.estimates().single).toBe(30)
    expect(m.measuredCount()).toBe(1)

    m.reset(44)
    expect(m.estimates().single).toBe(44)
    expect(m.measuredCount()).toBe(0)
  })

  it('prune 丢掉不再属于任何组的测量（否则 Map 会随标签页寿命一直长）', () => {
    const m = createHeightModel()
    // 撑过阈值（`groups.length * 2 + 512`）才会裁。
    const entries = Array.from({ length: 600 }, (_, i) => ({
      key: `k${i}`, h: 22, kind: 'single' as const, expanded: false,
    }))
    m.setHeights(entries)
    expect(m.measuredCount()).toBe(600)

    // 只剩一个组活着。
    m.prune([single('k0')])
    expect(m.measuredCount()).toBe(1)
  })
})
