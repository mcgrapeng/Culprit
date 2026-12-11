/**
 * P1-4（2026-12-12 八维度审查 08-P1-1）：引用角标的坐标系是**已发送的那份片段**。
 *
 * 答案里的角标写的是「发给模型的第 N 行」。`logExcerpt` 是活的 computed ——
 * 改摘录档位（100/200/500）或刷新分析源都会改写它；角标若跟随活片段重算，
 * 提交时的「L2」会在读者拨一下档位后变成「L312」或消失。读者正要靠这个
 * 坐标去日志里核对，坐标必须钉死在提交那一刻。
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

vi.mock('@/api/endpoints', () => ({
  aiApi: {
    listProviders: vi.fn(async () => [
      { id: 1, name: 'OpenAI', provider: 'openai', model: 'gpt-4o-mini', enabled: true },
    ]),
    askStream: vi.fn(),
    analyze: vi.fn(),
    // 答案里带一段**整行**逐字引用 —— 触发客户端的行号索引。
    analyzeStream: vi.fn(async (...args: unknown[]) => {
      const onDelta = args[7] as ((text: string) => void) | undefined
      onDelta?.('根因是内存不足：`line-150 ERROR OOMKilled container web`')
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
import { useAiStore } from '@/stores/ai'
import { getI18n } from '@/i18n'

const i18n = getI18n()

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

function sizeButton(n: number): HTMLButtonElement {
  const btn = Array.from(document.querySelectorAll('button'))
    .find((b) => b.textContent?.trim() === String(n))
  if (!btn) throw new Error(`no ${n}-line option in the DOM`)
  return btn
}

describe('AIPanel — 引用角标钉死在提交那一刻的片段上', () => {
  // 300 行内容，引用的是 content[150]。缺省档 200 → 片段是 content[100..299]，
  // 引用落在片段第 51 行 → L51。拨到 500 后活片段变成 300 行，同一句引用会
  // 变成 L151 —— 角标不能跟着漂。
  const CONTENT = Array.from({ length: 300 }, (_, i) =>
    `line-${i} ${i === 150 ? 'ERROR OOMKilled container web' : 'plain'}`,
  ).join('\n')

  // L51 是 L151 的前缀 —— 用词尾边界断言，不然漂成 L151 时 toContain('L51')
  // 会假绿。
  const badge = (n: number) => new RegExp(`L${n}(?!\\d)`)

  it('改摘录档位不改变已显示角标的行号', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: CONTENT })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()

    expect(document.body.textContent).toMatch(badge(51))

    // 答案展示期间拨档位：活片段会变，但角标是快照的坐标，不能漂。
    sizeButton(500).click()
    await flushPromises()
    expect(document.body.textContent).toMatch(badge(51))
    expect(document.body.textContent).not.toMatch(badge(151))
  })

  it('再次提交后角标按新片段重新锚定', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: CONTENT })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    expect(document.body.textContent).toMatch(badge(51))

    // 拨到 500 后再提交：这次发出去的是 300 行，引用落在第 151 行 —— 新的
    // 坐标系。
    sizeButton(500).click()
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    expect(document.body.textContent).toMatch(badge(151))
    expect(document.body.textContent).not.toMatch(badge(51))
  })
})
