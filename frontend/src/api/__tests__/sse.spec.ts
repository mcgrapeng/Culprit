import { afterEach, describe, expect, it, vi } from 'vitest'
import { readSSE, StalledStreamError } from '../sse'

/**
 * 一次读都**不**返回的 body：模拟「连接还开着，但一个字节都不来了」。
 *
 * `readSSE` 提前退出时 `finally` 里会 `cancel()`，所以 `cancel` 必须存在 ——
 * 与真实的 fetch body 一致（否则它不是一条合法的流）。
 */
function silentResponse(): Response {
  const body = new ReadableStream<Uint8Array>({
    start() { /* 一帧都不发，也不 close */ },
  })
  return new Response(body, { headers: { 'content-type': 'text/event-stream' } })
}

/** 一条健康的长流：每 `gapMs` 发一帧，发完 close。 */
function pacedResponse(frames: string[], gapMs: number): Response {
  const encoder = new TextEncoder()
  let i = 0
  let stop = () => {}
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      const timer = setInterval(() => {
        if (i < frames.length) controller.enqueue(encoder.encode(frames[i++]))
        else { clearInterval(timer); controller.close() }
      }, gapMs)
      stop = () => clearInterval(timer)
    },
    cancel() { stop() },
  })
  return new Response(body, { headers: { 'content-type': 'text/event-stream' } })
}

afterEach(() => { vi.useRealTimers() })

function sseResponse(chunks: string[]): Response {
  const encoder = new TextEncoder()
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const c of chunks) controller.enqueue(encoder.encode(c))
      controller.close()
    },
  })
  return new Response(body, { headers: { 'content-type': 'text/event-stream' } })
}

describe('readSSE', () => {
  it('yields one frame per event', async () => {
    const resp = sseResponse([
      'event: delta\ndata: {"text":"hi"}\n\n',
      'event: delta\ndata: {"text":" there"}\n\n',
      'event: done\ndata: [DONE]\n\n',
    ])
    const frames = []
    for await (const f of readSSE(resp)) frames.push(f)
    expect(frames.map((f) => f.event)).toEqual(['delta', 'delta', 'done'])
    expect(frames[0]!.data).toBe('{"text":"hi"}')
  })

  it('handles CRLF frame endings', async () => {
    // sse-starlette terminates frames with CRLF.
    const resp = sseResponse(['event: delta\r\ndata: {"text":"a"}\r\n\r\n'])
    const frames = []
    for await (const f of readSSE(resp)) frames.push(f)
    expect(frames).toHaveLength(1)
    expect(frames[0]!.data).toBe('{"text":"a"}')
  })

  it('reassembles a frame split across chunk boundaries', async () => {
    const resp = sseResponse(['event: del', 'ta\ndata: {"text', '":"split"}\n\n'])
    const frames = []
    for await (const f of readSSE(resp)) frames.push(f)
    expect(frames).toHaveLength(1)
    expect(frames[0]!.event).toBe('delta')
    expect(frames[0]!.data).toBe('{"text":"split"}')
  })

  it('survives a CRLF split across a chunk boundary', async () => {
    const resp = sseResponse(['event: delta\r', '\ndata: {"text":"x"}\r', '\n\r\n'])
    const frames = []
    for await (const f of readSSE(resp)) frames.push(f)
    expect(frames).toHaveLength(1)
    expect(frames[0]!.data).toBe('{"text":"x"}')
  })

  it('ignores frames without data', async () => {
    const resp = sseResponse([': keepalive\n\n', 'event: done\ndata: [DONE]\n\n'])
    const frames = []
    for await (const f of readSSE(resp)) frames.push(f)
    expect(frames).toHaveLength(1)
    expect(frames[0]!.event).toBe('done')
  })
})

/**
 * 空闲看门狗（`idleMs`）。
 *
 * 一次几百行的分析跑几分钟是常态，而答案一直在往外写 —— 按总时长掐它，读
 * 者看到的是「答案完整 + 底下挂着超时」。看门狗只在**一个字节都不来**时响，
 * 所以一条健康的长流不管跑多久都不该被它掐掉。
 */
/** 把一条流跑到结束：每 `stepMs` 推进一次假时钟，直到它收场。 */
async function drive(
  run: Promise<void>, stepMs: number, maxMs = 500,
): Promise<void> {
  let settled = false
  void run.then(() => { settled = true }, () => { settled = true })
  for (let t = 0; t < maxMs && !settled; t += stepMs) {
    await vi.advanceTimersByTimeAsync(stepMs)
  }
  await run
}

