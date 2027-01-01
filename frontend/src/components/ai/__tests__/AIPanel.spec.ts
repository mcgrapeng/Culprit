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
    // 节点级提问现在也是流式（与 Pod 事实那条同一条纪律：证据由后端组装）。
    analyzeNodeStream: vi.fn(async () => {}),
    // The cluster snapshot endpoint still exists for the node-level AI
    // path (slice 3), but the panel no longer calls it: cluster-level
    // asking is gone.
    context: vi.fn(async () => ({
      cluster: 'demo-cluster', namespace: 'default', view: 'pods',
      total_pods: 287, running: 258, pending: 17, failed: 0, succeeded: 12,
      error_pods: 3, warning_pods: 9,
      warning_events: 25, nodes_ready: 3, nodes_total: 3,
      pods: [], unavailable: [],
      prompt: '# Cluster: demo-cluster',
    })),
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
  document.body.innerHTML = ''
})

function mountPanel() {
  return mount(AIPanel, {
    global: { stubs: { RouterLink: RouterLinkStub }, plugins: [i18n] },
    attachTo: document.body,
  })
}

/** The sheet is teleported to the body, so the DOM is queried there. */
/** analyze 模式的提交按钮。loading 时它被「停止」换掉 —— 找不到就是还在飞。 */
function analyzeButton(): HTMLButtonElement {
  const btn = Array.from(document.querySelectorAll('button'))
    .find((b) => b.textContent?.trim() === '分析')
  if (!btn) throw new Error('no analyze button in the DOM (still loading?)')
  return btn
}

/** 流式答案按帧合批，所以断言之前要等一帧。 */
function frame(): Promise<void> {
  return new Promise((resolve) => requestAnimationFrame(() => resolve()))
}

describe('AIPanel streaming', () => {
  it('does not let a previous session\'s stream write into a reopened panel', async () => {
    const store = useAiStore()
    // The stream hands over one piece, then waits for the gate. The test
    // opens the gate after the panel has been reopened, so the second
    // piece arrives while the panel belongs to a different question.
    let release!: () => void
    const gate = new Promise<void>((r) => { release = r })
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockImplementation(
      async (...args: unknown[]) => {
        const onDelta = args[7] as (t: string) => void
        onDelta('第一段')
        await gate
        onDelta('第二段')
      },
    )

    // The panel is mounted once and watches the request counter, so the
    // first open has to come after the mount.
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    const input = document.querySelector('#ai-analyze-question') as HTMLInputElement
    input.value = '哪个 Pod 在反复重启？'
    input.dispatchEvent(new Event('input'))
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    await frame()
    expect(document.body.textContent).toContain('第一段')

    // The reader closes the panel and asks something else. The old stream
    // is still running.
    store.close()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'c\nd' })
    await flushPromises()
    await frame()
    // 第一段 is now deliberately kept — closing the panel must not throw away
    // an answer the reader waited tens of seconds for (and paid for). What it
    // must NOT do is present it as a fresh answer: the panel says it is the
    // previous one.
    expect(document.body.textContent).toContain('第一段')
    expect(document.body.textContent).toContain('这是上一次提问的答案')

    // The tail of the OLD answer arrives now.
    release()
    await flushPromises()
    await frame()

    // It must not land in the new panel.
    expect(document.body.textContent).not.toContain('第二段')
  })

  it('drops the restored answer once the reader asks a new question', async () => {
    const store = useAiStore()
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockImplementation(
      async (...args: unknown[]) => {
        const onDelta = args[7] as (t: string) => void
        onDelta('旧答案')
      },
    )
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    const input = document.querySelector('#ai-analyze-question') as HTMLTextAreaElement
    input.value = '第一个问题'
    input.dispatchEvent(new Event('input'))
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    await frame()
    expect(document.body.textContent).toContain('旧答案')

    store.close()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'c\nd' })
    await flushPromises()
    await frame()
    expect(document.body.textContent).toContain('旧答案')

    // 「新问题」：上一条真的丢掉，标记也跟着消失。
    const fresh = [...document.querySelectorAll('button')].find((b) =>
      b.textContent?.trim() === '新问题',
    ) as HTMLButtonElement
    expect(fresh).toBeTruthy()
    fresh.click()
    await flushPromises()
    await frame()
    expect(document.body.textContent).not.toContain('旧答案')
    expect(document.body.textContent).not.toContain('这是上一次提问的答案')
  })
})

describe('AIPanel 提问框', () => {
  it('是多行输入框：回车换行，⌘/Ctrl+回车才提交', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()

    const box = document.querySelector('#ai-analyze-question') as HTMLTextAreaElement
    // It used to be a single-line Input, so a question with a clause in
    // it had to be crammed onto one line.
    expect(box.tagName).toBe('TEXTAREA')

    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockImplementation(
      async () => {},
    )
    box.value = '哪个 Pod 在反复重启？是同一个吗？'
    box.dispatchEvent(new Event('input'))
    await flushPromises()

    // Enter inserts a newline — it must not submit, and it must not be
    // swallowed either: a `.prevent` on a no-op handler used to block the
    // newline, so Enter did nothing at all while the hint promised a newline.
    const enter = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })
    box.dispatchEvent(enter)
    await flushPromises()
    expect(aiApi.analyzeStream).not.toHaveBeenCalled()
    expect(enter.defaultPrevented).toBe(false)

    // ⌘+Enter submits.
    box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', metaKey: true, bubbles: true }))
    await flushPromises()
    expect(aiApi.analyzeStream).toHaveBeenCalled()
  })

  it('面板不抓集群快照 —— 集群级提问已下线', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()

    // 集群级提问下线了：面板不再向 /ai/context 要一份集群快照。
    // 证据必须来自读者所在的那个 Pod —— 快照是「整个集群」，与问题无关。
    expect(aiApi.context).not.toHaveBeenCalled()
  })

  it('事件入口的证据直接用，不抓集群快照', async () => {
    const store = useAiStore()
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockImplementation(
      (...args: unknown[]) => {
        const onDelta = args[7] as (t: string) => void
        onDelta('ok')
        return Promise.resolve()
      },
    )
    mountPanel()
    store.openAnalyze({
      namespace: 'default', name: 'web-0', logContent: '',
      question: 'what happened?',
      context: 'RAW EVENTS',
      contextSummary: 'default/web-0 · 6 events',
      contextIsUserSupplied: true,
    })
    await flushPromises()

    // 两份上下文不能混：事件原文就是模型要看的全部。
    expect(aiApi.context).not.toHaveBeenCalled()
    expect(document.body.textContent).toContain('default/web-0 · 6 events')

    analyzeButton().click()
    await flushPromises()
    const call = (aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mock.calls[0]
    // 参数表：cluster, namespace, name, providerId, logLines, question, scope,
    // onDelta, signal, context, contextIsUserSupplied（0-based）。
    expect(call[9]).toBe('RAW EVENTS')
    expect(call[10]).toBe(true)
  })

  it('事件原文不进 log_lines —— 它是记录，不是输出行', async () => {
    // 事件记录带 reason/message/次数/时间。塞进 log_lines，模型会按日志的
    // 读法去读它，把 `Warning OOMKilled` 当成一行应用输出。
    const store = useAiStore()
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockResolvedValue(undefined)
    mountPanel()
    store.openAnalyze({
      namespace: 'default', name: 'web-0', logContent: '',
      context: 'RAW EVENTS', contextIsUserSupplied: true,
    })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    const call = (aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mock.calls[0]
    expect(call[4]).toEqual([])   // log_lines
    expect(call[9]).toBe('RAW EVENTS')  // context
  })

  it('事件入口的披露说「事件原文」，不说「集群概况」', async () => {
    // 08-P1-2：点「问 AI：这些事件」时披露写的是「问题和集群的概况」，
    // 实发的是事件 message 原文（可能带镜像名、内部对象名）——
    // 关于数据流向的假话。
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({
      namespace: 'default', name: 'web-0', logContent: '',
      question: 'what happened?',
      context: 'RAW EVENTS',
      contextSummary: 'default/web-0 · 6 events',
      contextIsUserSupplied: true,
    })
    await flushPromises()
    expect(document.body.textContent).toContain('事件原文')
    expect(document.body.textContent).not.toContain('集群的概况')
  })

  it('日志分析的披露说「日志片段」，两档文案各自名实相符', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    expect(document.body.textContent).toContain('日志片段')
    expect(document.body.textContent).not.toContain('事件原文')
  })

  it('没有证据时不能提交 —— 没有证据的提问只会让模型编', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: '' })
    await flushPromises()
    expect(analyzeButton().disabled).toBe(true)
  })
})

