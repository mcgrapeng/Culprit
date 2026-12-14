/**
 * 分布条的拖拽状态机（tap / drag / cancel）—— 回归闸门。
 *
 * 这段状态机有三段踩坑史的分支（`LogViewer.vue` 的注释里记着事故）：
 *   - 卡死的 `stripDragging`（元素消失 / 系统抢走指针后残留）；
 *   - `pointercancel` 被当成点击补跳（iOS 三指滑动、下拉通知中心瞬移万行日志）；
 *   - tap 与 drag 的消歧（6px 阈值，越过之后 1:1 跟手）。
 *
 * 而 `__tests__` 对它一直是零覆盖 —— 任何一次重构把 cancel 收尾「顺手统一」
 * 成也算一次点击，都没有测试会红（2026-12-12 八维度审查 01-P1-8）。
 *
 * 观察面：`scrollToPosition` 收敛到 `el.scrollTo`，所以打桩 scroller 的
 * `scrollTo` 记录每一次跳转，再按状态机的契约数次数、算增量。happy-dom 不做
 * 布局 —— scrollHeight / clientHeight / 分布条的 rect 全部人为给值（同
 * LogViewerAnchorYield.spec.ts 的做法）。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, mount, flushPromises } from '@vue/test-utils'
import LogViewer from '../LogViewer.vue'
import type { LogLineOut } from '@/api/types'
import { getI18n } from '@/i18n'

enableAutoUnmount(afterEach)

const i18n = getI18n()

const SCROLL_HEIGHT = 5000
const CLIENT_HEIGHT = 1000
const STRIP_HEIGHT = 400

function lines(n: number): LogLineOut[] {
  return Array.from({ length: n }, (_, i) => ({
    timestamp: `2026-01-01T00:00:${String(i % 60).padStart(2, '0')}Z`,
    content: `line ${i}`,
    container: 'web',
    severity: i % 20 === 0 ? 'error' : 'info',
  })) as LogLineOut[]
}

interface Harness {
  strip: HTMLElement
  scrollTopOf: () => number
  calls: () => number[]
  reset: () => void
}

function mountViewer(): Harness {
  const w = mount(LogViewer, {
    props: { lines: lines(400), namespace: 'ns', podName: 'pod', autoFollow: false, streaming: false },
    global: { plugins: [i18n] },
    attachTo: document.body,
  })
  const scroller = w.element.querySelector('[role="log"]') as HTMLElement
  Object.defineProperty(scroller, 'scrollHeight', { value: SCROLL_HEIGHT, configurable: true })
  Object.defineProperty(scroller, 'clientHeight', { value: CLIENT_HEIGHT, configurable: true })
  Object.defineProperty(scroller, 'scrollTop', { value: 0, writable: true, configurable: true })

  // scrollToPosition 收敛到 el.scrollTo —— 记录它就是记录每一次跳转。
  // 桩里回写 scrollTop：dragStartTop 读的是 scrollTop（增量拖拽的基准），
  // 不回写的话基准永远是 0，增量断言测不出漂移。
  const tops: number[] = []
  ;(scroller as unknown as { scrollTo: (o: ScrollToOptions) => void }).scrollTo = (o: ScrollToOptions) => {
    tops.push(o.top ?? 0)
    ;(scroller as { scrollTop: number }).scrollTop = o.top ?? 0
  }

  // syncViewMetrics 由 scroll 事件驱动 —— 派发一次让 viewHeight 生效，
  // showStrip（total > viewHeight * 1.5）才稳定为真。
  scroller.dispatchEvent(new Event('scroll'))
  const strip = w.element.querySelector('[role="slider"]') as HTMLElement
  expect(strip, '分布条没有渲染（showStrip 为假）').not.toBeNull()
  stubStripRect(strip)

  return {
    strip,
    scrollTopOf: () => (scroller as { scrollTop: number }).scrollTop,
    calls: () => tops,
    reset: () => { tops.length = 0 },
  }
}

/** 分布条的几何：400px 高、贴顶。r.height <= 0 时组件的守卫会直接返回。 */
function stubStripRect(strip: HTMLElement): void {
  vi.spyOn(strip, 'getBoundingClientRect').mockReturnValue({
    top: 0, height: STRIP_HEIGHT, bottom: STRIP_HEIGHT, left: 0, right: 24, width: 24, x: 0, y: 0,
    toJSON: () => ({}),
  } as DOMRect)
}

/** 指针事件：happy-dom 没有 PointerEvent，按 handler 读的字段给就够。
 *  isPrimary 默认 true —— 真实的主指针恒为 true；多指用例显式传 false。 */
function pointer(type: string, clientY: number, opts: { pointerId?: number; isPrimary?: boolean } = {}): Event {
  const ev = new Event(type)
  Object.assign(ev, { clientY, pointerId: opts.pointerId ?? 1, isPrimary: opts.isPrimary ?? true })
  return ev
}

function down(strip: HTMLElement, y: number): void {
  // setPointerCapture 的存在性在 happy-dom 里不保证 —— 状态机只是调用它，
  // 与被测行为无关，换成空桩。
  ;(strip as unknown as { setPointerCapture: (id: number) => void }).setPointerCapture = () => {}
  strip.dispatchEvent(pointer('pointerdown', y))
}

