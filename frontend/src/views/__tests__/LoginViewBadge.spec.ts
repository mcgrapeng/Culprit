/**
 * 登录页的模式徽标。
 *
 * ## 徽标：同一个词出现了两次
 *
 * 截图里右上角写着「鉴权 · 鉴权」—— 那不是两个状态，是**同一个词被渲染了
 * 两次**。
 *
 * 根因在 `GlassBadge` 的构造：它的 fallback 层里放**四份**同样的文字副本
 * （marquee —— 那是为滚动的长文字准备的），靠 mask 裁出中间那一段。而它的
 * 宿主是**固定宽度** `w-16`（64px）。「鉴权」两个字加一颗圆点大约 40px，
 * 落在 mask 的可见区（中间 64%）里，于是四份副本里有**两份同时可见**。
 *
 * 这枚徽标说的是「这台部署要凭据」—— 几个字，永远不会溢出，让它滚动没有
 * 意义。而「鉴权 · 鉴权」是实打实的假事实：读者会以为那是一个复合状态。
 *
 * ## 徽标：「开放」会被读成「对外开放端口」
 *
 * 它原来两种模式都挂：开放模式挂「开放」，鉴权模式挂「鉴权」。两个问题：
 *
 * 1. **「开放」在 K8s 与安全的语境里第一联想是「对外开放了」** —— 而它真正
 *    说的是「本部署不要求登录」。一个安全相关的误解，代价太大。
 * 2. **开放模式下它是重复信息。** 卡片里已经写着「此部署未启用登录，无需凭据
 *    即可进入」，而卡片正上方挂着一枚「开放」—— 同一个事实说了两遍，而第一
 *    眼看到的是那个孤零零的词。
 *
 * 所以它只在**需要鉴权**时出现，措辞也从「鉴权」改成「需要登录」—— 前者是
 * 术语，后者是读者要回答的那个问题，而徽标上只有这几个字，它得自己站得住。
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

/**
 * 模式徽标的宿主。
 *
 * 按 **class** 找，不按 `data-glass-host` —— 那个属性库里十来个组件都在用
 * （GlassActionButton、GlassButton、ThemeToggle 用的控件……），拿它当徽标
 * 的标识会抓到「直接进入」那个按钮。
 */
function badgeHost(wrapper: ReturnType<typeof mount>): HTMLElement | null {
  const el = wrapper.find('.login-mode-badge')
  return el.exists() ? (el.element as HTMLElement) : null
}

/** 徽标上的文字（原生元素用 textContent，不是 test-utils 的 text()）。 */
function badgeText(host: HTMLElement): string {
  return (host.textContent ?? '').trim()
}

describe('登录页的模式徽标', () => {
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

  it('开放模式下不挂徽标 —— 卡片里已经说了，徽标是重复信息', async () => {
    const wrapper = await mountOpen()
    expect(
      badgeHost(wrapper),
      '开放模式挂了一枚徽标 —— 同一个事实说了两遍，而第一眼看到的是那个孤零零的词',
    ).toBeNull()
  })

  it('需要鉴权时挂徽标，而且它说的是人话', async () => {
    const wrapper = await mountAuth()
    const host = badgeHost(wrapper)
    expect(host, '需要鉴权时却没有徽标').not.toBeNull()
    // 徽标上只有这几个字，它得自己站得住。
    expect(badgeText(host!)).toContain('需要登录')
    expect(badgeText(host!)).not.toContain('开放')
    expect(wrapper.text()).not.toContain('开放')
  })

  it('英文界面说 "Sign-in required"，不说 "Open"', async () => {
    getI18n().global.locale.value = 'en-US'
    const wrapper = await mountAuth()
    const host = badgeHost(wrapper)
    expect(badgeText(host!)).toContain('Sign-in required')
    expect(badgeText(host!)).not.toContain('Open')
  })

  it('宽度跟着内容走 —— 固定 64px 装不下这几个字加一颗点', () => {
    // 徽标的宿主默认是 `w-16`（64px）。而 mask 的可见区是中间 64% ——
    // 「需要登录 · 圆点」大约 60px，落在可见区里，于是 marquee 的四份副本
    // 里有两份同时露出。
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

  it('规则必须写在层外 —— 层的 CSS 压不过库的（无 layer）样式', () => {
    // 库的样式表是**无 layer** 的。按 CSS 层叠规则，层外的规则优先级高于
    // 任何 `@layer` —— 所以这些覆盖写在 `@layer components` 里的话会被库的
    // `w-16` 与 mask 压掉，等于没写。
    //
    // 这与 main.css 里那条 `prefers-reduced-transparency` 是同一条纪律
    // （它也写着「玻璃类在 `@layer components` 里（层外的规则压过 Tailwind
    // 工具类）」）。
    const at = css.indexOf('.login-mode-badge[data-glass-host]');
    expect(at, 'main.css 里找不到徽标的规则').toBeGreaterThan(-1);

    // 判据：规则之前**最近一个未闭合的** `@layer` 块。如果还有开着的，
    // 这条规则就在层里。
    //
    // 不能用「第一个 @layer 之前」—— main.css 开头就有 `@layer base`，
    // 而层外的规则在文件中间也有。真正要问的是：规则所在的那个块是
    // layer 还是层外。
    const before = css.slice(0, at);
    const opens = (before.match(/@layer\b/g) ?? []).length;
    const closes = (before.match(/^}/gm) ?? []).length;
    // 每个 @layer 块以一个 `}` 收尾。粗略地数：开着的 layer 数 = opens - closes。
    // main.css 里的 @layer base 用了嵌套写法（`@layer base { ... }` 一层），
    // 数法要按花括号配平来算 —— 所以直接找最后一个 @layer 之后有没有闭合。
    const lastLayerAt = before.lastIndexOf('@layer');
    if (lastLayerAt >= 0) {
      const tail = before.slice(lastLayerAt);
      // 该 @layer 块是否已闭合（花括号配平）。
      let depth = 0;
      for (const ch of tail) {
        if (ch === '{') depth++;
        else if (ch === '}') depth--;
      }
      expect(
        depth,
        '徽标的规则写在 @layer 里 —— 库的样式表是无 layer 的，压不过它',
      ).toBe(0);
    }
  })

  it('不裁 mask —— 四个字只剩中间 36px 可见，两端的字被吃掉', () => {
    // mask 是按 marquee 容器（`w-max`）的百分比裁的：可见区是中间 64%。
    // 「需要登录」四个字连内边距约 56px —— 裁完只剩 36px，两端各少一个字。
    //
    // 这个状态只在 canvas 还没画好时出现（画好之后 fallback 被
    // `visibility:hidden`，文字由 canvas 呈现），所以它是**首屏最显眼的
    // 那一刻** —— 也是用户截图里那一次。
    expect(
      css,
      'main.css 里没有去掉 badge 的 mask —— 状态标签不需要渐隐的边缘',
    ).toMatch(
      /\.login-mode-badge[^{]*\[data-glass-fallback\]\s*\{[^}]*mask-image:\s*none/,
    )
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