describe('AIPanel 日志片段', () => {
  it('范围声明随请求发出，读者与模型看到同一个范围', async () => {
    const store = useAiStore()
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockResolvedValue(undefined)
    mountPanel()
    store.openAnalyze({
      namespace: 'default', name: 'p', logContent: 'a\nb',
      scope: 'level>=error trace=9f2c',
    })
    await flushPromises()
    // 面板先把范围亮给读者。
    expect(document.body.textContent).toContain('level>=error trace=9f2c')
    analyzeButton().click()
    await flushPromises()
    const call = (aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mock.calls[0]
    expect(call[5]).toBeTypeOf('string') // question（默认或自定义）
    expect(call[6]).toBe('level>=error trace=9f2c') // scope
  })

  it('发出去的是最近 200 行，按时间正序', async () => {
    const store = useAiStore()
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockResolvedValue(undefined)
    mountPanel()
    // 调用方的约定：logContent 是时间正序（最早在前）。
    const lines = Array.from({ length: 300 }, (_, i) => `line-${i}`)
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: lines.join('\n') })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()

    // 面板取尾部 200 行 = 最近 200 行；prompt 告诉模型 most recent last，
    // 所以顺序也必须是正序 —— 这两件事都建立在同一个约定上。
    const sent = (aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>)
      .mock.calls[0][4] as string[]
    expect(sent).toHaveLength(200)
    expect(sent[0]).toBe('line-100')
    expect(sent[sent.length - 1]).toBe('line-299')
  })

  it('没权限读日志时说没权限，不说「最近 0 行」', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({
      namespace: 'default', name: 'p', logContent: '', logPermission: 'pods.logs',
    })
    await flushPromises()

    // 「最近 0 行」是关于这个 Pod 的一句假事实 —— 值班的人会据此去做别的检查。
    expect(document.body.textContent).toContain('集群拒绝了这次读取')
    expect(document.body.textContent).not.toContain('最近 0 行')
    expect(analyzeButton().disabled).toBe(true)
  })
})

describe('AIPanel 在飞的请求', () => {
  it('提问中重开面板，按钮不会永久禁用', async () => {
    const store = useAiStore()
    // 永远不 resolve：loading 停在 true。
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockImplementation(
      () => new Promise(() => {}),
    )
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    expect(document.body.textContent).toContain('停止')

    // 重开：旧 submit 的 finally 因 answerSeq 已变而跳过，loading 以前没人清，
    // 于是按钮永远点不了，只能刷新页面。
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    expect(analyzeButton().disabled).toBe(false)
  })

  it('「停止」掐掉请求，并且不报超时', async () => {
    const store = useAiStore()
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockImplementation(
      (...args: unknown[]) => new Promise((_resolve, reject) => {
        // 按类型找 signal，不按下标 —— 参数表每加一个字段，下标就变一次。
        const signal = args.find((a) => a instanceof AbortSignal) as AbortSignal
        signal.addEventListener('abort', () => {
          const e: any = new Error('canceled')
          e.name = 'CanceledError'
          e.code = 'ERR_CANCELED'
          reject(e)
        })
      }),
    )
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()

    const stop = Array.from(document.querySelectorAll('button'))
      .find((b) => b.textContent?.trim() === '停止')
    if (!stop) throw new Error('no stop button while loading')
    stop.click()
    await flushPromises()

    // 读者自己停的，不是模型超时。
    expect(document.body.textContent).not.toContain('超时')
    expect(analyzeButton().disabled).toBe(false)
  })

  it('按「停止」后说清答案只写到一半 —— 半截答案不能装作完整', async () => {
    // 原来这里什么都不说：`userStopped` 之后 `error` 是空的，于是屏幕上那半截
    // 答案和一段完整的答案长得一模一样。而它旁边的 `truncated`（流被代理掐断，
    // 同样只有一半）有琥珀色声明 —— 同一个「答案可能不全」的事实，一个说、
    // 一个不说。「不是故障」不等于「不用说」。
    const store = useAiStore()
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockImplementation(
      (...args: unknown[]) => {
        const onDelta = args[7] as (t: string) => void
        // 先写出一段，再挂在 signal 上等 —— 读者按停止时屏幕上已经有答案。
        onDelta('第一段')
        return new Promise((_resolve, reject) => {
          const signal = args.find((a) => a instanceof AbortSignal) as AbortSignal
          signal.addEventListener('abort', () => {
            const e: any = new Error('canceled')
            e.name = 'CanceledError'
            e.code = 'ERR_CANCELED'
            reject(e)
          })
        })
      },
    )
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    await frame()
    expect(document.body.textContent).toContain('第一段')
    // 流还在写的时候不能说 —— `loading` 为真时声明不能提前画出来。
    expect(document.body.textContent).not.toContain('已停止')

    const stop = Array.from(document.querySelectorAll('button'))
      .find((b) => b.textContent?.trim() === '停止')
    if (!stop) throw new Error('no stop button while loading')
    stop.click()
    await flushPromises()
    await frame()

    // 说了：答案只写到一半。
    expect(document.body.textContent).toContain('已停止')
    expect(document.body.textContent).toContain('只写到一半')
    // 但仍然不是故障：不报超时，也不出「重试」—— 他自己停的。
    expect(document.body.textContent).not.toContain('超时')
  })

  it('按「停止」时一个字都还没写出来，就不说「只写到一半」', async () => {
    // 指向一个不存在的东西：屏幕上本来是空的。
    const store = useAiStore()
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockImplementation(
      (...args: unknown[]) => new Promise((_resolve, reject) => {
        const signal = args.find((a) => a instanceof AbortSignal) as AbortSignal
        signal.addEventListener('abort', () => {
          const e: any = new Error('canceled')
          e.name = 'CanceledError'
          e.code = 'ERR_CANCELED'
          reject(e)
        })
      }),
    )
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()

    const stop = Array.from(document.querySelectorAll('button'))
      .find((b) => b.textContent?.trim() === '停止')
    if (!stop) throw new Error('no stop button while loading')
    stop.click()
    await flushPromises()
    await frame()

    expect(document.body.textContent).not.toContain('已停止')
  })

  it('再提一次问就清掉「已停止」—— 声明只属于那一次', async () => {
    const store = useAiStore()
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockImplementation(
      (...args: unknown[]) => {
        const onDelta = args[7] as (t: string) => void
        onDelta('半截')
        return new Promise((_resolve, reject) => {
          const signal = args.find((a) => a instanceof AbortSignal) as AbortSignal
          signal.addEventListener('abort', () => {
            const e: any = new Error('canceled')
            e.name = 'CanceledError'
            e.code = 'ERR_CANCELED'
            reject(e)
          })
        })
      },
    )
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    await frame()
    const stop = Array.from(document.querySelectorAll('button'))
      .find((b) => b.textContent?.trim() === '停止')
    if (!stop) throw new Error('no stop button while loading')
    stop.click()
    await flushPromises()
    await frame()
    expect(document.body.textContent).toContain('已停止')

    // 新的一问：`runRequest` 把 `userStopped` 清回去，声明跟着消失。
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockResolvedValue(undefined)
    analyzeButton().click()
    await flushPromises()
    await frame()
    expect(document.body.textContent).not.toContain('已停止')
  })

  // 分诊板的「问 AI」入口带着一个已经写好的问题进来 —— 读者不用自己打。
  // 预填必须赢过「还回上一条」，而上一条是他上一次问的。
  it('prefills the question, and the prefill wins over the previous exchange', async () => {
    const store = useAiStore()
    mountPanel()
    // 先有一条上一轮的问答。
    store.openAnalyze({
      namespace: 'default', name: 'p', logContent: 'a\nb', question: '上一轮的问题',
    })
    await flushPromises()
    const box = document.querySelector('#ai-analyze-question') as HTMLTextAreaElement
    expect(box.value).toBe('上一轮的问题')

    // 带着新问题重开。
    store.openAnalyze({
      namespace: 'default', name: 'p', logContent: 'a\nb', question: '3 个 Pod 频繁重启，为什么？',
    })
    await flushPromises()
    const next = document.querySelector('#ai-analyze-question') as HTMLTextAreaElement
    expect(next.value).toBe('3 个 Pod 频繁重启，为什么？')
    // 预填不是「还回来的上一条」，所以不能挂那条「依据可能已过时」的警告。
    expect(document.body.textContent).not.toContain('上一条')
  })

  // 预填只属于这一次打开 —— 下次打开，提问框不能留着一句别人的问题。
  it('does not carry the prefill into the next open', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({
      namespace: 'default', name: 'p', logContent: 'a\nb', question: '带着的问题',
    })
    await flushPromises()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    const box = document.querySelector('#ai-analyze-question') as HTMLTextAreaElement
    expect(box.value).toBe('')
  })
})

