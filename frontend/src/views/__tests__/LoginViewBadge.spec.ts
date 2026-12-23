/**
 * 登录页上「被删掉的东西」与它们守着的约束。
 *
 * ## 为什么删掉「需要登录」徽标
 *
 * 左栏品牌下面曾挂着一枚玻璃徽标「· 需要登录」。它想说的是「这台部署要
 * 凭据」，可读者面前正是一张登录页 —— 整页都在说这件事。徽标只是把
 * 「需要登录」四个字又说了一遍，还占着品牌与引导之间最显眼的位置。
 *
 * 删掉之后左栏只剩两件有意义的事：这是什么（品牌）与接下来该怎么做
 * （引导）。main.css 里为它写的一整套覆盖（宽度、mask、marquee 副本）也
 * 一起清掉，不再有死样式。
 *
 * 下面还留着两条与徽标同期的回归：外壳彩带不能被顶栏切掉，以及
 * 「不能登录」那段说明的三段结构。
 */
import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest'
import { mount, flushPromises, enableAutoUnmount } from '@vue/test-utils'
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
    preflight: vi.fn().mockResolvedValue({ provider: 'teleport', ready: true, checks: [] }),
    preparePreflight: vi.fn().mockResolvedValue({ provider: 'teleport', ready: true, checks: [] }),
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

// 上一个测试挂载的组件在 beforeEach 里被 innerHTML='' 抹掉 DOM 却未 unmount，
// 残留的异步更新会打空（nextSibling of null）。用 auto-unmount 正规清理。
enableAutoUnmount(afterEach)

const css = readFileSync(resolve('src/styles/main.css'), 'utf8')

describe('登录页不再挂「需要登录」徽标', () => {
  let pinia: Pinia

  beforeEach(() => {
    pinia = createPinia()
    setActivePinia(pinia)
    getI18n().global.locale.value = 'zh-CN'
    vi.clearAllMocks()
    vi.mocked(authApi.logout).mockResolvedValue({ ok: true })
  })

  async function mountOpen() {
    // An open deployment: no login required, nothing to type.
    vi.mocked(authApi.status).mockResolvedValue({
      configured: false, provider: null,
      auth_required: false, client_session: false, session: null,
    } as any)
    const auth = useAuthStore()
    await auth.refreshStatus()
    const wrapper = mount(LoginView, { global: { plugins: [pinia, getI18n()] } })
    await flushPromises()
    return wrapper
  }

  async function mountAuth() {
    vi.mocked(authApi.status).mockResolvedValue({
      configured: true,
      provider: {
        id: 'teleport', label: 'Teleport',
        fields: [{ name: 'password', label: '密码', type: 'password', required: true }],
      },
      auth_required: true, client_session: false, session: null,
    } as any)
    const auth = useAuthStore()
    await auth.refreshStatus()
    const wrapper = mount(LoginView, { global: { plugins: [pinia, getI18n()] } })
    await flushPromises()
    return wrapper
  }

  it('需要登录时不挂「需要登录」徽标 —— 整页都在要求登录，那句话是重复的', async () => {
    const wrapper = await mountAuth()
    expect(wrapper.find('.login-mode-badge').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('需要登录')
  })

  it('开放模式下也没有徽标', async () => {
    const wrapper = await mountOpen()
    expect(wrapper.find('.login-mode-badge').exists()).toBe(false)
  })

  it('徽标的样式一起删掉了 —— 不留死规则', () => {
    expect(css).not.toContain('.login-mode-badge')
  })
})

describe('外壳的彩带不被顶栏切掉', () => {
  it('从顶栏下边缘开始 —— 露在顶栏底下的一角是噪点，不是装饰', () => {
    // 原来 `top: 1.2%` —— 外壳高 900px 时是 11px，落在顶栏（48px）里面，
    // 于是那条彩带被顶栏盖住大半，只从下边缘露出 14px 里的一小截。屏幕上
    // 读成「顶栏下面挂了一道被切掉的彩虹」。
    //
    // 彩带是内容区的背景，所以它该从内容区开始 —— 而内容区的起点就是顶栏
    // 的下边缘（`--app-header-h`，由 AppHeader 用 ResizeObserver 写成顶栏
    // 的真实高度，移动端是两行 grid）。
    const block = css.slice(css.indexOf('.glass-ambient--shell .glass-ribbon--one'))
    const ribbon = block.slice(0, block.indexOf('}'))
    expect(
      ribbon,
      '彩带还在从外壳顶部开始 —— 它会被顶栏盖住，只露出一截',
    ).toMatch(/top:\s*calc\(var\(--app-header-h\)/)

    const block2 = css.slice(css.indexOf('.glass-ambient--shell .glass-ribbon--two'))
    const ribbon2 = block2.slice(0, block2.indexOf('}'))
    expect(
      ribbon2,
      '第二条彩带还在从外壳顶部开始 —— 它会被顶栏盖住，只露出一截',
    ).toMatch(/top:\s*calc\(var\(--app-header-h\)/)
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

  it('只说「不能在这里登录」和 CLI 怎么调，不再给读者塞一段服务端 .env 教学', async () => {
    const wrapper = await mountBearerOnly()
    const text = wrapper.text()
    expect(text).toContain('没有开启页面登录')
    expect(text).toContain('Authorization: Bearer')
    expect(text).not.toContain('AUTH_PROVIDER')
    expect(wrapper.find('form').exists()).toBe(false)
  })

  it('英文界面同样简短清楚', async () => {
    getI18n().global.locale.value = 'en-US'
    const wrapper = await mountBearerOnly()
    const text = wrapper.text()
    expect(text).toContain('no browser sign-in')
    expect(text).toContain('Authorization: Bearer')
    expect(text).not.toContain('AUTH_PROVIDER')
  })
})