describe('readSSE 空闲看门狗', () => {
  it('一个字节都不来时抛 StalledStreamError，而不是永远等下去', async () => {
    vi.useFakeTimers()
    const next = readSSE(silentResponse(), { idleMs: 25 }).next()
    // 断言先挂上再推进时钟：反之 reject 发生的那一刻没人接，会被当成
    // unhandled rejection（测试照样绿，但噪声会盖住真的问题）。
    const assertion = expect(next).rejects.toBeInstanceOf(StalledStreamError)
    await vi.advanceTimersByTimeAsync(30)
    await assertion
  })

  it('健康的长流不被掐：每帧都在重置计时', async () => {
    vi.useFakeTimers()
    // 每 10ms 一帧、idle 上限 25ms：单次间隔远小于上限，而整条流（50ms）
    // 远超它 —— 按总时长掐的话这里必然被掐。
    const resp = pacedResponse(
      [
        'event: delta\ndata: {"text":"a"}\n\n',
        ': ping - keepalive\n\n',
        'event: delta\ndata: {"text":"b"}\n\n',
        'event: done\ndata: [DONE]\n\n',
      ],
      10,
    )
    const events: string[] = []
    await drive(
      (async () => {
        for await (const f of readSSE(resp, { idleMs: 25 })) events.push(f.event)
      })(),
      10,
    )
    expect(events).toEqual(['delta', 'delta', 'done'])
  })

  it('只带注释的 keepalive 帧也算「有字节」', async () => {
    vi.useFakeTimers()
    // sse-starlette 每 15s 发一帧 `: ping - …`：模型在思考时它就是唯一的字节。
    // 它要是不能重置计时，一条慢但健康的流会被当成停住。
    const resp = pacedResponse(
      [': ping - keepalive\n\n', 'event: delta\ndata: {"text":"a"}\n\n', 'event: done\ndata: [DONE]\n\n'],
      10,
    )
    const events: string[] = []
    await drive(
      (async () => {
        for await (const f of readSSE(resp, { idleMs: 25 })) events.push(f.event)
      })(),
      10,
    )
    expect(events).toEqual(['delta', 'done'])
  })

  it('不给 idleMs 就是不设防（老行为不变）', async () => {
    const frames = readSSE(sseResponse(['event: done\ndata: [DONE]\n\n']))
    await expect(frames.next()).resolves.toMatchObject({ value: { event: 'done' } })
  })
})

/**
 * 产出看门狗（`progressMs`）。
 *
 * 只按字节计的 `idleMs` 有一个洞：sse-starlette 每 15s 的注释 ping 是字节，
 * 模型卡住时代理仍会转发它 —— `idleMs` 永远不响；而 AIPanel 收到首帧
 * `evidence` 之后又会撤掉 90s 总时限。读者只能看着「正在分析…」无限转圈。
 *
 * `progressMs` 只被**可消费的帧**重置，ping 不算。
 */
describe('readSSE 产出看门狗', () => {
  it('只发 keepalive ping、从不出真帧：在上限内抛 StalledStreamError', async () => {
    vi.useFakeTimers()
    // 每 10ms 一帧 ping（idleMs=25 会被它不断重置），progressMs=25 只认真帧。
    const resp = pacedResponse(
      [': ping - keepalive\n\n', ': ping - keepalive\n\n', ': ping - keepalive\n\n'],
      10,
    )
    const run = (async () => {
      for await (const _f of readSSE(resp, { idleMs: 25, progressMs: 25 })) { /* none */ }
    })()
    const assertion = expect(run).rejects.toBeInstanceOf(StalledStreamError)
    await vi.advanceTimersByTimeAsync(120)
    await assertion
  })

  it('健康的真帧流不被掐：每个 delta 都重置产出计时', async () => {
    vi.useFakeTimers()
    // 每 10ms 一帧真 delta，产出上限 25ms；整条流 50ms 远超上限。
    const resp = pacedResponse(
      [
        'event: delta\ndata: {"text":"a"}\n\n',
        ': ping - keepalive\n\n',
        'event: delta\ndata: {"text":"b"}\n\n',
        'event: done\ndata: [DONE]\n\n',
      ],
      10,
    )
    const events: string[] = []
    await drive(
      (async () => {
        for await (const f of readSSE(resp, { idleMs: 25, progressMs: 25 })) {
          events.push(f.event)
        }
      })(),
      10,
    )
    expect(events).toEqual(['delta', 'delta', 'done'])
  })

  it('推理期的空文本 delta 算进展（模型在想 ≠ 卡住）', async () => {
    vi.useFakeTimers()
    // 推理型模型在出第一个答案字之前只发空文本 delta 当进展信号。
    const resp = pacedResponse(
      [
        'event: delta\ndata: {"text":""}\n\n',
        'event: delta\ndata: {"text":""}\n\n',
        'event: delta\ndata: {"text":"answer"}\n\n',
        'event: done\ndata: [DONE]\n\n',
      ],
      10,
    )
    const events: string[] = []
    await drive(
      (async () => {
        for await (const f of readSSE(resp, { idleMs: 25, progressMs: 25 })) {
          events.push(f.event)
        }
      })(),
      10,
    )
    expect(events).toEqual(['delta', 'delta', 'delta', 'done'])
  })

  it('不给 progressMs 时注释 ping 仍能保活（旧语义不变）', async () => {
    vi.useFakeTimers()
    const resp = pacedResponse(
      [
        ': ping - keepalive\n\n',
        ': ping - keepalive\n\n',
        ': ping - keepalive\n\n',
        'event: done\ndata: [DONE]\n\n',
      ],
      10,
    )
    const events: string[] = []
    await drive(
      (async () => {
        for await (const f of readSSE(resp, { idleMs: 25 })) events.push(f.event)
      })(),
      10,
    )
    expect(events).toEqual(['done'])
  })
})