/**
 * 失败之后读者要能重试。
 *
 * 以前错误态只有一行字：ask 模式跑几十秒、花模型的钱，而他写好的问题还在
 * 框里 —— 没按钮他得自己重新按提交，或者更糟：以为问题出在提问上，去改写
 * 问题。
 */
describe('AIPanel retry', () => {
  /** All buttons whose text is exactly the retry label. */
  function retryButtons(): HTMLButtonElement[] {
    return Array.from(document.querySelectorAll('button'))
      .filter((b) => b.textContent?.trim() === '重试')
  }

  async function askAndFail(error: unknown) {
    const store = useAiStore()
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>)
      .mockRejectedValueOnce(error)
      .mockImplementationOnce(async (...args: unknown[]) => {
        const onDelta = args[7] as (t: string) => void
        onDelta('重试后的答案')
      })
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    const input = document.querySelector('#ai-analyze-question') as HTMLTextAreaElement
    input.value = '哪个 Pod 在反复重启？'
    input.dispatchEvent(new Event('input'))
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    await frame()
  }

  it('offers a retry after a timeout, and retrying reuses the question', async () => {
    await askAndFail({ code: 'ECONNABORTED' })

    expect(document.body.textContent).toContain('请求超时')
    expect(retryButtons().length).toBe(1)

    // The question the reader typed is still in the box — retry must not
    // make him type it again.
    const input = document.querySelector('#ai-analyze-question') as HTMLTextAreaElement
    expect(input.value).toBe('哪个 Pod 在反复重启？')

    retryButtons()[0]!.click()
    await flushPromises()
    await frame()

    // The error cleared and the second attempt's answer is on screen.
    expect(document.body.textContent).not.toContain('请求超时')
    expect(document.body.textContent).toContain('重试后的答案')
    // Two attempts were actually made.
    expect(vi.mocked(aiApi.analyzeStream).mock.calls.length).toBe(2)
  })

  it('keeps the part of a streamed answer that already arrived', async () => {
    // ask 是流式的：超时那一刻答案已经写出了一部分，而那部分是读者花了钱
    // 等来的。重试如果从头清空，就把它丢了。
    const store = useAiStore()
    let release!: () => void
    const gate = new Promise<void>((r) => { release = r })
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockImplementation(
      async (...args: unknown[]) => {
        const onDelta = args[7] as (t: string) => void
        onDelta('已经写出来的半截')
        await gate
        throw { code: 'ECONNABORTED' }
      },
    )
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    const input = document.querySelector('#ai-analyze-question') as HTMLTextAreaElement
    input.value = '问题'
    input.dispatchEvent(new Event('input'))
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    await frame()
    expect(document.body.textContent).toContain('已经写出来的半截')

    release()
    await flushPromises()
    await frame()

    // The failure is reported AND the partial answer survived.
    expect(document.body.textContent).toContain('请求超时')
    expect(document.body.textContent).toContain('已经写出来的半截')
  })

  it('does NOT offer a retry for a permission denial', async () => {
    // 重试不会授予权限 —— 这条规则已经守在日志面板、Pod 列表、事件页上，
    // 这个面板的权限拒绝以前是裸文字。
    await askAndFail({
      response: { status: 403, data: { detail: { code: 'forbidden', permission: 'ai.use', message: '没有权限' } } },
    })
    expect(retryButtons().length).toBe(0)
    // 拒绝来自集群，不是 Culprit 的某个权限码。
    expect(document.body.textContent).toContain('集群拒绝')
  })

  it('网络层失败说「连不上后端」，不亮浏览器引擎原文', async () => {
    // fetch 的网络层失败 reject TypeError，message 是 "Failed to fetch" ——
    // 中文界面里那既不像错误也不告诉读者查哪一层（08-P2-2）。
    //
    // 不用 askAndFail：它排队的「重试成功」实现若被前一个用例剩下，会排到
    // 本次的 reject 前面（once 队列是全局的）。自己 mockReset + 单发提交。
    const store = useAiStore()
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockReset()
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>)
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    const input = document.querySelector('#ai-analyze-question') as HTMLTextAreaElement
    input.value = '哪个 Pod 在反复重启？'
    input.dispatchEvent(new Event('input'))
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    expect(document.body.textContent).toContain('连不上后端')
    expect(document.body.textContent).not.toContain('Failed to fetch')
  })

  it('流被干净截断：说「可能不完整」，半截答案留在屏上', async () => {
    // 中间的代理掐断 SSE 是一个干净的 EOF —— 屏幕上看起来像完整的答案
    // （08-P2-1）。必须说出来；role=status 不是 alert：答案还在，这是对它
    // 的边界声明。
    const store = useAiStore()
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockReset()
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>)
      .mockImplementationOnce(async (...args: unknown[]) => {
        const onDelta = args[7] as (t: string) => void
        onDelta('这是写了一半的')
        const err = new Error('truncated')
        err.name = 'TruncatedStreamError'
        throw err
      })
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    const input = document.querySelector('#ai-analyze-question') as HTMLTextAreaElement
    input.value = '哪个 Pod 在反复重启？'
    input.dispatchEvent(new Event('input'))
    await flushPromises()
    analyzeButton().click()
    await flushPromises()

    expect(document.body.textContent).toContain('答案可能不完整')
    // 半截答案没被丢。
    expect(document.body.textContent).toContain('这是写了一半的')
    // 边界声明是 status，不是 alert。
    const notice = document.querySelector('[role="status"]')
    expect(notice?.textContent).toContain('可能不完整')
    // 重试照旧给（不是权限问题）。
    expect(document.body.textContent).toContain('重试')
  })
})

