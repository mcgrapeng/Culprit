/**
 * 第一次用 Culprit 的引导。
 *
 * ## 缺陷的活体
 *
 * 登录页原来只有一句话加一个按钮：
 *
 *   「此部署未启用登录，无需凭据即可进入。」 + [直接进入]
 *
 * 一个刚拿到 Culprit 的人看到的是：**有个登录页，而它说我不需要登录**。
 * 于是「我到底是该登录还是不该登录？」「令牌从哪来？」「用户名填什么？」
 * —— 三个问题一个都没回答。
 *
 * 而答案**不在这一页**：它在仓库的 LOGIN.md 与 DEPLOY.md 里。读代码仓库
 * 不是读者此刻能做的事 —— 他刚拿到一个地址，浏览器里一张登录页。
 *
 * ## i18n 里早就写好了这套文案
 *
 * `guideOpen` / `guideToken` / `guideCredentials` / `guideTeleport` /
 * `guideSsh` / `guideCustom` 与 `providerHint` 一直躺在 locale 文件里，
 * **模板里一个都没用**。所以这不是「要新写文案」，是「要接上已有的文案」。
 */
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia, type Pinia } from 'pinia'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import LoginView from '@/views/LoginView.vue'
import LoginGuide from '@/components/auth/LoginGuide.vue'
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

const i18n = getI18n()

describe('LoginGuide', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
    vi.clearAllMocks()
  })

  function mountGuide(props: { providerId?: string | null; authRequired?: boolean }) {
    return mount(LoginGuide, {
      props: { providerId: null, authRequired: false, ...props },
      global: { plugins: [getI18n()] },
    })
  }

  it('开放模式：说清「不用登录」，并说清「要登录怎么开」', () => {
    const w = mountGuide({ providerId: null, authRequired: false })
    const text = w.text()
    // 第一段回答「我该登录吗」——
    expect(text).toContain('不需要登录')
    // 第二段回答「那我怎么才能登录」——
    expect(text).toContain('AUTH_PROVIDER')
  })

  it('要登录且有插件：说清「这台部署要登录」', () => {
    const w = mountGuide({ providerId: 'token', authRequired: true })
    const text = w.text()
    expect(text).toContain('要求登录')
  })

  it('不按 provider 写死「怎么填」—— 那是字段自己的事（后端随字段给）', () => {
    // 每加一种登录方式就要改一次前端文案，而漏改的那一种会给读者一句错的
    // 话 ——「用你的 Teleport 账号登录」出现在一个用 token 的部署上，那是
    // 关于部署的**假事实**。
    //
    // 「具体填什么」写在**字段的 hint** 里（\`FormField.hint\`），表单上每个
    // 输入框下面都写着。所以这一层只说状态。
    for (const id of ['token', 'credentials', 'teleport', 'ssh_tunnel', 'some_plugin']) {
      const w = mountGuide({ providerId: id, authRequired: true })
      const text = w.text()
      for (const mode of ['Teleport', 'SSH 跳板机', '共享令牌', '自带凭据']) {
        expect(
          text,
          `provider=${id} 的引导里出现了写死的「${mode}」—— 换一种部署就会说错`,
        ).not.toContain(mode)
      }
    }
  })

  it('要登录但没有插件：读者要找的是管理员，不是表单', () => {
    const w = mountGuide({ providerId: null, authRequired: true })
    const text = w.text()
    expect(text).toContain('没有可用的登录插件')
    expect(text).toContain('AUTH_PROVIDER')
  })

  it('每种模式给的是「我现在填什么」，不是「系统有什么」', () => {
    // 字段的 hint 由后端给 —— 插件最清楚自己的字段要什么。
    // 这里守的是「前端翻译里没有按 provider 写死的话」。
    const zh = readFileSync(resolve('src/i18n/locales/zh-CN.ts'), 'utf8')
    for (const key of ['nowToken', 'nowCredentials', 'nowTeleport', 'nowSshTunnel', 'nowCustom']) {
      expect(zh, `locale 里还有按 provider 写死的 ${key}`).not.toContain(key)
    }
  })

  it('展开按钮不抢提交按钮的选择器（可访问名里不能含「登录」）', () => {
    // 一个真实的 e2e 事故。
    //
    // 提交按钮叫「登录」。Playwright 的
    // `getByRole('button', { name: '登录' })` 是**子串**匹配，所以表单里
    // 任何名字里带「登录」的按钮都会抢走那个选择器 —— e2e 点的是
    // 「展开说明」，登录压根没提交，路由不跳，测试超时。
    //
    // **判据是真正的可访问名**，不是视觉文字：\`aria-label\` 存在时它优先
    // 于文本内容。所以视觉上可以写着「看全部登录方式」（读者看得懂），而
    // 可访问名是另一个不含「登录」的名字。
    const w = mountGuide({ providerId: 'token', authRequired: true })
    const submitName = '登录'
    for (const b of w.findAll('button')) {
      const label = b.attributes('aria-label')
      const name = (label ?? b.text()).trim()
      expect(
        name.includes(submitName),
        `引导里的按钮「${name}」的可访问名包含「${submitName}」，会抢走提交按钮的选择器`,
      ).toBe(false)
    }
    // 而视觉上仍然说得清楚 —— 读者看到的是「看全部登录方式」。
    const toggle = w.findAll('button').find((b) => b.text().includes('看全部登录方式'))
    expect(toggle, '按钮的视觉文案应该是「看全部登录方式」').toBeTruthy()
  })

  it('展开按钮的点击目标不小于 24x24', () => {
    // `text-xs` 只有 16px 高。24x24 是可点击目标的下限，少了它这个
    // 按钮就是一个 16px 高的点 —— a11y 闸门会拦下。
    const w = mountGuide({ providerId: 'token', authRequired: true })
    const toggle = w.findAll('button').find((b) => b.text().includes('看全部登录方式'))
    expect(toggle, '找不到「看全部登录方式」按钮').toBeTruthy()
    expect(toggle!.classes().join(' ')).toContain('min-h-6')
  })

  it('全部登录方式默认不在卡片上 —— 它们在弹窗里', () => {
    // 展开在卡片里的那版把六种方式摊成两屏纸：读者要滚过它们才够得到
    // 自己要填的那两个框。长文档进弹窗是项目自己的范式（命令面板的快捷键
    // 说明就是这么做的）。
    const w = mountGuide({ providerId: 'token', authRequired: true })
    // 默认看不见那六种方式的说明。
    expect(w.text()).not.toContain('AUTH_PROVIDER=token')
    expect(w.text()).not.toContain('AUTH_PROVIDER=credentials')
    expect(w.text()).toContain('看全部登录方式')
  })

  it('展开后给出每种方式的完整说明', async () => {
    const w = mountGuide({ providerId: 'token', authRequired: true })
    const toggle = w.findAll('button').find((b) => b.text().includes('看全部登录方式'))
    expect(toggle).toBeTruthy()
    await toggle!.trigger('click')
    await flushPromises()
    // 弹窗 teleport 到 body，所以要查 document。
    const text = document.body.textContent ?? ''
    // 六种方式都在。
    for (const marker of [
      'AUTH_PROVIDER=token',
      'AUTH_PROVIDER=credentials',
      'AUTH_PROVIDER=teleport',
      'AUTH_PROVIDER=ssh_tunnel',
    ]) {
      expect(text, `展开后少了「${marker}」这一段`).toContain(marker)
    }
    // 每种方式说的是「部署 / 集群 / 登录」三段 —— 那是部署者的视角。
    expect(text).toContain('部署：')
    expect(text).toContain('登录：')
    document.body.innerHTML = ''
  })

  it('卡片上那一块没有自己的盒子 —— 登录卡片本身是玻璃的，里面再套一个灰框读起来是框中框', () => {
    const w = mountGuide({ providerId: 'token', authRequired: true })
    // 引导的根容器不带边框也不带底色。
    const root = w.find('.space-y-2').element as HTMLElement
    const classes = root.className
    expect(classes, '引导外面又套了一个带边框的盒子 —— 玻璃卡片里框中框').not.toContain('border')
    expect(classes, '引导外面又套了一个带底色的盒子 —— 玻璃卡片里框中框').not.toContain('bg-muted')
  })
})

