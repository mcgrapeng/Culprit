/**
 * 半截答案**不能**变成「已完成的一轮」。
 *
 * 场景：模型只写了开头就超时 / 被读者停止 / 被 provider 截断，读者关掉面板
 * 再打开 —— 那半截回来后如果**看起来像完整答案**，下一次提问就会把它当作
 * 已完成的历史轮次发给模型，于是模型收到一段半截的「结论」当作前情。
 *
 * 这是关于证据的一句假话：模型会以为上一轮的诊断是完整的。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, RouterLinkStub, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

vi.mock('vue-router', async (orig) => {
  const actual = await orig<typeof import('vue-router')>()
  return { ...actual, useRoute: () => ({ name: 'dashboard', query: {}, params: {} }) }
})

vi.mock('@/stores/cluster', () => {
  const obj: any = { activeCluster: 'demo-cluster', activeNamespace: 'default' }
  return { useClusterStore: () => obj }
})

/** 让流在写出一段之后抛错 —— 模拟超时 / provider 故障。 */
vi.mock('@/api/endpoints', () => ({
  aiApi: {
    listProviders: vi.fn(async () => [
      { id: 1, name: 'OpenAI', provider: 'openai', model: 'gpt-4o-mini', enabled: true },
    ]),
    analyze: vi.fn(),
    analyzeStream: vi.fn(async (...args: unknown[]) => {
      const onDelta = args[7] as ((text: string) => void) | undefined
      onDelta?.('根因是数据库连接池耗尽。')
      throw new Error('模型响应超时，请稍后再试')
    }),
  },
  podsApi: {
    stats: vi.fn(async () => ({
      total_pods: 1, running: 1, pending: 0, failed: 0, succeeded: 0,
      warning_events: 0, nodes_ready: 1, nodes_total: 1, restart_top: [], recent_warns: [],
    })),
  },
}))

import AIPanel from '@/components/ai/AIPanel.vue'
import { aiApi } from '@/api/endpoints'
import { useAiStore } from '@/stores/ai'
import { getI18n } from '@/i18n'

const i18n = getI18n()
const CONTENT = ['line-0', 'line-1'].join('\n')

beforeEach(() => {
  setActivePinia(createPinia())
  i18n.global.locale.value = 'zh-CN'
  vi.clearAllMocks()
  localStorage.clear()
  document.body.innerHTML = ''
})

function mountPanel() {
  return mount(AIPanel, {
    global: { stubs: { RouterLink: RouterLinkStub }, plugins: [i18n] },
    attachTo: document.body,
  })
}

function analyzeButton(): HTMLButtonElement {
  const btn = Array.from(document.querySelectorAll('button'))
    .find((b) => b.textContent?.trim() === '分析')
  if (!btn) throw new Error('no analyze button in the DOM (still loading?)')
  return btn
}

describe('AIPanel —— 半截答案不进入历史', () => {
  it('失败后关掉再打开：那半截仍带着「这是失败」的声明', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: CONTENT })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()

    // 半截答案已经写出来了，错误也在。
    expect(store.lastAnswer).toContain('根因是数据库连接池耗尽')
    expect(document.body.textContent).toContain('模型响应超时')

    // 关掉面板（rememberExchange 存下这条）。
    store.open = false
    await flushPromises()
    // **重新打开走的是 openAnalyze**（requestId 变 → watch 里 rememberExchange
    // → 再 restoreExchange）。只改 store.open 不会触发恢复。
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: CONTENT })
    await flushPromises()

    // 恢复之后：那半截**必须**还带着错误声明 —— 否则读者以为模型就说了这些。
    // （文案可以是任何一种失败说明，断言的是「有声明」这件事。）
    expect(document.body.textContent).toMatch(/超时|不完整|停止/)
  })

  it('恢复的是原本那句失败原因，不是一律说成「模型停止返回数据」', async () => {
    // 权限拒绝 / provider 鉴权失败 / context 超限 —— 那些都记在 error 里。
    // 只存「不完整」一个布尔会把它们都还原成「模型停止返回数据」，把读者
    // 引向模型，而真正该查的是权限或配额。
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: CONTENT })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    expect(document.body.textContent).toContain('模型响应超时，请稍后再试')

    store.open = false
    await flushPromises()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: CONTENT })
    await flushPromises()

    // 恢复后仍是原本那句 —— 不是被换成「模型停止返回数据」。
    expect(document.body.textContent).toContain('模型响应超时，请稍后再试')
    expect(document.body.textContent).not.toContain('模型停止返回数据')
  })

  it('恢复后的半截不会被当成已完成的一轮推进 history', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: CONTENT })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()

    store.open = false
    await flushPromises()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: CONTENT })
    await flushPromises()

    // 再问一次 —— 这次的请求里，history 必须是空的（那半截不是已完成的一轮）。
    const calls = (aiApi.analyzeStream as unknown as { mock: { calls: unknown[][] } }).mock.calls
    const before = calls.length
    analyzeButton().click()
    await flushPromises()

    const last = calls[calls.length - 1] ?? calls[before - 1]!
    // `history` 是 analyzeStream 的第 15 个参数（index 14）：
    // cluster, namespace, name, providerId, logLines, question, scope,
    // onDelta, signal, context, contextIsUserSupplied, onEvidence,
    // targetKind, evidenceWindow, history, onUsage, onTruncated, retrieval
    const historyArg = last[14]
    // 断言的是**内容**：那半截（「根因是数据库连接池耗尽」）不能在里面。
    const dump = JSON.stringify(historyArg ?? null)
    expect(dump, '恢复后的半截不该被当成已完成的一轮').not.toContain('根因是数据库连接池耗尽')
  })
})