describe('AIPanel — 披露句里的模型名', () => {
  it('名字里已经带了模型名 → 不再说一遍', async () => {
    // 「本地 Ollama (qwen3:8b)」这种命名很常见（区分几个 provider 最快的
    // 办法），而披露句会读成「本地 Ollama (qwen3:8b) qwen3:8b」—— 同一个串
    // 说了两遍。
    ;(aiApi.listProviders as unknown as ReturnType<typeof vi.fn>).mockResolvedValue([
      { id: 1, name: '本地 Ollama (qwen3:8b)', provider: 'ollama', model: 'qwen3:8b', enabled: true },
    ])
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()

    const text = document.body.textContent ?? ''
    expect(text).toContain('本地 Ollama (qwen3:8b)')
    expect(text).not.toContain('qwen3:8b) qwen3:8b')
    // 出现的次数：名字里一次。
    expect(text.split('qwen3:8b').length - 1).toBe(1)
  })

  it('名字没提模型名 → 要说清楚是哪个模型', async () => {
    ;(aiApi.listProviders as unknown as ReturnType<typeof vi.fn>).mockResolvedValue([
      { id: 1, name: '远端那套', provider: 'openai', model: 'Qwen3.8-Flash-Next', enabled: true },
    ])
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()

    const text = document.body.textContent ?? ''
    expect(text).toContain('远端那套')
    expect(text).toContain('Qwen3.8-Flash-Next')
  })
})

describe('AIPanel 节点级提问', () => {
  /**
   * 打开面板，问一个节点的问题。
   *
   * **先挂载再打开。** 面板的 watcher 挂在 `requestId` 上 —— 在挂载之前
   * 就 `openNode()` 的话，那个变化没有任何观察者，预填的问题也就不会进
   * 提问框。
   */
  async function openNodePanel() {
    const store = useAiStore()
    const w = mountPanel()
    await flushPromises()
    store.openNode({
      kind: 'node',
      namespace: '',
      name: 'worker-07',
      question: '这个节点出了什么问题？',
      logContent: '',
      context: '# Cluster: demo\n## Nodes\n- worker-07\n  status: NotReady',
      contextIsUserSupplied: false,
      contextSummary: '3 个节点 · 2 就绪 · 1 未就绪',
    })
    await flushPromises()
    return { store, w }
  }

  it('标题说的是节点分析，不是日志分析', async () => {
    const { w } = await openNodePanel()
    expect(document.body.textContent).toContain('AI 节点分析')
    expect(document.body.textContent).not.toContain('AI 日志分析')
  })

  it('披露的是节点事实清单，不是日志片段', async () => {
    const { w } = await openNodePanel()
    const text = document.body.textContent || ''
    // 披露那一行的**开头**必须是节点事实。
    //
    // 只断言「含『节点的事实清单』」不够 —— 落到兜底那一档（sendsContextTo，
    // 「这会把这段内容发给」）时那句话不含它，但读者读到的仍然是一句没有
    // 说清发出去的是什么的话。而数据流向的披露**必须**说清。
    expect(text).toContain('这会把这个节点的事实清单')
    // **不能**说日志 —— 节点这条路根本没有日志发出去。
    expect(text).not.toContain('这会把 Pod 的日志片段发给')
    // 也不能落到兜底那一档。
    expect(text).not.toContain('这会把这段内容发给')
  })

  it('不显示日志摘录控件', async () => {
    const { w } = await openNodePanel()
    // 摘录档位（100/200/500）只对日志有意义。
    const text = document.body.textContent || ''
    expect(text).not.toContain('500')
  })

  it('提交时走节点那条路（流式），不走日志那条', async () => {
    await openNodePanel()
    ;(aiApi.analyzeNodeStream as unknown as ReturnType<typeof vi.fn>).mockImplementation(
      async (_c: string, _n: string, _id: number, _q: string, onDelta: (t: string) => void) => {
        onDelta('the node ran out of memory')
      },
    )
    const btn = analyzeButton()
    btn.click()
    await flushPromises()
    await frame()

    expect(aiApi.analyzeNodeStream).toHaveBeenCalled()
    // 日志那条路**不能**被调用 —— 它会把节点事实当日志发。
    expect(aiApi.analyzeStream).not.toHaveBeenCalled()
    const call = (aiApi.analyzeNodeStream as unknown as ReturnType<typeof vi.fn>).mock.calls[0]
    expect(call[1]).toBe('worker-07')
    expect(document.body.textContent).toContain('the node ran out of memory')
  })

  it('节点这条不发 log_lines，也没带前端拼的 context', async () => {
    await openNodePanel()
    ;(aiApi.analyzeNodeStream as unknown as ReturnType<typeof vi.fn>).mockImplementation(
      async () => {},
    )
    analyzeButton().click()
    await flushPromises()
    await frame()
    const call = (aiApi.analyzeNodeStream as unknown as ReturnType<typeof vi.fn>).mock.calls[0]
    // 签名里根本没有 log_lines / context —— 证据只由后端组装；最后一项是
    // 服务端取证（面板没开它，所以是 undefined：一个字节的日志都不读）。
    expect(call.length).toBe(12)
    expect(call[10]).toBeUndefined()
    expect(call[11]).toBe('')
  })

  it('节点没有命名空间：取证开关不渲染，填了命名空间才出现', async () => {
    // 节点不属于任何命名空间 —— 没有可推断的范围时，那枚开关**不能**渲染：
    // 一枚渲染了却发不出去的开关是在骗读者（他以为模型拿到了证据）。
    const { store } = await openNodePanel()
    expect(
      Array.from(document.querySelectorAll('button'))
        .some((b) => b.getAttribute('aria-controls') === 'ai-retrieval-fields'),
      '没有命名空间时不该渲染取证开关',
    ).toBe(false)

    // 打开「节点」这一路的命名空间输入框是不存在的 —— 开关本身要能渲染，
    // 而它渲染的前提就是有命名空间。所以节点这一路给的是**输入框**：读者自己
    // 说去哪个命名空间取。
    const nsInput = document.querySelector('#ai-retrieval-namespace')
    expect(nsInput, '节点这条路需要一个命名空间输入框').toBeTruthy()
    ;(nsInput as HTMLInputElement).value = 'prod'
    nsInput!.dispatchEvent(new Event('input', { bubbles: true }))
    await flushPromises()

    const toggle = Array.from(document.querySelectorAll('button'))
      .find((b) => b.getAttribute('aria-controls') === 'ai-retrieval-fields')
    expect(toggle, '填了命名空间之后开关就该出现').toBeTruthy()
  })
})