describe('LogViewer 分布条 — tap / drag / cancel 状态机', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    i18n.global.locale.value = 'zh-CN'
    sessionStorage.clear()
    document.body.innerHTML = ''
  })

  it('点一下（位移 < 6px）恰好跳一次', () => {
    const h = mountViewer()
    h.reset()
    down(h.strip, 100)
    h.strip.dispatchEvent(pointer('pointermove', 102)) // 2px，阈值内
    h.strip.dispatchEvent(pointer('pointermove', 103))
    h.strip.dispatchEvent(pointer('pointerup', 103))
    expect(h.calls(), 'tap 不是一次跳转').toHaveLength(1)
  })

  it('越过阈值是拖拽：对齐一次，之后每步 1:1 增量', () => {
    const h = mountViewer()
    h.reset()
    down(h.strip, 100)
    h.strip.dispatchEvent(pointer('pointermove', 112)) // 越过 6px → 对齐
    expect(h.calls(), '越过阈值的那一步应对齐到手指下').toHaveLength(1)
    const base = h.scrollTopOf()
    expect(base).toBe(h.calls()[0])

    h.strip.dispatchEvent(pointer('pointermove', 132)) // +20px
    h.strip.dispatchEvent(pointer('pointermove', 152)) // +20px
    const calls = h.calls()
    expect(calls).toHaveLength(3)
    // 1:1 增量：等量手指步进 = 等量内容位移（拖拽起点已对齐到 call[0]）。
    expect(calls[2] - calls[1]).toBeCloseTo(calls[1] - calls[0], 5)
    // 真的动了，不是守卫把它变成 0 === 0 的假绿。
    expect(calls[2]).toBeGreaterThan(calls[1])
  })

  it('拖拽中第二根手指落下不重置基线', () => {
    // 分布条紧贴屏幕右缘，390px 上另一根手指擦过它就会把滚动位置跳走
    // （01-P2-12）。
    const h = mountViewer()
    h.reset()
    down(h.strip, 100)
    h.strip.dispatchEvent(pointer('pointermove', 112)) // 主指针越过阈值，对齐
    const base = h.scrollTopOf()
    expect(h.calls()).toHaveLength(1)

    // 第二根手指（非主指针）落在条上：不得重置 stripDownY / dragStartTop。
    h.strip.dispatchEvent(pointer('pointerdown', 300, { pointerId: 2, isPrimary: false }))
    h.strip.dispatchEvent(pointer('pointermove', 320, { pointerId: 2, isPrimary: false }))
    // 主指针继续拖：增量仍以原来的基线算，没有被第二根手指带跑。
    h.strip.dispatchEvent(pointer('pointermove', 132))
    const calls = h.calls()
    expect(calls).toHaveLength(2)
    // 第二根手指没有产生任何跳转。
    expect(calls[1]).not.toBe(calls[0])
    expect(base).toBe(calls[0])
  })

  it('pointercancel 不算点击，也不留拖拽残态', () => {
    const h = mountViewer()
    h.reset()
    down(h.strip, 100)
    h.strip.dispatchEvent(pointer('pointercancel', 100))
    expect(h.calls(), '系统抢走指针时不该跳转').toHaveLength(0)
    // 残态检查：后续的 move / up 都不能再触发任何东西。
    h.strip.dispatchEvent(pointer('pointermove', 300))
    h.strip.dispatchEvent(pointer('pointerup', 300))
    expect(h.calls()).toHaveLength(0)
  })

  it('lostpointercapture 同 pointercancel：收尾但不补跳', () => {
    const h = mountViewer()
    h.reset()
    down(h.strip, 100)
    h.strip.dispatchEvent(pointer('lostpointercapture', 100))
    expect(h.calls()).toHaveLength(0)
    h.strip.dispatchEvent(pointer('pointermove', 300))
    h.strip.dispatchEvent(pointer('pointerup', 300))
    expect(h.calls()).toHaveLength(0)
  })

  it('拖拽中分布条消失再回来，拖拽态已清零', async () => {
    const h = mountViewer()
    const scroller = document.querySelector('[role="log"]') as HTMLElement
    h.reset()
    down(h.strip, 100)

    // 内容变短到不需要滚动：把视口撑到比内容还高 → showStrip 假。
    // v-if 的摘除要过一次 flush 才落盘（前几条断言的是记录数组，没这问题）。
    Object.defineProperty(scroller, 'clientHeight', { value: SCROLL_HEIGHT * 10, configurable: true })
    scroller.dispatchEvent(new Event('scroll'))
    await flushPromises()
    expect(document.querySelector('[role="slider"]'), '分布条没有消失').toBeNull()

    // 再回来。
    Object.defineProperty(scroller, 'clientHeight', { value: CLIENT_HEIGHT, configurable: true })
    scroller.dispatchEvent(new Event('scroll'))
    await flushPromises()
    const back = document.querySelector('[role="slider"]') as HTMLElement
    expect(back).not.toBeNull()
    stubStripRect(back)

    // 布局变化会让测量管线落一次锚点校正（settle → applyAnchor，另一次
    // scrollTo）—— 那是背景噪声，不是状态机的跳转。等它落地再清零计数，
    // 下面测的就只剩「旧拖拽活没活」。
    await new Promise((r) => setTimeout(r, 0))
    await flushPromises()
    h.reset()

    // 旧拖拽已死：这里没有 pointerdown，move/up 不得触发跳转或拖拽。
    back.dispatchEvent(pointer('pointermove', 300))
    back.dispatchEvent(pointer('pointerup', 300))
    expect(h.calls(), '消失时拖拽态没有清零').toHaveLength(0)
  })
})
