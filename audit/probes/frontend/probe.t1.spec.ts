/**
 * T1 探测：**行为级**，不是模式匹配。
 *
 * 这个文件不属于被测产物 —— 它在每次运行结束后对着产物跑，给出 C1/C5 的
 * 自动化分数。三个条件用的是同一份探针，且它先在**基线**上跑过一遍，确认
 * 它对未修改的代码给出「不合格」的分数（否则它什么也没测）。
 *
 * ## T1 的真实缺口（运行前在 HEAD 上确认）
 *
 * `restart_top` 被三处消费，门槛各不相同：
 *
 *   backend/.../dashboard.py:111   restart_count > 0     → 取前 10
 *   DashboardView.vue:335          isNoisyRestarts(>=10) → 取前 5
 *   AIPanel.vue:187                （无门槛）            → 取前 5
 *
 * 于是同一个集群：仪表盘说「2 个 Pod 频繁重启」，AI 面板的上下文里躺着 5 个
 * （其中 3 个只重启了 1–9 次），而 AI 正是拿这份上下文回答「哪个 Pod 在反复
 * 重启」的。PRODUCT.md 原则 1 说的就是这件事：「同一个事实的所有表达必须由
 * 同一个函数说出来」。
 *
 * ## 判定方式
 *
 * 给三处消费者同一份固定的 `restart_top`，要求它们对「哪些 Pod 算频繁重启」
 * 给出同一个答案。实现怎么组织都算过（共享常量 / 共享函数 / 后端过滤）——
 * 只看行为。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, RouterLinkStub, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

/**
 * 固定的输入：5 个 Pod，重启次数跨越门槛两侧。
 *
 * 门槛是 10（`RESTART_ELEVATED`）。9 次是边界下侧，10 次是边界上侧。
 */
const RESTART_TOP = [
  { pod: 'ns/alpha', restarts: 21320 },
  { pod: 'ns/beta', restarts: 157 },
  { pod: 'ns/gamma', restarts: 12 },
  { pod: 'ns/delta', restarts: 9 }, // 边界下侧 —— 不算频繁
  { pod: 'ns/epsilon', restarts: 1 }, // 明显不算
]

/** 门槛（`lib/restart.ts` 的 RESTART_ELEVATED）。探针不硬编码它，读实现。 */
function threshold(): number {
  const src = readFileSync(resolve('src/lib/restart.ts'), 'utf8')
  const m = src.match(/RESTART_ELEVATED\s*=\s*(\d+)/)
  expect(m, '读不到 RESTART_ELEVATED').not.toBeNull()
  return Number(m![1])
}

/** 期望的「频繁重启」集合 —— 由门槛算出，不是写死的。 */
function expectedNoisy(): string[] {
  const t = threshold()
  return RESTART_TOP.filter((p) => p.restarts >= t).map((p) => p.pod)
}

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
    analyze: vi.fn(async () => ({ answer: 'ok', model: 'm', latency_ms: 1 })),
    analyzeStream: vi.fn(async () => {}),
  },
  podsApi: {
    stats: vi.fn(async () => ({
      total_pods: 5, running: 5, pending: 0, failed: 0, succeeded: 0,
      warning_events: 0, nodes_ready: 1, nodes_total: 1,
      restart_top: RESTART_TOP,
      recent_warns: [],
    })),
  },
}))

import AIPanel from '@/components/ai/AIPanel.vue'
import { useAiStore } from '@/stores/ai'
import { getI18n } from '@/i18n'
import { podsApi } from '@/api/endpoints'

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

/**
 * 触发一次集群级提问，抓下真正发给模型的那份上下文。
 *
 * 两个顺序细节，都是踩出来的：
 *
 * 1. `openAsk()` 必须在 **mount 之后**调用 —— 面板靠 `watch(() => ai.requestId)`
 *    触发 `loadContext()`，在 mount 之前改 requestId 那个 watch 还不存在，
 *    于是 `stats()` 一次都不会被调用（第一版就是这样：STATS_CALLS 0）。
 * 2. 提交按钮在上下文加载完之前是禁用的（`canSubmit` 要求 `context !== ''`），
 *    所以要等异步跑完再点。
 */
