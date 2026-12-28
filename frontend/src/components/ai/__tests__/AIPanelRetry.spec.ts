/**
 * 重试**不能**把新答案接在半截旧答案后面。
 *
 * 以前的形状：`runRequest` 有意不清空 `result`（那段是读者花钱等来的，不能丢），
 * 而重试按钮直接调它 —— 于是屏幕上「旧半截 + 新完整」粘成一段。三件事同时错：
 *
 * 1. 读者读到的是一句模型从没说出来的话；
 * 2. 导出报告（`ai.setLastAnswer`）把这段带走；
 * 3. 角标坐标系已经换了（`sentExcerpt` 重拍），旧半截里的行号指向错行。
 *
 * 现在的形状：旧段离开当前答案、摆进「未完成的尝试」那一块（**不给角标**），
 * 新答案从零开始；导出只认当前这一段。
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
    analyzeStream: vi.fn(),
  },
}))

import AIPanel from '@/components/ai/AIPanel.vue'
import { useAiStore } from '@/stores/ai'
import { getI18n } from '@/i18n'
import { aiApi } from '@/api/endpoints'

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

function retryButton(): HTMLButtonElement | undefined {
  return Array.from(document.querySelectorAll('button'))
    .find((b) => b.textContent?.trim() === '重试') as HTMLButtonElement | undefined
}

/** 流式 delta 按帧合批 —— 断言之前先等一帧。 */
// 与其它 AIPanel 用例同一写法：流式 delta 按帧合批，断言前等一帧。
// 不用 Promise.withResolvers —— tsconfig 的 lib 是 ES2022，它不在类型里。
function frame(): Promise<void> {
  return new Promise((resolve) => requestAnimationFrame(() => resolve()))
}

describe('AIPanel — 重试不粘连半截旧答案', () => {
  it('旧半截离开当前答案，新答案从零开始；导出不带旧半截', async () => {
    const store = useAiStore()
    let fail!: () => void
    const gate = new Promise<void>((_r, reject) => { fail = () => reject(new Error('boom')) })
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>)
      // 第一次：写出半截，然后失败。
      .mockImplementationOnce(async (...args: unknown[]) => {
        const onDelta = args[7] as (t: string) => void
        onDelta('已经写出来的半截：L1 指向 ')
        await gate
      })
      // 第二次（重试）：一份完整的新答案，开头与旧半截不同。
      .mockImplementationOnce(async (...args: unknown[]) => {
        const onDelta = args[7] as (t: string) => void
        onDelta('重试后的完整答案')
      })

    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    const input = document.querySelector('#ai-analyze-question') as HTMLTextAreaElement
    input.value = '为什么重启？'
    input.dispatchEvent(new Event('input'))
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    await frame()
    expect(document.body.textContent).toContain('已经写出来的半截')
    expect(store.lastAnswer).toContain('已经写出来的半截')

    fail()
    await flushPromises()
    await frame()
    expect(document.body.textContent).toContain('重试')

    retryButton()!.click()
    await flushPromises()
    await frame()

    // 新答案不是「旧半截 + 新完整」：那一段从没被模型说过。
    expect(store.lastAnswer).toBe('重试后的完整答案')
    expect(store.lastAnswer).not.toContain('已经写出来的半截')
    // 旧半截没丢：它摆在自己的块里，标明是未完成的尝试。
    expect(document.body.textContent).toContain('第 1 次未完成的尝试')
    expect(document.body.textContent).toContain('已经写出来的半截')
    // 而且它在折叠的 details 里，不在当前答案那一块。
    const attemptBlock = document.querySelector('section[aria-label="之前未完成的尝试"]')
    expect(attemptBlock).toBeTruthy()
    expect(attemptBlock!.textContent).toContain('已经写出来的半截')
    // 当前答案那块（aria-live）里没有旧半截。
    const live = document.querySelector('[aria-live="polite"]')
    expect(live?.textContent).toBe('重试后的完整答案')
  })

  it('旧半截不给角标：坐标系已经换了，指向错行的证据比没有更糟', async () => {
    const store = useAiStore()
    const QUOTED = '2026-01-01T00:00:01Z [error] [app] OOMKilled'
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>)
      .mockImplementationOnce(async (...args: unknown[]) => {
        const onDelta = args[7] as (t: string) => void
        onDelta(`半截引用：\`${QUOTED}\``)
        throw new Error('boom')
      })
      .mockImplementationOnce(async (...args: unknown[]) => {
        const onDelta = args[7] as (t: string) => void
        onDelta(`新答案引用：\`${QUOTED}\``)
      })

    mountPanel()
    // 发出去的片段里**有**这一行 —— 角标坐标系里它存在。
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: QUOTED })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    await frame()
    expect(document.body.textContent).toContain('重试')

    retryButton()!.click()
    await flushPromises()
    await frame()

    // 当前答案里的引用有角标（L1）。
    const live = document.querySelector('[aria-live="polite"]')
    expect(live?.textContent).toContain('L1')
    // 旧半截那段**没有**角标：它的行号属于它自己那一次发出去的片段。
    const attemptBlock = document.querySelector('section[aria-label="之前未完成的尝试"]')
    expect(attemptBlock!.textContent).not.toContain('L1')
  })

  it('两次重试各自留一段，不无限堆（上限 3 段）', async () => {
    const store = useAiStore()
    const mock = aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>
    mock.mockReset()
    for (let i = 1; i <= 5; i++) {
      mock.mockImplementationOnce(async (...args: unknown[]) => {
        const onDelta = args[7] as (t: string) => void
        onDelta(`第 ${i} 次的半截`)
        throw new Error('boom')
      })
    }
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a' })
    await flushPromises()

    analyzeButton().click()
    await flushPromises()
    await frame()
    for (let i = 1; i <= 4; i++) {
      retryButton()!.click()
      await flushPromises()
      await frame()
    }

    const block = document.querySelector('section[aria-label="之前未完成的尝试"]')
    // 屏上最多 3 段：更早的折叠起来不给，面板不该变成半截答案的垃圾场。
    expect(block!.querySelectorAll('details')).toHaveLength(3)
    expect(block!.textContent).not.toContain('第 1 次的半截')
    expect(block!.textContent).toContain('第 2 次的半截')
    expect(block!.textContent).toContain('第 4 次的半截')
    // 序号是那一次未完成尝试的真实序号：滑窗裁掉最老的之后，剩下的不该
    // 从「第 1 次」重新编号（否则「第 2 次」的标签会出现在第 3 次上）。
    expect(block!.textContent).toContain('第 4 次未完成的尝试')
    expect(block!.textContent).not.toContain('第 1 次未完成的尝试')
  })
})
