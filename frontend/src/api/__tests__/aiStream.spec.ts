/**
 * 流式终止帧：截断与正常结束必须分得清（08-P2-1）。
 *
 * 后端在每个 delta 循环收尾处发 `done` 帧（routes/ai.py）。中间的代理
 * （ingress / 网关读超时）掐断 SSE 时对客户端是一个「干净」的 EOF ——
 * 和正常结束一模一样，于是半截答案穿着完整的衣服出场。
 *
 * 这里守 endpoints 层的判定：见到 done 正常收场；干净结束但没见到 →
 * TruncatedStreamError；error 帧照旧按后端的那句话抛（不是截断）。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { aiApi } from '@/api/endpoints'
import { TruncatedStreamError } from '@/api/sse'

const enc = new TextEncoder()

/** 一个按序吐帧的假 fetch Response（happy-dom 没有 ReadableStream 全家桶）。 */
function sseResponse(frames: string[]) {
  let i = 0
  return {
    ok: true,
    status: 200,
    json: async () => ({}),
    body: {
      getReader: () => ({
        read: async () =>
          i < frames.length
            ? { done: false, value: enc.encode(frames[i++]) }
            : { done: true, value: undefined },
        releaseLock: () => {},
      }),
    },
  }
}

const DELTA = 'event: delta\ndata: {"text":"半截答案"}\n\n'
const DONE = 'event: done\ndata: [DONE]\n\n'
const ERR = 'event: error\ndata: {"detail":"模型调用失败"}\n\n'

function stubFetch(frames: string[]) {
  vi.stubGlobal('fetch', vi.fn(async () => sseResponse(frames) as unknown as Response))
}

describe('流式终止帧', () => {
  beforeEach(() => vi.restoreAllMocks())
  afterEach(() => vi.unstubAllGlobals())

  it('见到 done 正常收场', async () => {
    stubFetch([DELTA, DONE])
    const onDelta = vi.fn()
    await expect(
      aiApi.analyzeStream('c', 'ns', 'pod', 1, ['l1'], 'q', '', onDelta),
    ).resolves.toBeUndefined()
    expect(onDelta).toHaveBeenCalledWith('半截答案')
  })

  it('干净结束但没有 done —— 截断，抛 TruncatedStreamError', async () => {
    stubFetch([DELTA])
    const onDelta = vi.fn()
    const err = await aiApi
      .analyzeStream('c', 'ns', 'pod', 1, ['l1'], 'q', '', onDelta)
      .then(
        () => null,
        (e: unknown) => e as Error,
      )
    expect(err, '没抛 —— 截断被当成完整答案了').not.toBeNull()
    expect(err!.name).toBe('TruncatedStreamError')
    expect(err).toBeInstanceOf(TruncatedStreamError)
    // 已到的那半截不能丢。
    expect(onDelta).toHaveBeenCalledWith('半截答案')
  })

  it('error 帧按后端的那句话抛，不算截断', async () => {
    stubFetch([DELTA, ERR])
    const err = await aiApi
      .analyzeStream('c', 'ns', 'pod', 1, ['l1'], 'q', '', vi.fn())
      .then(
        () => null,
        (e: unknown) => e as Error,
      )
    expect(err!.message).toBe('模型调用失败')
    expect(err!.name).not.toBe('TruncatedStreamError')
  })

  it('带 context 的那次走同一套判定', async () => {
    stubFetch([DELTA])
    const err = await aiApi
      .analyzeStream('c', 'ns', 'pod', 1, [], 'q', '', vi.fn(), undefined, 'ctx', true)
      .then(() => null, (e: unknown) => e as Error)
    expect(err!.name).toBe('TruncatedStreamError')
  })
})

