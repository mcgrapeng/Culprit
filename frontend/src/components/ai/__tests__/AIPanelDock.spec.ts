/**
 * 停靠面板的外部点击行为 —— 独立文件，严格卸载。
 *
 * 真实集群走查发现的缺陷：面板打开时，点日志区任何元素会立刻关闭它。
 * DESIGN.md 写的是「AI 分析停靠在右侧，无遮罩、非模态 ——『看着日志问问题』
 * 不是弹层」。`:modal="!inline"` 只去掉了遮罩和焦点陷阱，没有去掉
 * DismissableLayer 的「点外面就关」。
 *
 * 为什么单独一个文件：这些用例派发**真实** document 级事件，会唤醒同一份
 * 文档里所有还挂着的 DismissableLayer —— AIPanel.spec.ts 里多数用例不
 * unmount（靠 beforeEach 清 body 收拾），那些泄漏面板的 DOM 已被清空，
 * 事件一到它们照样 patch（insertBefore on null 的 unhandled rejection）。
 * 这里每个用例都卸载干净 + 排干异步队列，事件链才是被测对象而不是环境噪声。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, RouterLinkStub, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

vi.mock('vue-router', async (orig) => {
  const actual = await orig<typeof import('vue-router')>()
  return { ...actual, useRoute: () => ({ name: 'dashboard', query: {}, params: {} }) }
})

vi.mock('@/stores/cluster', () => {
  const reactiveObj: any = { activeCluster: 'demo-cluster', activeNamespace: 'default' }
  return { useClusterStore: () => reactiveObj }
})

vi.mock('@/api/endpoints', () => ({
  aiApi: {
    listProviders: vi.fn(async () => [
      { id: 1, name: 'OpenAI', provider: 'openai', model: 'gpt-4o-mini', enabled: true },
    ]),
    analyze: vi.fn(),
    analyzeStream: vi.fn(),
  },
  podsApi: {
    stats: vi.fn(async () => ({
      total_pods: 287, running: 258, pending: 17, failed: 0, succeeded: 12,
      warning_events: 25, nodes_ready: 3, nodes_total: 3, restart_top: [], recent_warns: [],
    })),
  },
}))

import AIPanel from '@/components/ai/AIPanel.vue'
import ReasonChip from '@/components/common/ReasonChip.vue'
import { useAiStore } from '@/stores/ai'
import { getI18n } from '@/i18n'

const i18n = getI18n()

beforeEach(() => {
  setActivePinia(createPinia())
  i18n.global.locale.value = 'zh-CN'
  vi.clearAllMocks()
  document.body.innerHTML = ''
})

describe('AIPanel — 停靠时点日志区不关面板', () => {
  function mountDocked() {
    return mount(AIPanel, {
      props: { inline: true },
      global: { stubs: { RouterLink: RouterLinkStub }, plugins: [i18n] },
      attachTo: document.body,
    })
  }

  function mountModal() {
    return mount(AIPanel, {
      global: { stubs: { RouterLink: RouterLinkStub }, plugins: [i18n] },
      attachTo: document.body,
    })
  }

  /**
   * 走**真实事件链**，不手工派发 reka 内部的合成事件。
   *
   * 旧测试直接在目标上派发 `dismissableLayer.pointerDownOutside` 并断言
   * defaultPrevented —— 但那个合成事件绕过了 reka 的整条链路（真正干活的
   * 处理器是 `handleAndDispatchCustomEvent` 派发时临时挂上的 once 监听器，
   * 手工派发时根本不存在）。旧实现的 document 捕获拦截恰好只对这种手工派发
   * 可见，于是「Vue emit 拦不住」成了误判 —— emit 链传的就是同一个
   * cancelable 事件本体，`preventDefault` 一直有效。
   */
  function tick(): Promise<void> {
    // reka 的 usePointerDownOutside 用 setTimeout(0) 延迟注册 document 监听。
    return new Promise((resolve) => setTimeout(resolve, 0))
  }

  /** 真实 pointerdown（bubbles 到 document 上 reka 的监听器）。 */
  async function outsidePointerDown(target: HTMLElement): Promise<void> {
    target.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await tick()
    await flushPromises()
  }

  /** 真实 focusin —— useFocusOutside 的独立分支。 */
  async function outsideFocusIn(target: HTMLElement): Promise<void> {
    target.dispatchEvent(new Event('focusin', { bubbles: true }))
    await flushPromises()
    await tick()
  }

  /**
   * 收尾排水：弹层 / Sheet 的内容 teleport 到 body，卸载后若还有排队中的
   * patch，会在下一个用例的 body 清空之后才跑（insertBefore on null）。
   * 卸载前先把队列抽干。
   */
  async function drain(): Promise<void> {
    await flushPromises()
    await tick()
    await flushPromises()
  }

  /** 面板外的一个可点元素（模拟日志区的按钮）。 */
  function outsideButton(): HTMLButtonElement {
    const b = document.createElement('button')
    b.textContent = '跟随'
    document.body.appendChild(b)
    return b
  }

  it('停靠时外部 pointerdown 不关面板', async () => {
    const store = useAiStore()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'line-1\nline-2' })
    const w = mountDocked()
    await flushPromises()
    await tick()
    const out = outsideButton()
    await outsidePointerDown(out)
    expect(store.open, '停靠时点日志区把面板关掉了').toBe(true)
    await drain()
    w.unmount(); out.remove()
    await drain()
  })

  // 实测：只拦 pointerDownOutside 时，点按钮仍会关面板 —— focusin 走的是
  // 另一条独立分支。两条路径都发 interact-outside，拦那一个就够。
  it('停靠时外部 focus 不关面板（点按钮会让它获得焦点）', async () => {
    const store = useAiStore()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'line-1\nline-2' })
    const w = mountDocked()
    await flushPromises()
    await tick()
    const out = outsideButton()
    await outsideFocusIn(out)
    expect(store.open, '停靠时外部 focus 把面板关掉了').toBe(true)
    await drain()
    w.unmount(); out.remove()
    await drain()
  })

  // 页面上的其它 DismissableLayer（ReasonChip 弹层、命令面板、下拉）必须照旧
  // 能点外面关闭 —— 01-P1-1：旧的全局捕获拦截把它们的事件一起拦了，停靠面板
  // 开着时弹层收不掉，只剩 Esc。逐层拦截下别的层的事件根本走不到本面板。
  it('停靠面板开着时，别的浮层照旧能点外面关掉', async () => {
    const store = useAiStore()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'line-1\nline-2' })
    const w = mountDocked()
    await flushPromises()
    await tick()

    // ReasonChip 的术语弹层：一个独立的 DismissableLayer。
    const chip = mount(ReasonChip, {
      props: { term: 'CrashLoopBackOff' },
      global: { plugins: [i18n] },
      attachTo: document.body,
    })
    await chip.find('button').trigger('click')
    await flushPromises()
    await tick()
    expect(document.querySelector('.w-80'), '术语弹层没打开').not.toBeNull()

    const out = outsideButton()
    await outsidePointerDown(out)

    expect(store.open, '停靠面板不该被这次点击关掉').toBe(true)
    expect(document.querySelector('.w-80'), '术语弹层没有被关掉 —— 被停靠面板误拦了').toBeNull()
    await drain()
    chip.unmount(); w.unmount(); out.remove()
    await drain()
  })

  // 非停靠（模态）时照旧可被外部点击关闭。
  it('非停靠（模态）时照旧可被外部点击关闭', async () => {
    const store = useAiStore()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'line-1\nline-2' })
    const w = mountModal()
    await flushPromises()
    await tick()
    const out = outsideButton()
    await outsidePointerDown(out)
    expect(store.open, '模态面板的外部点击被误拦了').toBe(false)
    await drain()
    w.unmount(); out.remove()
    await drain()
  })

  // Esc 仍然要能关（否则面板关不掉了）。
  it('停靠时 Esc 照旧能关闭', async () => {
    const store = useAiStore()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'line-1\nline-2' })
    const w = mountDocked()
    await flushPromises()
    expect(store.open).toBe(true)
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await flushPromises()
    expect(store.open, '停靠时 Esc 关不掉了').toBe(false)
    await drain()
    w.unmount()
    await drain()
  })
})
