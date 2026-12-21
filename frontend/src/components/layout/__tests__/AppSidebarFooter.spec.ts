/**
 * 侧栏底部的布局。
 *
 * ## 缺陷的活体
 *
 * 一张移动端抽屉的截图。底部那一块读成「一枚主题图标 + 一个孤零零的『中』
 * 字 + 一行设置」：
 *
 *   - **「设置」出现了两次** —— 主列表末尾有一枚（`NAV_ENTRIES` 里
 *     `/settings` 的 `inSidebar: true`），底部又硬编码了一枚。同一个目的地
 *     出现两次，读者会以为是两个不同的东西。
 *   - **两组偏好控件挤在一行里** —— 主题三枚 + 语言两枚并排放在一个 `h-8`
 *     的行里。抽屉 280px 减去两侧 padding 剩 256px，纸面上放得下，**实际
 *     放不下**：语言分段按钮被压掉了一个选项，只剩一个「中」字孤零零地立
 *     在那里 —— 读者不知道那是**当前语言**还是**一个待选项**。
 *
 * ## 参照
 *
 * 成熟侧栏的标准分层（shadcn-vue 的 `SidebarContent` / `SidebarSeparator` /
 * `SidebarFooter`，Linear / Vercel 同形）：主导航与次要项之间一条分隔线，
 * 偏好单独一块，**标签在左、控件在右**。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'

vi.mock('@/api/endpoints', () => ({
  eventsApi: { list: vi.fn() },
}))
vi.mock('@/stores/cluster', () => {
  const reactiveObj: any = { activeCluster: 'c1', activeNamespace: '_all' }
  return { useClusterStore: () => reactiveObj }
})
vi.mock('vue-router', () => ({
  useRoute: () => ({ path: '/dashboard' }),
}))

import { mount, RouterLinkStub } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { eventsApi } from '@/api/endpoints'
import { getI18n } from '@/i18n'
import AppSidebar from '../AppSidebar.vue'

const i18n = getI18n()

function mountSidebar(collapsed = false) {
  i18n.global.locale.value = 'zh-CN'
  return mount(AppSidebar, {
    props: { collapsed },
    global: {
      plugins: [i18n, createPinia()],
      components: { RouterLink: RouterLinkStub },
    },
  })
}

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
})

/** 侧栏里指向某个路径的导航项有几枚。 */
function settingsLinks(wrapper: ReturnType<typeof mountSidebar>): number {
  return wrapper.findAllComponents(RouterLinkStub).filter((l) => {
    const to = l.props('to') as { path?: string } | string | undefined
    if (typeof to === 'string') return to === '/settings'
    return to?.path === '/settings'
  }).length
}

describe('AppSidebar 底部布局', () => {
  it('「设置」只出现一次 —— 同一个目的地出现两次，读者会以为是两个东西', async () => {
    vi.mocked(eventsApi.list).mockResolvedValue([])
    const wrapper = mountSidebar()
    await vi.waitFor(() => expect(eventsApi.list).toHaveBeenCalled())
    await nextTick()

    expect(
      settingsLinks(wrapper),
      '「设置」在主列表和底部各渲染了一次',
    ).toBe(1)
  })

  it('轨态里也只有一枚「设置」', async () => {
    vi.mocked(eventsApi.list).mockResolvedValue([])
    const wrapper = mountSidebar(true)
    await vi.waitFor(() => expect(eventsApi.list).toHaveBeenCalled())
    await nextTick()

    expect(settingsLinks(wrapper)).toBe(1)
  })

  it('偏好是两行 —— 主题一行、语言一行，不是挤在一行里', async () => {
    vi.mocked(eventsApi.list).mockResolvedValue([])
    const wrapper = mountSidebar()
    await vi.waitFor(() => expect(eventsApi.list).toHaveBeenCalled())
    await nextTick()

    // 两组控件各自在一个只含它自己的行里。
    //
    // 判据是「这一行的直系子元素里有几组控件」—— 挤在一行里的话，两组都
    // 在同一个父容器下；分开的话，每组各有自己的父容器。
    const theme = wrapper.find('[role="group"][aria-label="主题"]')
    const language = wrapper.find('[role="group"][aria-label="Language / 语言"]')
    expect(theme.exists()).toBe(true)
    expect(language.exists()).toBe(true)

    // 主题与语言不在同一个直接父容器里。
    const themeParent = theme.element.parentElement
    const languageParent = language.element.parentElement
    expect(
      themeParent,
      '主题与语言挤在了同一个行里 —— 280px 的抽屉放不下两组分段控件',
    ).not.toBe(languageParent)
  })

  it('每一行都有标签 —— 三枚图标要靠猜，一个孤字不知道是当前值还是待选项', async () => {
    vi.mocked(eventsApi.list).mockResolvedValue([])
    const wrapper = mountSidebar()
    await vi.waitFor(() => expect(eventsApi.list).toHaveBeenCalled())
    await nextTick()

    // 「主题」与「语言」两枚标签各自在自己那一行里。
    const labels = wrapper.findAll('.label-caps').map((el) => el.text().trim())
    expect(labels).toContain('主题')
    expect(labels).toContain('语言')
  })

  it('轨态不渲染偏好区 —— 52px 塞不下主题切换', async () => {
    // 既有约束：轨态 64px 宽，主题切换本身 78px，会被 aside 的
    // overflow-hidden 裁掉（「跟随系统」那枚点不着）。
    vi.mocked(eventsApi.list).mockResolvedValue([])
    const wrapper = mountSidebar(true)
    await vi.waitFor(() => expect(eventsApi.list).toHaveBeenCalled())
    await nextTick()

    expect(wrapper.find('[role="group"][aria-label="主题"]').exists()).toBe(false)
    expect(wrapper.find('[role="group"][aria-label="Language / 语言"]').exists()).toBe(false)
  })
})
