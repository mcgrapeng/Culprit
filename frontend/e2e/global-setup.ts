/**
 * Seed the e2e stack's AI provider — once, before any spec runs.
 *
 * Why this has to exist
 * ---------------------
 * The AI panel's most important promise is a **disclosure**: "this sends your
 * question and a summary of the cluster to <model>". But that disclosure is
 * only rendered when a provider exists — with none configured, the panel
 * shows "configure and enable a model first" instead. So a spec that wants
 * to check the disclosure has nothing to check.
 *
 * The e2e database is created fresh on every run (see `E2E_DB_PATH`), so the
 * provider cannot be committed as a fixture — it has to be seeded.
 *
 * Why through the API and not by writing SQLite
 * ----------------------------------------------
 * Because the API *is* the product's own path: it validates the provider
 * (a key is required for a non-ollama provider, the api_base has to pass the
 * address gate), it encrypts the key before it reaches the database, and it
 * refuses to leave two providers enabled at once. Writing the row directly
 * would skip all of that, and a spec would then be testing a database state
 * the product cannot actually produce.
 *
 * The model it points at is the fake model server (see `fake-model.js`): a
 * real HTTP server speaking the OpenAI wire format, so LiteLLM really calls
 * it over TCP and the panel really gets an answer back.
 */
import { BACKEND_PORT, FAKE_MODEL_PORT } from './_cluster-env'

/** The provider the e2e stack uses. */
export const E2E_PROVIDER = {
  name: 'e2e 模型',
  provider: 'openai',
  model: 'fake-model',
  api_base: `http://127.0.0.1:${FAKE_MODEL_PORT}/v1`,
  api_key: 'sk-e2e-not-a-real-key',
  temperature: 0.2,
  max_tokens: 1024,
  is_default: true,
  enabled: true,
  extra: {},
}

export default async function globalSetup(): Promise<void> {
  // **直连后端**，不走预览服务器的代理：globalSetup 跑在 webServer 之后，
  // 后端已经在监听；而这条请求要的是「产品自己的 API 认不认这个 provider」，
  // 少一层代理少一个变量。
  //
  // 后端在 e2e 里是**开放模式**（AUTH_PROVIDER=''），所以不需要带凭证。
  const base = `http://127.0.0.1:${BACKEND_PORT}/api/v1/ai/providers`

  // **先清后建。** e2e 的数据库是个固定路径（`E2E_DB_PATH`），**跨运行留存**
  // —— 所以每跑一次就多一个 provider，而「同时只能启用一个」那条规则会把
  // 先前那个停用、新的启用。跑三次之后库里躺着三个「e2e 模型」，两个是停用的。
  //
  // 看着只是库里多几行，但设置页会列出它们，而「启用是单选」意味着读者看到
  // 三个同名模型里有一个亮着 —— 一个自己都说不清哪个在用的列表。
  //
  // 所以先删掉全部，再建一个。删除走的是产品自己的 API（它会检查权限、
  // 处理 404），所以这一步也在验 API。
  const existing = await fetch(base).then((r) => r.json()).catch(() => [])
  for (const p of (existing.items ?? existing) ?? []) {
    const id = p?.id
    if (typeof id !== 'number') continue
    const del = await fetch(`${base}/${id}`, { method: 'DELETE' })
    if (!del.ok && del.status !== 404) {
      throw new Error(`[e2e] could not remove the previous AI provider ${id}: ${del.status} ${await del.text()}`)
    }
  }

  const res = await fetch(base, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(E2E_PROVIDER),
  })
  if (!res.ok) {
    const body = await res.text()
    throw new Error(
      `[e2e] could not seed the AI provider: ${res.status} ${body}\n` +
      'The AI panel renders its "no model configured" state without one, and ' +
      'the disclosure spec cannot check the disclosure.',
    )
  }
}