describe('AIPanel 两份证据的披露', () => {
  it('日志与非日志证据都在时，披露说「两份都发」', async () => {
    // 后端支持两份证据都在（`log_lines` + `context`）。
    //
    // 披露只说一种 = 关于数据流向的假话：读者以为只发了日志，事件原文
    // 也出去了。
    const store = useAiStore()
    mountPanel()
    await flushPromises()
    store.openAnalyze({
      namespace: 'default', name: 'web-1',
      logContent: 'line one\nline two',
      context: 'Warning OOMKilled',
      contextIsUserSupplied: true,
    })
    await flushPromises()

    const text = document.body.textContent || ''
    expect(text).toContain('这会把日志片段和这段内容一起发给')
    // **不能**只说其中一种。
    expect(text).not.toContain('这会把 Pod 的日志片段发给')
    expect(text).not.toContain('这会把这条 Pod 的事件原文')
  })
})

describe('AIPanel 提问框对着实际发出去的证据说话', () => {
  /** 提问框的 placeholder 与下面那行提示。 */
  function questionBox(): { placeholder: string; hint: string } {
    const input = document.querySelector('#ai-analyze-question') as HTMLInputElement
    if (!input) throw new Error('no question box in the DOM')
    const hint = Array.from(document.querySelectorAll('p'))
      .map((p) => p.textContent || '')
      .find((t) => t.startsWith('留空') || t.startsWith('Leave empty'))
    return { placeholder: input.placeholder, hint: hint || '' }
  }

  it('日志分析说的是「这些行」', async () => {
    const store = useAiStore()
    mountPanel()
    await flushPromises()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()

    const { placeholder, hint } = questionBox()
    expect(placeholder).toContain('日志')
    expect(hint).toContain('这些行')
  })

  it('节点分析说的是「这些事实」，不是「这些行」', async () => {
    // 节点的事实清单里没有「行」，也没有「trace」。提问框若还在讲日志，
    // 描述的是一个不存在的控件。
    const store = useAiStore()
    mountPanel()
    await flushPromises()
    store.openNode({
      kind: 'node', namespace: 'default', name: 'worker-1',
      logContent: '', context: '# Nodes: 1',
    })
    await flushPromises()

    const { placeholder, hint } = questionBox()
    expect(placeholder).toContain('节点')
    expect(hint).toContain('这些事实')
    expect(hint).not.toContain('这些行')
    expect(hint).not.toContain('trace')
  })

  it('事件分析说的是「这些事件」，不是「这些行」', async () => {
    // 事件原文不是日志行 —— 读者要问的是事件，不是行号。
    const store = useAiStore()
    mountPanel()
    await flushPromises()
    store.openAnalyze({
      namespace: 'default', name: 'p',
      logContent: '',
      context: 'Warning OOMKilled\nBack-off restarting failed container',
      contextIsUserSupplied: true,
    })
    await flushPromises()

    const { placeholder, hint } = questionBox()
    expect(placeholder).toContain('事件')
    expect(hint).toContain('这些事件')
    expect(hint).not.toContain('这些行')
    expect(hint).not.toContain('trace')
  })
})

describe('AIPanel 还原上一条答案的边界', () => {
  it('不同目标的答案不会被当作上一条还回来', async () => {
    const store = useAiStore()
    const streamMock = aiApi.analyzeStream as unknown as {
      mockImplementation: (fn: (...args: unknown[]) => Promise<void>) => void
    }
    streamMock.mockImplementation(async (...args: unknown[]) => {
      const onDelta = args[7] as (t: string) => void
      onDelta('p 的答案')
    })
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    await frame()
    expect(document.body.textContent).toContain('p 的答案')

    store.close()
    store.openAnalyze({ namespace: 'default', name: 'q', logContent: 'a\nb' })
    await flushPromises()
    await frame()
    expect(document.body.textContent).not.toContain('p 的答案')
    expect(document.body.textContent).not.toContain('这是上一次提问的答案')

    // 回到原目标，那条答案仍属于它。
    store.close()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    await frame()
    expect(document.body.textContent).toContain('p 的答案')
    expect(document.body.textContent).toContain('这是上一次提问的答案')
  })
})

/**
 * 超时的口径：流式只认**空闲**，非流式才认总时长。
 *
 * 原来面板对所有路径都从提交起算 90s。几百行的分析跑过 90s 是常态，而那时
 * 答案正在一个字一个字地写出来 —— 于是屏幕上出现「答案完整 + 底下挂着
 * 『请求超时，模型没有在时限内返回』+ 重试」（真实截图）：那句话关于这次
 * 请求是假的，而重试会再花一次钱。
 *
 * 首帧**之前**仍按总时长掐：那时一个字节都没有，后端卡在组装证据或读
 * provider 上，不该让读者无限等。
 */