describe('usage 帧与 Pod 事实通路', () => {
  beforeEach(() => vi.restoreAllMocks())
  afterEach(() => vi.unstubAllGlobals())

  it('usage 帧把 token 数交给调用方，null 原样保留（没读到 ≠ 0）', async () => {
    stubFetch([
      DELTA,
      'event: usage\ndata: {"input_tokens":321,"output_tokens":null}\n\n',
      DONE,
    ])
    const onUsage = vi.fn()
    await aiApi.analyzeStream(
      'c', 'ns', 'pod', 1, ['l1'], 'q', '', vi.fn(),
      undefined, undefined, false, undefined, undefined, undefined, undefined, onUsage,
    )
    expect(onUsage).toHaveBeenCalledWith({ inputTokens: 321, outputTokens: null })
  })

  it('provider 不报（整帧缺席）：回调根本不被调用', async () => {
    stubFetch([DELTA, DONE])
    const onUsage = vi.fn()
    await aiApi.analyzeStream(
      'c', 'ns', 'pod', 1, ['l1'], 'q', '', vi.fn(),
      undefined, undefined, false, undefined, undefined, undefined, undefined, onUsage,
    )
    expect(onUsage).not.toHaveBeenCalled()
  })

  // `truncated` 帧与「没见到 done」是两种不同的截断，成因不同、给读者的话也
  // 不同：前者是 provider 在 max_tokens 处正常停下（连接完好，答案写完了但被
  // 砍短），后者是中间的代理把流掐断。这里守前者的判定。
  it('truncated 帧：答案在 max_tokens 处被截断，回调被调用且不抛', async () => {
    stubFetch([
      DELTA,
      'event: truncated\ndata: {"truncated":true,"reason":"max_tokens"}\n\n',
      DONE,
    ])
    const onTruncated = vi.fn()
    const onDelta = vi.fn()
    await aiApi.analyzeStream(
      'c', 'ns', 'pod', 1, ['l1'], 'q', '', onDelta,
      undefined, undefined, false, undefined, undefined, undefined, undefined, undefined,
      onTruncated,
    )
    expect(onTruncated).toHaveBeenCalledTimes(1)
    // 这不是故障：delta 照旧交付，done 照旧收场 —— 不能抛 TruncatedStreamError，
    // 否则「模型答完了但被砍短」会被显示成「连接断了」。
    expect(onDelta).toHaveBeenCalledWith('半截答案')
  })

  it('答案完整（没有 truncated 帧）：回调根本不被调用', async () => {
    stubFetch([DELTA, DONE])
    const onTruncated = vi.fn()
    await aiApi.analyzeStream(
      'c', 'ns', 'pod', 1, ['l1'], 'q', '', vi.fn(),
      undefined, undefined, false, undefined, undefined, undefined, undefined, undefined,
      onTruncated,
    )
    expect(onTruncated).not.toHaveBeenCalled()
  })

  it('Pod 事实通路同样认 truncated 帧', async () => {
    stubFetch([
      DELTA,
      'event: truncated\ndata: {"truncated":true,"reason":"max_tokens"}\n\n',
      DONE,
    ])
    const onTruncated = vi.fn()
    await aiApi.analyzePodStream(
      'c', 'prod', 'api-7', 1, '为什么一直在重启？', '', vi.fn(),
      undefined, undefined, undefined, undefined, onTruncated,
    )
    expect(onTruncated).toHaveBeenCalledTimes(1)
  })

  it('Pod 事实通路走 /ai/pods/.../stream，body 里一个字节的证据都不带', async () => {
    const fetchMock = vi.fn(async () => sseResponse([DELTA, DONE]) as unknown as Response)
    vi.stubGlobal('fetch', fetchMock)
    const onDelta = vi.fn()
    await aiApi.analyzePodStream(
      'c', 'prod', 'api-7', 1, '为什么一直在重启？', 'evidence=pod-facts', onDelta,
      undefined, undefined, [{ question: 'q', answer: 'a' }],
    )
    const [url, init] = fetchMock.mock.calls.at(-1) as unknown as [string, RequestInit]
    expect(url).toBe('/api/v1/ai/pods/prod/api-7/stream?context=c')
    const body = JSON.parse(init.body as string) as Record<string, unknown>
    expect(body).toEqual({
      provider_id: 1, question: '为什么一直在重启？', scope: 'evidence=pod-facts',
      history: [{ question: 'q', answer: 'a' }],
    })
    // 客户端伪造的文本一个字节都不能进提示词。
    expect('context' in body).toBe(false)
    expect('log_lines' in body).toBe(false)
    expect('target_kind' in body).toBe(false)
    expect(onDelta).toHaveBeenCalledWith('半截答案')
  })

  it('Pod 事实通路同样认 done 终止帧与 evidence 帧', async () => {
    stubFetch([
      'event: evidence\ndata: {"redacted_count":2,"masked_lines":{},"denoised_count":0,"collapsed":[],"budget_dropped":0}\n\n',
      DELTA,
    ])
    const onEvidence = vi.fn()
    const err = await aiApi.analyzePodStream(
      'c', 'ns', 'p', 1, 'q', '', vi.fn(), undefined, onEvidence,
    ).then(() => null, (e: unknown) => e as Error)
    expect(err!.name).toBe('TruncatedStreamError')
    // 事实清单**照样过遮蔽**（事件原文里可能有凭据）—— redacted_count 是真数。
    expect(onEvidence).toHaveBeenCalledWith(expect.objectContaining({ redactedCount: 2 }))
  })
})