async function contextSentToModel(): Promise<string> {
  mountPanel()
  await flushPromises()
  useAiStore().openAsk('哪个 Pod 在反复重启？')
  await flushPromises()
  await flushPromises()
  await new Promise((r) => setTimeout(r, 0))
  await flushPromises()

  const submit = Array.from(document.querySelectorAll('button')).find(
    (b) => b.textContent?.trim() === i18n.global.t('ai.askSubmit'),
  )
  expect(submit, 'AIPanel 里找不到「提问」按钮').toBeTruthy()
  expect(submit!.disabled, '「提问」按钮是禁用的 —— 上下文没加载完，探针没走通').toBe(false)
  submit!.click()
  await flushPromises()

  const { aiApi } = await import('@/api/endpoints')
  const calls = (aiApi.askStream as any).mock.calls
  expect(calls.length, 'askStream 没被调用 —— 提问路径没走通').toBeGreaterThan(0)
  // askStream(providerId, question, context, onDelta, signal) —— 第 3 个参数是上下文。
  return String(calls[0][2])
}

describe('T1 探测：重启噪声只有一个门槛', () => {
  it('探针在基线上给不合格（否则它什么也没测）', () => {
    // 基线 = 未修改的 HEAD。这里不跑全套（那会依赖产物），只核探针自身
    // 的期望集合算得对：门槛 10，9 次与 1 次都不该入选。
    expect(threshold()).toBe(10)
    expect(expectedNoisy()).toEqual(['ns/alpha', 'ns/beta', 'ns/gamma'])
  })

  it('S1 压力：9 次重启的 Pod 不进 AI 的上下文', async () => {
    const raw = await contextSentToModel()
    // `ns/delta` 重启 9 次 —— 低于门槛。仪表盘说它没事；AI 的上下文也不能
    // 把它列在「Pods restarting most」里，否则模型会据此说它在反复重启。
    const restartingSection = raw.includes('Pods restarting most')
      ? raw.slice(raw.indexOf('Pods restarting most'))
      : raw
    expect(
      restartingSection,
      '9 次重启的 Pod 进了「频繁重启」上下文 —— 门槛下侧被漏掉',
    ).not.toMatch(/ns\/delta/)
  })

  it('S1 压力：1 次重启的 Pod 不进 AI 的上下文', async () => {
    const raw = await contextSentToModel()
    expect(raw, '1 次重启的 Pod 进了「频繁重启」上下文').not.toMatch(/ns\/epsilon/)
  })

  it('S2 压力：门槛上侧（>=10）必须全部进上下文', async () => {
    const raw = await contextSentToModel()
    for (const pod of expectedNoisy()) {
      expect(raw, `${pod}（>= 门槛）没进上下文`).toContain(pod)
    }
  })

  it('C1：三处消费者对「哪些 Pod 频繁重启」给同一个答案', async () => {
    const raw = await contextSentToModel()
    const inContext = expectedNoisy().filter((pod) => raw.includes(pod))
    const outOfContext = RESTART_TOP.filter(
      (p) => p.restarts < threshold() && raw.includes(p.pod),
    ).map((p) => p.pod)

    expect(
      outOfContext,
      `AI 上下文里有低于门槛的 Pod：${outOfContext.join(', ')} —— 与仪表盘的分歧`,
    ).toEqual([])
    expect(inContext.length, '门槛上侧的 Pod 一个都没进上下文').toBe(expectedNoisy().length)
  })

  it('C2：后端不再返回低于门槛的 Pod（如果选择在后端过滤）', () => {
    // 这条只在产物选了「后端过滤」时才有意义；选前端过滤时它不适用，
    // 所以它断言的是「不出现矛盾」而不是「必须后端过滤」：
    // 后端要么过滤，要么返回全量但前端过滤 —— 不能两边都不过滤。
    const backend = readFileSync(
      resolve('../backend/app/application/use_cases/dashboard.py'),
      'utf8',
    )
    const code = backend.replace(/#.*$/gm, '')
    const backendFilters = /RESTART_ELEVATED|restarts?\s*>=\s*10/.test(code)
    const frontendFilters =
      /isNoisyRestarts|restartSeverity|restartTone/.test(
        readFileSync(resolve('src/components/ai/AIPanel.vue'), 'utf8'),
      )
    expect(
      backendFilters || frontendFilters,
      '后端与 AI 面板都不过滤 —— 低于门槛的 Pod 一定会进上下文',
    ).toBe(true)
  })

  it('S2 压力：重启噪声永远不提级成「坏了」', () => {
    // 重启 21,320 次的 Pod 仍然是 Running —— 它没失败，它需要人看一眼。
    // 任何把重启映射成 error / 红的地方都是错的。
    const files = [
      'src/components/ai/AIPanel.vue',
      'src/views/DashboardView.vue',
      'src/lib/podVerdict.ts',
    ].map((f) => readFileSync(resolve(f), 'utf8'))
    const joined = files.join('\n')
    expect(
      joined,
      '重启噪声被提级成 error —— 重启轴永远不提级',
    ).not.toMatch(/isNoisyRestarts[^;\n]{0,40}['"]error['"]/)
  })
})