describe('AIPanel 超时的口径', () => {
  /** 被 abort 时才失败的 in-flight 请求（与真实 fetch 一致）。 */
  function abortError(): Error {
    return Object.assign(new Error('aborted'), { name: 'AbortError' })
  }

  it('流式答案跑过总时长也不被掐', async () => {
    const store = useAiStore()
    let release!: () => void
    const gate = new Promise<void>((r) => { release = r })
    let aborted = false
    vi.mocked(aiApi.analyzeStream).mockReset()
    vi.mocked(aiApi.analyzeStream).mockImplementation(
      async (_c, _ns, _n, _id, _lines, _q, _s, onDelta, signal) => {
        onDelta('已经写出来的半截')
        await Promise.race([
          gate,
          new Promise<void>((_, reject) => {
            signal?.addEventListener('abort', () => { aborted = true; reject(abortError()) })
          }),
        ])
      },
    )
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    vi.useFakeTimers()
    try {
      analyzeButton().click()
      await vi.advanceTimersByTimeAsync(0)
      // 远超原来的 90s 总时长上限 —— 流一直在出字，所以不该被掐。
      await vi.advanceTimersByTimeAsync(200_000)
      expect(aborted, '流被总时长掐掉了').toBe(false)
      expect(document.body.textContent).not.toContain('请求超时')
    } finally {
      release()
      vi.useRealTimers()
    }
    await flushPromises()
    await frame()
    expect(document.body.textContent).toContain('已经写出来的半截')
    expect(document.body.textContent).not.toContain('请求超时')
  })

  it('节点这条是流式的：首帧一直没来仍按总时长掐', async () => {
    // 节点接入流式之后与其余流式路同一条口径：首帧之前按总时长掐（后端
    // 卡在组装节点事实上），首帧一到让位给空闲看门狗。
    const store = useAiStore()
    let aborted = false
    vi.mocked(aiApi.analyzeNodeStream).mockReset()
    vi.mocked(aiApi.analyzeNodeStream).mockImplementation(
      (_c, _n, _id, _q, _onDelta, signal) => new Promise<never>((_, reject) => {
        signal?.addEventListener('abort', () => { aborted = true; reject(abortError()) })
      }),
    )
    mountPanel()
    await flushPromises()
    store.openNode({
      kind: 'node', namespace: '', name: 'worker-07', question: '这个节点怎么了？',
      logContent: '', context: '# Nodes: 1', contextIsUserSupplied: false,
      contextSummary: '1 个节点',
    })
    await flushPromises()
    vi.useFakeTimers()
    try {
      analyzeButton().click()
      await vi.advanceTimersByTimeAsync(0)
      await vi.advanceTimersByTimeAsync(90_000)
      expect(aborted, '首帧一直没来时要按总时长掐').toBe(true)
    } finally {
      vi.useRealTimers()
    }
    await flushPromises()
    expect(document.body.textContent).toContain('请求超时')
  })

  it('流式首帧一直没来：按总时长掐（不是无限等）', async () => {
    // 首帧之前一个字节都没有 —— 后端卡在组装证据或读 provider 上。撤掉上限
    // 的话读者会对着一个永远转的面板。
    const store = useAiStore()
    let aborted = false
    vi.mocked(aiApi.analyzeStream).mockReset()
    vi.mocked(aiApi.analyzeStream).mockImplementation(
      (_c, _ns, _n, _id, _lines, _q, _s, _onDelta, signal) => new Promise<never>((_, reject) => {
        signal?.addEventListener('abort', () => { aborted = true; reject(abortError()) })
      }),
    )
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    vi.useFakeTimers()
    try {
      analyzeButton().click()
      await vi.advanceTimersByTimeAsync(0)
      await vi.advanceTimersByTimeAsync(89_000)
      expect(aborted, '首帧没来却没掐').toBe(false)
      await vi.advanceTimersByTimeAsync(2_000)
      expect(aborted, '首帧没来却没掐').toBe(true)
    } finally {
      vi.useRealTimers()
    }
    await flushPromises()
    expect(document.body.textContent).toContain('请求超时')
  })

  it('流停住（一个字节都不来）时说「可能不完整」，半截答案留在屏上', async () => {
    const store = useAiStore()
    vi.mocked(aiApi.analyzeStream).mockReset()
    vi.mocked(aiApi.analyzeStream).mockImplementation(
      async (_c, _ns, _n, _id, _lines, _q, _s, onDelta) => {
        onDelta('这是写了一半的')
        const err = new Error('no bytes for 90000ms')
        err.name = 'StalledStreamError'
        throw err
      },
    )
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    await frame()

    expect(document.body.textContent).toContain('模型停止返回数据')
    expect(document.body.textContent).toContain('这是写了一半的')
    // 边界声明是 status，不是 alert：答案还在屏上。
    const notice = document.querySelector('[role="status"]')
    expect(notice?.textContent).toContain('可能不完整')
    expect(document.body.textContent).toContain('重试')
  })
})

describe('AIPanel 上下文取样时刻（08-P3-3）', () => {
  it('带 context 的证据块显示读到的时刻，而不是让读者以为那是刚取的', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({
      namespace: 'default', name: 'web-0', logContent: '',
      context: 'RAW EVENTS',
      contextSummary: 'default/web-0 · 6 events',
      contextIsUserSupplied: true,
      contextTakenAt: '2026-12-25T08:00:00.000Z',
    })
    await flushPromises()
    const text = document.body.textContent || ''
    // 时刻在本地时区显示 —— 只断言前缀与格式，不锁死机器时区。
    expect(text).toContain('事实读于')
    expect(text).toMatch(/\d{2}:\d{2}:\d{2}/)
  })

  it('纯日志分析没有「事实读于」那一行', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    expect(document.body.textContent).not.toContain('事实读于')
  })
})


// ── 服务端取证：上一轮（`previous`）开关 ────────────────────────────────
//
// 重启过的容器根因在**上一轮**的输出里：当前实例只带「进程起来了」。
// 后端已支持 `AIRetrievalIn.previous`（PR #137），而此前界面没有开关 ——
// 读者不可达，等于没修。
//
// 默认关：请求与从前逐字不变。