describe('登录页真的有这个引导', () => {
  let pinia: Pinia

  beforeEach(() => {
    pinia = createPinia()
    setActivePinia(pinia)
    i18n.global.locale.value = 'zh-CN'
    vi.clearAllMocks()
    vi.mocked(authApi.logout).mockResolvedValue({ ok: true })
  })

  async function mountWith(status: unknown) {
    vi.mocked(authApi.status).mockResolvedValue(status as any)
    const auth = useAuthStore()
    await auth.refreshStatus()
    const wrapper = mount(LoginView, { global: { plugins: [pinia, getI18n()] } })
    await flushPromises()
    return wrapper
  }

  it('开放模式：引导在按钮上面', async () => {
    const w = await mountWith({
      configured: false, provider: null,
      auth_required: false, client_session: false, session: null,
    })
    const guide = w.findComponent(LoginGuide)
    expect(guide.exists(), '开放模式没有引导 —— 新人看到的是「有个登录页但我不用登录」').toBe(true)
    expect(guide.props('authRequired')).toBe(false)
    // 引导在「直接进入」按钮**上面** —— 读者先读到答案，再看到动作。
    const html = w.html()
    const guideAt = html.indexOf('第一次用 Culprit')
    expect(guideAt).toBeGreaterThan(-1)
    expect(guideAt).toBeLessThan(html.indexOf('直接进入'))
  })

  it('要登录时：引导在表单上面，并带着当前的 provider', async () => {
    const w = await mountWith({
      configured: true,
      provider: {
        id: 'token', label: '访问令牌',
        fields: [{ name: 'token', label: '访问令牌', type: 'password', required: true }],
      },
      auth_required: true, client_session: false, session: null,
    })
    const guide = w.findComponent(LoginGuide)
    expect(guide.exists(), '要登录却没有引导 —— 读者不知道用户名填什么、令牌从哪来').toBe(true)
    expect(guide.props('providerId')).toBe('token')
    expect(guide.props('authRequired')).toBe(true)

    const html = w.html()
    // 引导在用户名输入框**之前** —— 填完再去读说明的人，已经把一个空表单发了出去。
    const guideAt = html.indexOf('第一次用 Culprit')
    expect(guideAt).toBeGreaterThan(-1)
    expect(guideAt).toBeLessThan(html.indexOf('login-user'))
  })

  it('bearer-only：引导也要在（读者同样第一次来，只是处境不同）', async () => {
    const w = await mountWith({
      configured: false, provider: null,
      auth_required: true, client_session: false, session: null,
    })
    const guide = w.findComponent(LoginGuide)
    expect(guide.exists(), 'bearer-only 没有引导 —— 读者不知道该找谁').toBe(true)
    expect(guide.props('authRequired')).toBe(true)
    // 这一档的处境是「要登录但没有插件」。
    expect(guide.text()).toContain('没有可用的登录插件')
  })
})
