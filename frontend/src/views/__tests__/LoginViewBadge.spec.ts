/**
 * 登录页右上角那枚模式徽标，以及「不能登录」时的那段说明。
 *
 * ## 徽标：同一个词出现了两次
 *
 * 截图里右上角写着「鉴权 · 鉴权」。那不是两个状态，是**同一个词被渲染了
 * 两次**。
 *
 * 根因在 `GlassBadge` 的构造：它的 fallback 层里放**四份**同样的文字副本
 * （marquee —— 那是为滚动的长文字准备的），靠 mask 裁出中间那一段。而它的
 * 宿主是**固定宽度** `w-16`（64px）。「鉴权」两个字加一颗圆点大约 40px，
 * 落在 mask 的可见区（中间 64%）里，于是四份副本里有**两份同时可见**。
 *
 * 这枚徽标说的是「当前是开放模式还是要鉴权」—— 两三个字，永远不会溢出，
 * 让它滚动没有意义。而「鉴权 · 鉴权」是实打实的假事实：读者会以为那是一
 * 个复合状态。
 *
 * ## 那段说明：一句话里挤了三件事
 *
 * 原来是一整句：「此部署设置了 API_TOKEN，但没有启用浏览器登录插件
 * （AUTH_PROVIDER 为空）：脚本或 CLI 请发送 Authorization: Bearer
 * <API_TOKEN>；要允许浏览器登录，请在服务端 .env 设置 AUTH_PROVIDER=token
 * 并重启。」
 *
 * 读者此刻只问一个：**我为什么在这儿登录不了？** 答案在第一句 —— 后面两句
 * 是给两种不同的人看的（要调 API 的人 / 要改部署的人），混在一句话里就把
 * 那一句淹了。
 */
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia, type Pinia } from 'pinia'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import LoginView from '@/views/LoginView.vue'
import { authApi } from '@/api/endpoints'
import { useAuthStore } from '@/stores/auth'
import { getI18n } from '@/i18n'

vi.mock('@/api/endpoints', () => ({
  authApi: {
    status: vi.fn(),
    login: vi.fn(),
    chooseCluster: vi.fn(),
    kubeClusters: vi.fn(),
    logout: vi.fn().mockResolvedValue({ ok: true }),
  },
}))

vi.mock('vue-router', () => ({
  useRoute: () => ({ query: {} }),
  useRouter: () => ({ replace: vi.fn() }),
}))

const css = readFileSync(resolve('src/styles/main.css'), 'utf8')

/** 徽标的宿主是 `data-glass-host`，fallback 层在里面。 */
function badgeHost(wrapper: ReturnType<typeof mount>): HTMLElement {
  const el = wrapper.find('[data-glass-host]')
  expect(el.exists(), '登录页上找不到模式徽标').toBe(true)
  return el.element as HTMLElement
}

describe('登录页的模式徽标', () => {
  it('宽度跟着内容走 —— 固定 64px 装不下两个字加一颗点', () => {
    // 徽标的宿主默认是 `w-16`（64px）。而 mask 的可见区是中间 64% ——
    // 「鉴权 · 圆点」大约 40px，落在可见区里，于是 marquee 的四份副本里有
    // 两份同时露出。
    expect(
      css,
      'main.css 里没有把徽标的固定宽度改成跟着内容走',
    ).toMatch(/\.login-mode-badge\[data-glass-host\]\s*\{[^}]*width:\s*auto/)
  })

  it('只留一份文字副本 —— 四份是给滚动用的，状态标签不滚动', () => {
    expect(
      css,
      'main.css 里没有藏掉 marquee 的重复副本',
    ).toMatch(
      /\.login-mode-badge[^{]*\[data-glass-marquee\][^{]*>\s*span:nth-child\(n\s*\+\s*2\)\s*\{[^}]*display:\s*none/,
    )
    // 只剩一份之后，marquee 的 `translateX(-50%)` 会把它挪出可视区 ——
    // 徽标于是空着。所以动画与位移都要停。
    expect(css, 'main.css 里没有停掉 marquee 的动画').toMatch(
      /\.login-mode-badge[^{]*\[data-glass-marquee\]\s*\{[^}]*animation:\s*none/,
    )
    expect(css, 'main.css 里没有复位 marquee 的位移').toMatch(
      /\.login-mode-badge[^{]*\[data-glass-marquee\]\s*\{[^}]*transform:\s*none/,
    )
  })
})

describe('登录页「不能登录」时的那段说明', () => {
  let pinia: Pinia

  beforeEach(() => {
    pinia = createPinia()
    setActivePinia(pinia)
    getI18n().global.locale.value = 'zh-CN'
    vi.clearAllMocks()
    vi.mocked(authApi.logout).mockResolvedValue({ ok: true })
  })

  async function mountBearerOnly() {
    // API_TOKEN is set but no plugin: there is nothing to type.
    vi.mocked(authApi.status).mockResolvedValue({
      configured: false, provider: null,
      auth_required: true, client_session: false, session: null,
    } as any)
    const auth = useAuthStore()
    await auth.refreshStatus()
    const wrapper = mount(LoginView, { global: { plugins: [pinia, getI18n()] } })
    await flushPromises()
    return wrapper
  }

  it('先说「为什么不能登录」，再分开说两种人各自该做什么', async () => {
    const wrapper = await mountBearerOnly()
    const text = wrapper.text()

    // 第一段：处境 —— 读者此刻唯一要问的问题。
    expect(text).toContain('不提供浏览器登录')

    // 第二段：怎么改（管理员）。
    expect(text).toContain('AUTH_PROVIDER=token')

    // 第三段：怎么调（脚本 / CLI）—— 与前面分开，不再挤在同一句里。
    expect(text).toContain('Authorization: Bearer')
  })

  it('一句话只说一件事 —— 「设了 API_TOKEN」不再是开场白', async () => {
    const wrapper = await mountBearerOnly()
    const text = wrapper.text()

    // 原来这句话以「此部署设置了 API_TOKEN，但没有启用浏览器登录插件（AUTH_PROVIDER
    // 为空）」开头 —— 一句里塞了现状、机制与配置项三件事。
    expect(
      text,
      '第一段还在一口气说三件事 —— 读者要的「我为什么登录不了」被淹了',
    ).not.toContain('此部署设置了 API_TOKEN，但没有启用浏览器登录插件')
    expect(text).not.toContain('（AUTH_PROVIDER 为空）')
  })

  it('英文界面同样分开说', async () => {
    getI18n().global.locale.value = 'en-US'
    const wrapper = await mountBearerOnly()
    const text = wrapper.text()
    expect(text).toContain('no browser sign-in')
    expect(text).toContain('AUTH_PROVIDER=token')
    expect(text).toContain('Authorization: Bearer')
  })
})
