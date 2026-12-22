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
