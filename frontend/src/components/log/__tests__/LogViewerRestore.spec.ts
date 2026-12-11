/**
 * 跨导航回来继续读：阅读记忆的**延迟落位**（03-P2-9 的 LogViewer 侧）。
 *
 * 重进 Pod 详情时历史是异步回填的 —— `restoreScrollMemory` 在 onMounted 的
 * nextTick 里跑，那一刻模型是空的，按组 key 找不到东西。旧代码直接 return，
 * 记忆作废：读者被丢在缓冲顶部，要么滚要么再点一次「加载更早」。
 *
 * 现在记忆挂起，settle() 每次模型变化都试着重放，组到了就落位；读者自己
 * 一动（真实的 scroll 事件）就作废 —— 与已应用恢复的接管规则同一条。
 *
 * 观察面与 LogViewerAnchorYield.spec 同款：打桩 scroller 的 scrollTo 数调用。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, mount, flushPromises } from '@vue/test-utils'
import LogViewer from '../LogViewer.vue'
import type { LogLineOut } from '@/api/types'
import { getI18n } from '@/i18n'

enableAutoUnmount(afterEach)

const i18n = getI18n()

function lines(n: number): LogLineOut[] {
  return Array.from({ length: n }, (_, i) => ({
    timestamp: `2026-01-01T00:00:${String(i % 60).padStart(2, '0')}Z`,
    content: `line ${i}`,
    container: 'web',
    severity: 'info',
  })) as LogLineOut[]
}

const frame = () => new Promise((r) => requestAnimationFrame(() => r(null)))

function mountViewer(props: Partial<Record<string, unknown>> = {}) {
  const w = mount(LogViewer, {
    props: {
      lines: lines(40), namespace: 'ns', podName: 'pod', autoFollow: false, streaming: false,
      ...props,
    },
    global: { plugins: [i18n] },
    attachTo: document.body,
  })
  const scroller = w.element.querySelector('[role="log"]') as HTMLElement
  Object.defineProperty(scroller, 'scrollHeight', { value: 5000, configurable: true })
  Object.defineProperty(scroller, 'clientHeight', { value: 1000, configurable: true })
  Object.defineProperty(scroller, 'scrollTop', { value: 0, writable: true, configurable: true })
  const tops: number[] = []
  ;(scroller as unknown as { scrollTo: (o: ScrollToOptions) => void }).scrollTo = (o: ScrollToOptions) => {
    tops.push(o.top ?? 0)
    ;(scroller as { scrollTop: number }).scrollTop = o.top ?? 0
  }
  return { w, scroller, tops }
}

describe('LogViewer — 阅读记忆的延迟落位', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    i18n.global.locale.value = 'zh-CN'
    sessionStorage.clear()
    document.body.innerHTML = ''
  })

  it('模型还没到时记忆不丢，组到了就落位', async () => {
    // 先挂一次拿到真实组 key（记忆里存的是身份，不是像素）。
    const first = mountViewer()
    await flushPromises()
    const gkey = first.w.element.querySelector('[data-gkey]')?.getAttribute('data-gkey')
    expect(gkey, '拿不到组 key').toBeTruthy()
    first.w.unmount()
    await flushPromises()

    // 模拟「返回列表再进来」：记忆在，模型空（历史还没回填）。
    sessionStorage.setItem(
      'culprit:log-scroll::ns:pod',
      JSON.stringify({ key: gkey, offset: 100 }),
    )
    const { w, scroller, tops } = mountViewer({ lines: [] })
    await flushPromises()
    await frame()
    // 模型空：还没落 —— 但也没丢（下面组到了才见分晓）。
    expect(tops.filter((t) => Math.abs(t - 100) < 2), '模型空时不该跳').toHaveLength(0)

    // 历史到了（同一批行，组 key 相同）。
    await w.setProps({ lines: lines(40) })
    await flushPromises()
    await frame()
    await flushPromises()

    // 记忆的目标 = 组偏移(0) + 100。落位发生过。
    expect(tops.some((t) => Math.abs(t - 100) < 2), '记忆没有落位').toBe(true)
    expect(Math.abs(scroller.scrollTop - 100) < 2, '落位落错了位置').toBe(true)
    w.unmount()
    void scroller
  })

  it('读者自己动了，挂起的记忆作废', async () => {
    const first = mountViewer()
    await flushPromises()
    const gkey = first.w.element.querySelector('[data-gkey]')?.getAttribute('data-gkey')
    first.w.unmount()
    await flushPromises()

    sessionStorage.setItem(
      'culprit:log-scroll::ns:pod',
      JSON.stringify({ key: gkey, offset: 100 }),
    )
    const { w, scroller, tops } = mountViewer({ lines: [] })
    await flushPromises()

    // 读者接管：真实滚动（scrollTop 变了 + scroll 事件）。
    ;(scroller as { scrollTop: number }).scrollTop = 420
    scroller.dispatchEvent(new Event('scroll'))
    await flushPromises()
    tops.length = 0

    await w.setProps({ lines: lines(40) })
    await flushPromises()
    await frame()
    await flushPromises()
    expect(tops.some((t) => Math.abs(t - 100) < 2), '读者接管后记忆不该复活').toBe(false)
    w.unmount()
  })
})
