import { describe, expect, it, vi } from 'vitest'
import {
  createSeverityStripInteraction,
  STRIP_DRAG_THRESHOLD,
} from '../logSeverityStripInteraction'

/** 一个 24px 宽、200px 高的条；内容是 20000px。 */
function setup(opts?: { total?: number; vh?: number; scrollTop?: number }) {
  const state = { top: opts?.scrollTop ?? 0 }
  const scrollTo = vi.fn((t: number) => { state.top = t })
  const geo = {
    scrollTop: () => state.top,
    viewportHeight: () => opts?.vh ?? 600,
    totalHeight: () => opts?.total ?? 20000,
    scrollTo,
  }
  const dragFlags: boolean[] = []
  const it2 = createSeverityStripInteraction(geo, (d) => dragFlags.push(d))
  return { it: it2, scrollTo, state, dragFlags }
}

/** 造一个 pointer 事件；`currentTarget` 的 rect 是 24×200 的条。 */
function ptr(type: string, clientY: number, pointerId = 1, isPrimary = true) {
  const strip = {
    getBoundingClientRect: () => ({ height: 200, top: 0, bottom: 200 }),
    setPointerCapture: vi.fn(),
  }
  return {
    type, clientY, pointerId, isPrimary,
    currentTarget: strip,
    preventDefault: vi.fn(),
  } as unknown as PointerEvent & { currentTarget: { setPointerCapture: unknown } }
}

describe('createSeverityStripInteraction', () => {
  it('按下不动不会跳 —— 手指落在条上不该瞬移上万行', () => {
    const { it: h, scrollTo } = setup()
    h.onPointerDown(ptr('pointerdown', 100))
    expect(scrollTo).not.toHaveBeenCalled()
    expect(h.dragging).toBe(true)
  })

  it('位移小于阈值不跳（6px）', () => {
    const { it: h, scrollTo } = setup()
    h.onPointerDown(ptr('pointerdown', 100))
    h.onPointerMove(ptr('pointermove', 100 + STRIP_DRAG_THRESHOLD - 1))
    expect(scrollTo).not.toHaveBeenCalled()
  })

  it('越过阈值先对齐到手指下，之后才是增量拖拽', () => {
    const { it: h, scrollTo } = setup()
    h.onPointerDown(ptr('pointerdown', 100))
    h.onPointerMove(ptr('pointermove', 110))
    // 对齐：落在条 55% 处 → 20000*0.55 - 300 = 10700。
    expect(scrollTo).toHaveBeenCalledTimes(1)
    expect(scrollTo).toHaveBeenLastCalledWith(10700)
    h.onPointerMove(ptr('pointermove', 120))
    // 增量：从 110 到 120 是 10px，条上 1px = 20000/200 = 100px → +1000。
    expect(scrollTo).toHaveBeenLastCalledWith(11700)
  })

  it('拖出条之外仍能继续推（增量，不是绝对位置）', () => {
    const { it: h, scrollTo } = setup()
    h.onPointerDown(ptr('pointerdown', 100))
    h.onPointerMove(ptr('pointermove', 110))
    h.onPointerMove(ptr('pointermove', -50)) // 拖到条上面很远
    // 相对 110 的位移是 -160px → -16000，从 10700 出发被夹到 0。
    expect(scrollTo).toHaveBeenLastCalledWith(0)
  })

  it('没越过阈值就松手 = 点击，跳到落点', () => {
    const { it: h, scrollTo } = setup()
    h.onPointerDown(ptr('pointerdown', 100)) // 条 50% 处
    h.onPointerUp(ptr('pointerup', 100))
    expect(scrollTo).toHaveBeenLastCalledWith(10000 - 300)
  })

  it('pointercancel 不算点击 —— 系统把指针抢走时读者没有跳的意图', () => {
    const { it: h, scrollTo } = setup()
    h.onPointerDown(ptr('pointerdown', 100))
    h.onPointerUp(ptr('pointercancel', 100))
    expect(scrollTo).not.toHaveBeenCalled()
    expect(h.dragging).toBe(false)
  })

  it('第二根手指的移动不驱动拖拽（按 pointerId 认主）', () => {
    const { it: h, scrollTo } = setup()
    h.onPointerDown(ptr('pointerdown', 100, 1))
    h.onPointerMove(ptr('pointermove', 130, 2, false))
    expect(scrollTo).not.toHaveBeenCalled()
  })

  it('第二根手指抬起不结束拖拽（主指针还按着）', () => {
    const { it: h } = setup()
    h.onPointerDown(ptr('pointerdown', 100, 1))
    h.onPointerUp(ptr('pointerup', 100, 2, false))
    expect(h.dragging).toBe(true)
  })

  it('拖拽中再落指不重置基线', () => {
    const { it: h, scrollTo } = setup()
    h.onPointerDown(ptr('pointerdown', 100, 1))
    h.onPointerMove(ptr('pointermove', 110, 1))
    const after = scrollTo.mock.calls.length
    h.onPointerDown(ptr('pointerdown', 40, 2, true))
    h.onPointerMove(ptr('pointermove', 120, 1))
    // 基线仍是 110，不是被第二根手指重置成 40。
    expect(scrollTo).toHaveBeenLastCalledWith(11700)
    expect(scrollTo.mock.calls.length).toBe(after + 1)
  })

  it('clear 清掉状态（条消失时不能把 dragging 卡在 true）', () => {
    const { it: h } = setup()
    h.onPointerDown(ptr('pointerdown', 100))
    h.clear()
    expect(h.dragging).toBe(false)
  })

  it('方向键按视口高度滚，Home/End 到两端，其余键不拦', () => {
    const { it: h, scrollTo } = setup({ scrollTop: 5000 })
    const key = (k: string) => {
      const e = { key: k, preventDefault: vi.fn() }
      h.onKey(e as unknown as KeyboardEvent)
      return e
    }
    key('ArrowDown')
    expect(scrollTo).toHaveBeenLastCalledWith(5000 + 600 * 0.25)
    // 上一次 scrollTo 把位置推进了，所以 PageDown 从新位置算起。
    key('PageDown')
    expect(scrollTo).toHaveBeenLastCalledWith(5000 + 600 * 0.25 + 600)
    key('Home')
    expect(scrollTo).toHaveBeenLastCalledWith(0)
    key('End')
    expect(scrollTo).toHaveBeenLastCalledWith(20000 - 600)
    const other = key('a')
    expect(other.preventDefault).not.toHaveBeenCalled()
  })
})
