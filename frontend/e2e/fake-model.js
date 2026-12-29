/**
 * A stand-in model server: a real HTTP server on a real socket speaking the
 * OpenAI chat-completions wire format, which LiteLLM talks to over real TCP.
 *
 * Why it exists
 * -------------
 * The AI panel is where the product promises something it cannot fake: "this
 * sends your question and a summary of the cluster to <model>". A disclosure
 * that is never rendered (because no provider is configured) proves nothing,
 * and an answer that comes from a `page.route()` mock proves nothing about
 * the request that carried it.
 *
 * So the e2e stack gets a model server, and the AI provider in the e2e
 * database points at it. Then the disclosure can be read for real, and the
 * request that reaches the model can be inspected — including whether the
 * cluster content actually went out.
 *
 *   node fake-model.js <port>
 *
 * The answer is deterministic and says which cluster's context arrived, so a
 * spec can assert that the request carried what it was supposed to carry.
 */
import http from 'node:http'

const port = Number(process.argv[2] ?? 0)
if (!port) {
  console.error('usage: node fake-model.js <port>')
  process.exit(2)
}

/**
 * The stream's pace and chunk size.
 *
 * **Why they're configurable.** The AI panel renders the answer as the model
 * writes it — that is the point of streaming it (a cluster question takes
 * tens of seconds, and a spinner for that long looks like a hang). But
 * "the answer grows while the request is in flight" is only observable if
 * the stream lasts long enough to watch.
 *
 * At the default pace the whole answer arrives in ~100ms, which no poll can
 * catch. So the e2e stack slows it down: the frames are still real SSE
 * frames over a real socket, they just arrive far enough apart that a
 * reader (or a test) can see the answer being written.
 */
const STREAM_DELAY_MS = Number(process.env.FAKE_MODEL_STREAM_DELAY_MS || 15)
const STREAM_CHUNK_SIZE = Number(process.env.FAKE_MODEL_CHUNK_SIZE || 24)

/** Every request that arrived, so a spec can look at what was sent. */
const received = []

function send(res, code, payload, contentType = 'application/json') {
  const body = typeof payload === 'string' ? payload : JSON.stringify(payload)
  res.writeHead(code, {
    'Content-Type': contentType,
    'Content-Length': Buffer.byteLength(body),
  })
  res.end(body)
}

/** Read the whole request body (POST with a JSON payload). */
function readBody(req) {
  return new Promise((resolve) => {
    const chunks = []
    req.on('data', (c) => chunks.push(c))
    req.on('end', () => resolve(Buffer.concat(chunks).toString('utf-8')))
  })
}

/**
 * The answer.
 *
 * It quotes back a piece of the context it was given, so a spec can assert
 * that the cluster snapshot really travelled — not that a canned string came
 * back.
 */
function answerFor(messages) {
  const user = messages.find((m) => m.role === 'user')
  const content = (user?.content ?? '').toString()
  const m = content.match(/# Cluster context\s*\n([\s\S]*)/)
  const context = m ? m[1].trim() : ''
  const q = (content.match(/# Question\s*\n([\s\S]*?)(?:\n#|$)/) || [])[1] || ''
  // The server-side retrieval section, echoed back so a spec can see it in
  // the rendered answer — the panel shows what the model said.
  const r = content.match(/# Retrieved evidence\s*\n([\s\S]*?)(?:\n## Retrieved logs\n|$)/)
  const retrieval = r ? r[1].trim() : ''
  return (
    `Fake model answer.\n` +
    `question: ${q.trim()}\n` +
    `context-seen: ${context.slice(0, 200)}\n` +
    `context-length: ${context.length}\n` +
    `retrieval-seen: ${retrieval.slice(0, 400)}\n` +
    `retrieval-length: ${retrieval.length}`
  )
}

const server = http.createServer(async (req, res) => {
  const path = (req.url ?? '').split('?')[0]
  const body = await readBody(req)
  let parsed = {}
  try {
    parsed = JSON.parse(body || '{}')
  } catch {
    parsed = {}
  }
  received.push({ path, auth: req.headers.authorization ?? null, body })

  // LiteLLM asks /models sometimes; answering keeps the client happy.
  if (path.endsWith('/models')) {
    return send(res, 200, {
      object: 'list',
      data: [{ id: 'fake-model', object: 'model', owned_by: 'fake' }],
    })
  }

  // What actually arrived — so a spec can assert on the **request that was
  // really sent**, not on what the browser believes it sent.
  //
  // This is the only way to check the retrieval path end to end: the point
  // of server-side retrieval is that the *backend* fetches the evidence, so
  // the evidence has to be visible in the payload that reached the model.
  if (path.endsWith('/received')) {
    return send(res, 200, { received })
  }

  if (!path.endsWith('/chat/completions')) {
    return send(res, 404, { error: { message: `no such path ${req.url}` } })
  }

  const messages = parsed.messages ?? []
  const answer = answerFor(messages)

  if (parsed.stream) {
    // The same wire format a real provider streams: SSE frames, each a chunk
    // with a delta, then [DONE].
    res.writeHead(200, {
      'Content-Type': 'text/event-stream',
      'Cache-Control': 'no-cache',
      Connection: 'keep-alive',
    })
    const pieces = answer.match(new RegExp(`.{1,${STREAM_CHUNK_SIZE}}`, 'gs')) ?? [answer]
    let i = 0
    const timer = setInterval(() => {
      if (i >= pieces.length) {
        clearInterval(timer)
        res.write('data: [DONE]\n\n')
        res.end()
        return
      }
      const chunk = {
        id: 'chatcmpl-fake',
        object: 'chat.completion.chunk',
        created: 1,
        model: parsed.model ?? 'fake-model',
        choices: [{ index: 0, delta: { content: pieces[i] }, finish_reason: null }],
      }
      res.write(`data: ${JSON.stringify(chunk)}\n\n`)
      i++
    }, STREAM_DELAY_MS)
    return
  }

  send(res, 200, {
    id: 'chatcmpl-fake',
    object: 'chat.completion',
    created: 1,
    model: parsed.model ?? 'fake-model',
    choices: [
      { index: 0, message: { role: 'assistant', content: answer }, finish_reason: 'stop' },
    ],
    usage: { prompt_tokens: 42, completion_tokens: 24, total_tokens: 66 },
  })
})

server.listen(port, '127.0.0.1', () => {
  console.log(`fake model server on 127.0.0.1:${port}`)
})
