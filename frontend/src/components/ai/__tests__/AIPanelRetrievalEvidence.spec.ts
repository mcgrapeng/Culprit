/**
 * 服务端取证的证据本身要对读者可见、并且可以引用。
 *
 * 三件事：
 * 1. 证据列表显示**模型看到的那一份**行（`retrieval_lines`）与读它的条件；
 * 2. 没开取证 / 旧后端不发时整块不出现 —— 不摆一个空壳；
 * 3. 点一行（或答案里的 `R{n}` 角标）发出引用；同一 Pod 走 `requestCite`，
 *    别的 Pod 带上目标 Pod 再路由。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, RouterLinkStub, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

const routerPush = vi.hoisted(() => vi.fn())

vi.mock('vue-router', async (orig) => {
  const actual = await orig<typeof import('vue-router')>()
  return {
    ...actual,
    useRoute: () => ({ name: 'dashboard', query: {}, params: {} }),
    useRouter: () => ({ push: routerPush }),
  }
})

vi.mock('@/stores/cluster', () => {
  const obj = { activeCluster: 'demo-cluster', activeNamespace: 'default' }
  return { useClusterStore: () => obj }
})

const evidenceFrame = vi.hoisted(() => ({
  value: {} as Record<string, unknown>,
}))

vi.mock('@/api/endpoints', () => ({
  aiApi: {
    listProviders: vi.fn(async () => [
      { id: 1, name: 'OpenAI', provider: 'openai', model: 'gpt-4o-mini', enabled: true },
    ]),
    analyze: vi.fn(),
    analyzeStream: vi.fn(async (...args: unknown[]) => {
      const onDelta = args[7] as ((text: string) => void) | undefined
      const onEvidence = args[11] as ((info: Record<string, unknown>) => void) | undefined
      onEvidence?.({
        redactedCount: 0, maskedLines: {}, denoisedCount: 0, collapsed: [],
        budgetDropped: 0, ...evidenceFrame.value,
      })
      onDelta?.('答案')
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

const LINES = [
  '2026-01-01T00:00:01Z [error] [web-2/app] boom from the cluster',
  '2026-01-01T00:00:02Z [info] [web-2/app] all good',
]

/** 与当前 Pod（web-1）同一归属的一行 —— 同 Pod 引用不路由。 */
const OWN_LINE = '2026-01-01T00:00:03Z [warn] [web-1/app] owned line'

beforeEach(() => {
  setActivePinia(createPinia())
  i18n.global.locale.value = 'zh-CN'
  vi.clearAllMocks()
  evidenceFrame.value = {}
  document.body.innerHTML = ''
})

async function ask() {
  const store = useAiStore()
  mount(AIPanel, {
    global: { stubs: { RouterLink: RouterLinkStub }, plugins: [i18n] },
    attachTo: document.body,
  })
  store.openAnalyze({ kind: 'pod', namespace: 'default', name: 'web-1', logContent: 'line-1' })
  await flushPromises()
  const btn = Array.from(document.querySelectorAll('button'))
    .find((b) => b.textContent?.trim() === '分析')
  if (!btn) throw new Error('no analyze button in the DOM')
  btn.click()
  await flushPromises()
  return store
}

function evidenceButtons(): HTMLButtonElement[] {
  const section = document.querySelector('section[aria-label="服务端取证的证据"]')
  if (!section) return []
  return Array.from(section.querySelectorAll('button')) as HTMLButtonElement[]
}

describe('AIPanel — 服务端取证的证据列表', () => {
  it('显示模型看到的那几行与读它的条件', async () => {
    evidenceFrame.value = {
      retrievalLines: LINES,
      retrievalQuery: 'level:err',
      retrievalNamespace: 'prod',
      retrievalSince: '2h',
      retrievalPodsRead: 2,
      retrievalPodsTotal: 3,
    }
    await ask()

    const section = document.querySelector('section[aria-label="服务端取证的证据"]')
    expect(section, '证据列表没有出现').toBeTruthy()
    expect(section!.textContent).toContain('boom from the cluster')
    expect(section!.textContent).toContain('all good')
    // 条件摘要：namespace / query / since / 两个 Pod 数都在。
    expect(section!.textContent).toContain('namespace=prod')
    expect(section!.textContent).toContain('query=level:err')
    expect(section!.textContent).toContain('since=2h')
    expect(section!.textContent).toContain('pods 2/3')
    // 行号是 R1 / R2（与浏览器片段的 L 坐标不是同一套）。
    expect(section!.textContent).toContain('R1')
    expect(section!.textContent).toContain('R2')
  })

  it('没开取证时不出现证据列表（不摆空壳）', async () => {
    evidenceFrame.value = { retrievalLines: [] }
    await ask()
    expect(document.querySelector('section[aria-label="服务端取证的证据"]')).toBeNull()
  })

  it('点证据里的一行 —— 同 Pod 时发出引用，带那行的原文', async () => {
    evidenceFrame.value = { retrievalLines: [OWN_LINE, ...LINES], retrievalNamespace: 'default' }
    const store = await ask()

    const btn = evidenceButtons()[0]
    expect(btn, '证据列表里没有可点的行').toBeTruthy()
    btn!.click()
    await flushPromises()

    expect(store.citeLine).toBe(OWN_LINE)
    expect(store.citeSeq).toBe(1)
    // 同 Pod：不路由，交给当前页的日志面板去定位。
    expect(routerPush).not.toHaveBeenCalled()
  })

  it('点另一 Pod 的证据行 —— 带上目标 Pod 并路由到那个 Pod', async () => {
    evidenceFrame.value = { retrievalLines: LINES, retrievalNamespace: 'default' }
    const store = await ask()

    evidenceButtons()[0]!.click()
    await flushPromises()

    // 目标 Pod 来自那行的归属前缀（web-2），带上它，旧页面才不会抢走引用。
    expect(store.citeTarget).toBe('default/web-2')
    expect(routerPush).toHaveBeenCalledWith({
      name: 'pod-detail',
      params: { namespace: 'default', name: 'web-2' },
    })
  })
})
