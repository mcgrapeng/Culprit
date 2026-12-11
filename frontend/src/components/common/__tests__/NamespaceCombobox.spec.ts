/**
 * 命名空间控件变灰要有理由（05-P2-2）。
 *
 * `loadNamespaces` 曾经把失败静默吞掉，控件在列表为空时无声禁用、点它毫无
 * 反应 —— 读者无法区分「我没权限换」「坏了」「这个集群只有一个命名空间」。
 * 「读不到」现在是一句挂在控件上的解释（title / aria-description），且不配
 * 「重试」（重试不会授予权限）。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, RouterLinkStub } from '@vue/test-utils'
import NamespaceCombobox from '../NamespaceCombobox.vue'
import { getI18n } from '@/i18n'

const i18n = getI18n()

const clusterState: any = {
  activeNamespace: '_all',
  namespaces: [] as unknown[],
  namespacesUnavailable: true,
  setNamespace: vi.fn(),
}

vi.mock('@/stores/cluster', () => ({
  useClusterStore: () => clusterState,
}))

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
  vi.clearAllMocks()
  clusterState.activeNamespace = '_all'
  clusterState.namespaces = []
  clusterState.namespacesUnavailable = true
})

function mountCombobox() {
  return mount(NamespaceCombobox, {
    global: { stubs: { RouterLink: RouterLinkStub }, plugins: [i18n] },
    attachTo: document.body,
  })
}

describe('NamespaceCombobox 变灰的理由', () => {
  it('列表读不到时说「读不到」，不是静默装死', () => {
    const w = mountCombobox()
    expect(w.find('[title*="读不到"]').exists()).toBe(true)
    // 不给「重试」：重试不会授予权限。
    expect(w.text()).not.toContain('重试')
    w.unmount()
  })

  it('调用方锁住时说调用方的理由', () => {
    const w = mount(NamespaceCombobox, {
      props: { disabled: true, disabledReason: '这一页的命名空间由地址决定' },
      global: { stubs: { RouterLink: RouterLinkStub }, plugins: [i18n] },
      attachTo: document.body,
    })
    expect(w.find('[title*="地址决定"]').exists()).toBe(true)
    w.unmount()
  })

  it('列表正常时不挂解释', () => {
    clusterState.namespaces = [{ name: 'default', status: 'Active' }]
    clusterState.namespacesUnavailable = false
    const w = mountCombobox()
    expect(w.find('[title*="读不到"]').exists()).toBe(false)
    w.unmount()
  })
})
