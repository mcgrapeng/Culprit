/**
 * Read a Server-Sent Events stream off a fetch response.
 *
 * The browser's `EventSource` is GET-only, and these requests carry a body
 * (the provider id, the question, the context snapshot), so the stream has
 * to be read by hand off `fetch`'s response body.
 *
 * sse-starlette terminates frames with CRLF; the split is done on `\n\n`
 * after normalising, so a chunk boundary that lands between the CR and the
 * LF does not break a frame — the CR stays in the buffer until its LF
 * arrives.
 */
export interface SSEFrame {
  event: string
  data: string
}

/**
 * 流被干净地截断：响应正常结束了，但没有等到 `done` 帧。
 *
 * 中间的代理（ingress / 网关的读超时）掐断 SSE 时往往是一个「干净」的 EOF
 * —— 客户端看到的和正常结束一模一样。后端在每个 delta 循环收尾处发
 * `done` 帧（routes/ai.py 的 `yield {"event": "done"}`），所以「结束了但
 * 没有 done」= 答案可能写了一半（08-P2-1）。
 *
 * 用 `name` 而不是 instanceof 识别：错误会跨模块边界（甚至跨 realm）传递，
 * 而 name 比对在哪里都成立。
 */
export class TruncatedStreamError extends Error {
  override name = 'TruncatedStreamError'
}

/**
 * 连接还开着，但**一个字节都不来了**。
 *
 * 与 `TruncatedStreamError` 是两件事：那是「结束了但没等到 done」（被干净地
 * 掐断），这是「既没结束也没有任何字节」。中间的代理把连接挂住、或上游卡死
 * 之后既不发东西也不关连接时，`reader.read()` 会一直等下去 —— 读者看到的是
 * 一个永远转的面板。
 *
 * 同样用 `name` 识别。
 */
export class StalledStreamError extends Error {
  override name = 'StalledStreamError'
  constructor(idleMs: number) {
    super(`no bytes for ${idleMs}ms`)
  }
}

export interface ReadSSEOptions {
  /**
   * 空闲上限（毫秒）：两次读之间一个字节都不来的时长。
   *
   * 给了它就等于装一只看门狗：每次读到**任何**字节都重新计时 —— 包括只带
   * 注释的 keepalive ping（sse-starlette 每 15s 一帧），所以一条健康的长流
   * 永远不会被掐，只有真的停住不动才会。不给 = 不设防。
   */
  idleMs?: number
}

/**
 * 读一个 chunk，带可选的空闲上限。
 *
 * 到点不是 reject 一个竞争用的 promise，而是**取消流**：规范保证取消会让
 * pending 的 `read()` 以 `done` 结算，于是下面那个 await 立刻返回，再由
 * `stalled` 把它变成 `StalledStreamError`。少一个 promise，也没有「race 输掉
 * 的那个 read 之后才 reject」这种要照看的地方。
 *
 * 取消本身失败（body 已经出错）时 pending 的 read 会以**那个**错误 reject ——
 * 但看门狗已经响过了，所以那也是「停住」，同样报 `StalledStreamError`。
 */
async function readChunk(
  reader: ReadableStreamDefaultReader<Uint8Array>, idleMs?: number,
): Promise<ReadableStreamReadResult<Uint8Array>> {
  if (idleMs === undefined) return reader.read()
  let stalled = false
  const timer = setTimeout(() => {
    stalled = true
    try { void reader.cancel().catch(() => {}) } catch { /* 假 reader 没有 cancel */ }
  }, idleMs)
  try {
    let result: ReadableStreamReadResult<Uint8Array>
    try {
      result = await reader.read()
    } catch (e) {
      if (!stalled) throw e
      result = { done: true, value: undefined }
    }
    if (stalled) throw new StalledStreamError(idleMs)
    return result
  } finally {
    clearTimeout(timer)
  }
}

function parseFrame(raw: string): SSEFrame | null {
  let event = 'message'
  const data: string[] = []
  for (const line of raw.split('\n')) {
    if (line.startsWith('event:')) event = line.slice(6).trim()
    else if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''))
  }
  if (!data.length) return null
  return { event, data: data.join('\n') }
}

export async function* readSSE(
  response: Response, options: ReadSSEOptions = {},
): AsyncGenerator<SSEFrame> {
  const reader = response.body?.getReader()
  if (!reader) return
  const decoder = new TextDecoder()
  let buf = ''
  try {
    while (true) {
      const { done, value } = await readChunk(reader, options.idleMs)
      if (done) break
      buf += decoder.decode(value, { stream: true })
      buf = buf.replace(/\r\n/g, '\n')
      let idx: number
      while ((idx = buf.indexOf('\n\n')) !== -1) {
        const frame = buf.slice(0, idx)
        buf = buf.slice(idx + 2)
        const parsed = parseFrame(frame)
        if (parsed) yield parsed
      }
    }
  } finally {
    // 消费方提前退出（抛错 / break）时把 body 取消掉：只 `releaseLock` 不会
    // 结束请求，上游会继续跑到它自己超时。测试里的假 reader 没有 `cancel`，
    // 也没有真的 body 可取消 —— 两种都只是失败，不是错。
    try { await reader.cancel() } catch { /* body 已经结束 */ }
    reader.releaseLock()
  }
}