describe('AIPanel 取证 —— 上一轮', () => {
  async function openRetrieval() {
    const store = useAiStore()
    const w = mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    // 打开「服务端取证」那个折叠区。
    const toggle = Array.from(document.querySelectorAll('button'))
      .find((b) => b.getAttribute('aria-expanded') !== null
        && b.textContent?.includes('服务端取证'))
    if (!toggle) throw new Error('no retrieval toggle in the DOM')
    toggle.click()
    await flushPromises()
    return { store, w }
  }

  it('默认不发 previous（请求与从前逐字不变）', async () => {
    const { w } = await openRetrieval()
    const input = document.querySelector('#ai-retrieval-previous') as HTMLInputElement | null
    expect(input, '界面上必须有这个开关').not.toBeNull()
    expect(input!.checked).toBe(false)
    w.unmount()
  })

  it('勾上后，请求里带 previous: true', async () => {
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockResolvedValue(undefined)
    const { w } = await openRetrieval()
    const input = document.querySelector('#ai-retrieval-previous') as HTMLInputElement
    input.checked = true
    input.dispatchEvent(new Event('change'))
    await flushPromises()

    analyzeButton().click()
    await flushPromises()

    const calls = (aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mock.calls
    expect(calls.length).toBeGreaterThan(0)
    const payload = JSON.stringify(calls[0])
    expect(payload).toContain('"previous":true')
    w.unmount()
  })

  it('开关带 hint，说明它取的是哪一轮', async () => {
    const { w } = await openRetrieval()
    const input = document.querySelector('#ai-retrieval-previous') as HTMLInputElement
    const describedBy = input.getAttribute('aria-describedby')
    const hint = describedBy ? document.getElementById(describedBy) : null
    expect(hint?.textContent ?? '', '必须说清这是崩溃前那一轮').toMatch(/上一|previous|崩溃/)
    w.unmount()
  })
})


// ── 读者显式选中的行不能被摘录档位切尾 ────────────────────────────────
//
// 「我就想问这几行」是最直接的分析范围 —— 读者框选 800 行是为了让模型看
// 从首次报错开始的那一段，而默认档位 200 只发最后 200 行：根因行在**客户端**
// 就被丢掉了，模型看到的是一串连锁症状的尾巴。
//
// 而 `effectiveScope` 还把 `selection=800` 改写成实发行数 `selection=200` ——
// 读者连「少了 600 行」都看不出来。
//
// 粘贴路径同理：对话框显示「2000 行」，面板默认只发最后 200 行，无任何提示。

describe('AIPanel —— 选中行不被摘录档位切尾', () => {
  function mountWithSelection(lineCount: number) {
    const store = useAiStore()
    const w = mountPanel()
    store.openAnalyze({
      namespace: 'default',
      name: 'p',
      logContent: Array.from({ length: lineCount }, (_, i) => `line-${i}`).join('\n'),
      scope: `selection=${lineCount} buffer=${lineCount}`,
      // 与 `PodDetailView.openAIAnalyzer` 一致：选中行时标记。
      explicitSelection: true,
    })
    return { store, w }
  }

  async function submitAndCapture(w: ReturnType<typeof mountPanel>) {
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockResolvedValue(undefined)
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    const call = (aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mock.calls[0]
    return { lines: call[4] as string[], scope: call[6] as string }
  }

  it('选中的 800 行全部发出去，不被 200 档位切尾', async () => {
    const { w } = mountWithSelection(800)
    const { lines } = await submitAndCapture(w)
    expect(lines.length, `选中 800 行必须全发，实际只发了 ${lines.length} 行`).toBe(800)
    expect(lines[0]).toBe('line-0')
    expect(lines[799]).toBe('line-799')
    w.unmount()
  })

  it('第一条选中行（首次报错）必须在发出去的片段里', async () => {
    const { w } = mountWithSelection(800)
    const { lines } = await submitAndCapture(w)
    expect(lines).toContain('line-0')
    w.unmount()
  })

  it('scope 不把 selection 改写成实发行数来掩盖丢弃', async () => {
    const { w } = mountWithSelection(800)
    const { scope } = await submitAndCapture(w)
    // 选中模式下不该出现 window=last —— 那句是「尾部窗口」，而读者要的是全选。
    expect(scope).not.toContain('window=last')
    w.unmount()
  })

  it('未选中（普通筛选）时照旧按档位切尾', async () => {
    const store = useAiStore()
    const w = mountPanel()
    store.openAnalyze({
      namespace: 'default',
      name: 'p',
      logContent: Array.from({ length: 800 }, (_, i) => `line-${i}`).join('\n'),
      scope: 'buffer=800',
    })
    const { lines } = await submitAndCapture(w)
    expect(lines.length).toBe(200)
    expect(lines[lines.length - 1]).toBe('line-799')
    w.unmount()
  })
})


// ── 校验失败（422）不该给「重试」 ──────────────────────────────────────
//
// 422 是请求本身被拒（payload 超了 DTO 上限），重发同样的载荷必然再 422。
// 而 `canRetry` 只看「有没有 error」，于是给了一个永远失败的按钮。
//
// 此前多轮追问必然撞上它：模型的 `max_tokens` 上限 8192 token 能产出远超
// DTO 8000 字符的回答，第一轮拿到详尽分析后，第二轮那条答案进 history 就被
// Pydantic 拒掉 —— 界面只显示一句英文校验片段，点「重试」每次原样重发。

describe('AIPanel —— 422 不给重试', () => {
  function mountWithTurn() {
    const store = useAiStore()
    const w = mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    return { store, w }
  }

  function reject422() {
    const err = Object.assign(new Error('Request failed'), {
      response: {
        status: 422,
        data: { detail: [{ loc: ['body', 'history', 0, 'answer'], msg: 'String should have at most 8000 characters', type: 'string_too_long' }] },
      },
      isAxiosError: true,
    })
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockRejectedValue(err)
  }

  it('422 时不显示「重试」按钮', async () => {
    const { w } = mountWithTurn()
    await flushPromises()
    reject422()
    analyzeButton().click()
    await flushPromises()

    const retry = Array.from(document.querySelectorAll('button'))
      .find((b) => b.textContent?.trim() === '重试')
    expect(retry, '422 重发同样的载荷必然再失败，不该给这个按钮').toBeUndefined()
    w.unmount()
  })

  it('422 时给出中文的可操作提示，而不是英文校验片段', async () => {
    const { w } = mountWithTurn()
    await flushPromises()
    reject422()
    analyzeButton().click()
    await flushPromises()

    const text = document.body.textContent || ''
    expect(text).not.toContain('String should have at most'), '英文校验片段不该直接亮给读者'
    w.unmount()
  })

  it('其它错误照旧给「重试」', async () => {
    const { w } = mountWithTurn()
    await flushPromises()
    const err = Object.assign(new Error('boom'), {
      response: { status: 500, data: { detail: { message: '服务端出错' } } },
      isAxiosError: true,
    })
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockRejectedValue(err)
    analyzeButton().click()
    await flushPromises()

    const retry = Array.from(document.querySelectorAll('button'))
      .find((b) => b.textContent?.trim() === '重试')
    expect(retry, '500 是瞬时故障，重试有意义').toBeDefined()
    w.unmount()
  })
})


// ── 取证条件：时间窗上界、容器、行数 ───────────────────────────────────
//
// 后端 `AIRetrievalIn` 全都支持（`until` / `container` / `tail_lines` 10–5000），
// 而面板写死 `until: ''` / `container: ''` / `tail_lines: 200`。于是「时间段」
// 这个维度只开放了**起点** —— 读者想查「10:00 到 11:00 之间」根本填不进去，
// 而 placeholder 写着 `24h`，他会以为模型看的是这 24 小时的错误日志，实际
// 每个 Pod 只拿到最近 200 行。

describe('AIPanel 取证 —— 时间窗上界 / 容器 / 行数', () => {
  async function openRetrievalPanel() {
    const store = useAiStore()
    const w = mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    const toggle = Array.from(document.querySelectorAll('button'))
      .find((b) => b.getAttribute('aria-expanded') !== null
        && b.textContent?.includes('服务端取证'))
    if (!toggle) throw new Error('no retrieval toggle')
    toggle.click()
    await flushPromises()
    return { store, w }
  }

  function setInput(id: string, value: string) {
    const el = document.querySelector(id) as HTMLInputElement | null
    if (!el) throw new Error(`missing ${id}`)
    el.value = value
    el.dispatchEvent(new Event('input'))
  }

  async function submitRetrieval() {
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockResolvedValue(undefined)
    analyzeButton().click()
    await flushPromises()
    const call = (aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mock.calls[0]
    return JSON.stringify(call)
  }

  it('until 有输入框，且进请求', async () => {
    const { w } = await openRetrievalPanel()
    setInput('#ai-retrieval-until', '2026-01-01T11:00:00Z')
    const payload = await submitRetrieval()
    expect(payload).toContain('"until":"2026-01-01T11:00:00Z"')
    w.unmount()
  })

  it('container 有输入框，且进请求', async () => {
    const { w } = await openRetrievalPanel()
    setInput('#ai-retrieval-container', 'app')
    const payload = await submitRetrieval()
    expect(payload).toContain('"container":"app"')
    w.unmount()
  })

  it('tail_lines 可以调，且进请求', async () => {
    const { w } = await openRetrievalPanel()
    setInput('#ai-retrieval-tail-lines', '1000')
    const payload = await submitRetrieval()
    expect(payload).toContain('"tail_lines":1000')
    w.unmount()
  })

  it('不填时三个字段仍按默认值走（行为不变）', async () => {
    const { w } = await openRetrievalPanel()
    const payload = await submitRetrieval()
    expect(payload).toContain('"tail_lines":200')
    w.unmount()
  })
})


// ── 失败语义：把一种失败说成另一种 ─────────────────────────────────────
//
// 三条都是「读者被引向错误的动作」：
//
// 1. provider 列表**加载失败**（后端 500 / 网关 502 / 断网）被显示成
//    「还没配置模型」—— 读者跑去 AI 设置页，看到模型明明配好了，回来还是
//    报错。而面板没有「重新加载」按钮，只能关掉重开赌下一次成功。
// 2. 缺权限（403）也显示「重试」—— 重试不会授予权限。而 `canRetry` 只判
//    `errorPermission` 有没有值，后端 403 的 `detail` 是**纯字符串**时
//    `permission` 解析成 null，于是又给了重试。
// 3. 首帧之前超时一律报「模型没有在时限内返回」—— 而开启服务端取证时，
//    首帧前真正在跑的是**读集群日志**，卡住的是 K8s，不是模型。读者会去查
//    模型 Key / 服务商。

describe('AIPanel —— provider 列表加载失败', () => {
  function openPanel() {
    const store = useAiStore()
    const w = mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    return { store, w }
  }

  it('后端 500 时不说「还没配置模型」', async () => {
    const err = Object.assign(new Error('boom'), {
      response: { status: 500, data: { detail: 'internal' } },
      isAxiosError: true,
    })
    ;(aiApi.listProviders as unknown as ReturnType<typeof vi.fn>).mockRejectedValue(err)
    const { w } = openPanel()
    await flushPromises()

    const text = document.body.textContent ?? ''
    expect(text).not.toContain('请先在「AI 设置」中配置并启用一个模型'), (
      '加载失败不是「没配置」—— 那是关于部署的一句假话'
    )
    w.unmount()
  })

  it('后端 500 时给出「重新加载」的动作', async () => {
    const err = Object.assign(new Error('boom'), {
      response: { status: 500, data: { detail: 'internal' } },
      isAxiosError: true,
    })
    ;(aiApi.listProviders as unknown as ReturnType<typeof vi.fn>).mockRejectedValue(err)
    const { w } = openPanel()
    await flushPromises()

    const reload = Array.from(document.querySelectorAll('button'))
      .find((b) => /重新加载|重试/.test(b.textContent ?? ''))
    expect(reload, '没有重新加载的动作，读者只能关掉面板重开').toBeDefined()
    w.unmount()
  })

  it('真的一个 provider 都没配时，照旧说「请先配置」', async () => {
    ;(aiApi.listProviders as unknown as ReturnType<typeof vi.fn>).mockResolvedValue([])
    const { w } = openPanel()
    await flushPromises()

    expect(document.body.textContent ?? '').toContain('请先在「AI 设置」中配置并启用一个模型')
    w.unmount()
  })

  it('重新加载能救回来', async () => {
    const err = Object.assign(new Error('boom'), {
      response: { status: 502, data: { detail: 'bad gateway' } },
      isAxiosError: true,
    })
    const spy = aiApi.listProviders as unknown as ReturnType<typeof vi.fn>
    spy.mockRejectedValue(err)
    const { w } = openPanel()
    await flushPromises()

    spy.mockResolvedValue([
      { id: 1, name: 'OpenAI', provider: 'openai', model: 'gpt-4o-mini', enabled: true },
    ])
    const reload = Array.from(document.querySelectorAll('button'))
      .find((b) => /重新加载|重试/.test(b.textContent ?? ''))
    reload!.click()
    await flushPromises()

    expect(document.body.textContent ?? '').not.toContain('请先在「AI 设置」中配置并启用一个模型')
    w.unmount()
  })
})

describe('AIPanel —— 缺权限不给重试', () => {
  it('403 的 detail 是纯字符串时也不给「重试」', async () => {
    const store = useAiStore()
    const w = mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()

    // `k8s_errors.py:51` 的 403 detail 是**纯字符串**「没有权限…」，
    // `readApiError` 因此解析出 `permission: null`。
    const err = Object.assign(new Error('forbidden'), {
      response: { status: 403, data: { detail: '没有权限读取日志' } },
      isAxiosError: true,
    })
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockRejectedValue(err)
    analyzeButton().click()
    await flushPromises()

    const retry = Array.from(document.querySelectorAll('button'))
      .find((b) => b.textContent?.trim() === '重试')
    expect(retry, '403 重试不会授予权限，不该给这个按钮').toBeUndefined()
    w.unmount()
  })

  it('403 的 detail 是对象时同样不给「重试」（既有行为不变）', async () => {
    const store = useAiStore()
    const w = mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()

    const err = Object.assign(new Error('forbidden'), {
      response: { status: 403, data: { detail: { code: 'x', permission: 'pods.logs', message: '没有权限' } } },
      isAxiosError: true,
    })
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockRejectedValue(err)
    analyzeButton().click()
    await flushPromises()

    const retry = Array.from(document.querySelectorAll('button'))
      .find((b) => b.textContent?.trim() === '重试')
    expect(retry).toBeUndefined()
    w.unmount()
  })

  it('500 照旧给「重试」', async () => {
    const store = useAiStore()
    const w = mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()

    const err = Object.assign(new Error('boom'), {
      response: { status: 500, data: { detail: 'internal' } },
      isAxiosError: true,
    })
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockRejectedValue(err)
    analyzeButton().click()
    await flushPromises()

    const retry = Array.from(document.querySelectorAll('button'))
      .find((b) => b.textContent?.trim() === '重试')
    expect(retry).toBeDefined()
    w.unmount()
  })
})

describe('AIPanel —— 首帧前超时不说「模型没返回」', () => {
  it('开着服务端取证时，超时说清卡住的可能是读集群', async () => {
    const store = useAiStore()
    const w = mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()

    // 打开「服务端取证」—— 首帧之前后端要先读全命名空间的 Pod 日志。
    const toggle = Array.from(document.querySelectorAll('button'))
      .find((b) => b.getAttribute('aria-expanded') !== null
        && b.textContent?.includes('服务端取证'))
    if (!toggle) throw new Error('no retrieval toggle')
    toggle.click()
    await flushPromises()

    // 模拟**首帧之前**超时：`armDeadline` 到点 abort，fetch 以 AbortError reject，
    // 于是走 `if (aborted)` 那一支（`userStopped` 为 false，所以会报超时）。
    //
    // 不能去 `signal.dispatchEvent(...)` —— 参数表里 signal 是第 9 项（0-based
    // 的 8），而第 7 项是 scope 字符串；拿错下标会抛 TypeError，走的是另一支，
    // 那条测试是假绿。
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockImplementation(
      async () => {
        const err = new Error('The operation was aborted')
        err.name = 'AbortError'
        throw err
      },
    )
    analyzeButton().click()
    await flushPromises()

    const text = document.body.textContent ?? ''
    expect(text).not.toContain('模型没有在时限内返回'), (
      '开着取证时首帧前卡住的是读集群日志，不是模型 —— 那句话把读者引向模型 Key'
    )
    w.unmount()
  })
})