describe('流式请求体的 target_kind', () => {
  beforeEach(() => vi.restoreAllMocks())
  afterEach(() => vi.unstubAllGlobals())

  it('工作负载目标把 target_kind 写进请求体', async () => {
    const fetchMock = vi.fn(async () => sseResponse([DELTA, DONE]) as unknown as Response)
    vi.stubGlobal('fetch', fetchMock)
    await aiApi.analyzeStream(
      'c', 'ns', 'web', 1, ['[web-1/app] boom'], 'q', 'lines=1/1', vi.fn(),
      undefined, undefined, false, undefined, 'Deployment',
    )
    const body = JSON.parse((fetchMock.mock.calls.at(-1) as unknown as [string, RequestInit])[1].body as string)
    expect(body.target_kind).toBe('Deployment')
    expect(body.log_lines).toEqual(['[web-1/app] boom'])
  })

  it('Pod 目标不写 target_kind 字段（undefined 进不了 JSON）', async () => {
    const fetchMock = vi.fn(async () => sseResponse([DELTA, DONE]) as unknown as Response)
    vi.stubGlobal('fetch', fetchMock)
    await aiApi.analyzeStream('c', 'ns', 'pod', 1, ['l1'], 'q', '', vi.fn())
    const body = JSON.parse((fetchMock.mock.calls.at(-1) as unknown as [string, RequestInit])[1].body as string)
    expect('target_kind' in body).toBe(false)
  })
})

describe('产出看门狗接线', () => {
  beforeEach(() => vi.restoreAllMocks())
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  /**
   * 只发注释 ping、永不出真帧的流：连接活着（idleMs 会被 ping 重置），
   * 但模型一点产出都没有。`consumeAnalyzeStream` 必须把 `progressMs`
   * 传下去，否则读者只会看到无限转圈。
   */
  it('只有 keepalive ping 没有真帧：90s 后抛 StalledStreamError', async () => {
    vi.useFakeTimers()
    const PING = ': ping - keepalive\n\n'
    const body = {
      getReader: () => {
        let cancelled = false
        let pending: ((r: { done: boolean; value?: Uint8Array }) => void) | null = null
        return {
          read: () =>
            new Promise<{ done: boolean; value?: Uint8Array }>((resolve) => {
              if (cancelled) { resolve({ done: true }); return }
              pending = resolve
              setTimeout(() => {
                if (cancelled) resolve({ done: true })
                else resolve({ done: false, value: enc.encode(PING) })
              }, 15_000)
            }),
          cancel: async () => {
            cancelled = true
            pending?.({ done: true })
          },
          releaseLock: () => {},
        }
      },
    }
    vi.stubGlobal('fetch', vi.fn(async () => ({
      ok: true, status: 200, json: async () => ({}), body,
    } as unknown as Response)))

    const run = aiApi
      .analyzeStream('c', 'ns', 'pod', 1, ['l1'], 'q', '', vi.fn())
      .then(() => null, (e: unknown) => e as Error)
    await vi.advanceTimersByTimeAsync(30_000)
    await vi.advanceTimersByTimeAsync(70_000)
    const err = await run
    expect(err, '只发 ping 的流没有在产出上限内判停').not.toBeNull()
    expect(err!.name).toBe('StalledStreamError')
  })
})
