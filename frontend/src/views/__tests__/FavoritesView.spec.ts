import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, RouterLinkStub, flushPromises } from '@vue/test-utils'

vi.mock('vue-router', async (orig) => {
  const actual = await orig<typeof import('vue-router')>()
  return {
    ...actual,
    useRoute: () => ({ query: {}, path: '/favorites' }),
    useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  }
})

vi.mock('@/api/endpoints', () => ({
  favoritesApi: {
    list: vi.fn(async () => []),
    add: vi.fn(),
    remove: vi.fn(async () => undefined),
  },
}))

vi.mock('vue-sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}))

import FavoritesView from '../FavoritesView.vue'
import { favoritesApi } from '@/api/endpoints'
import { toast } from 'vue-sonner'
import { getI18n } from '@/i18n'

const i18n = getI18n()

const FAVORITES = [
  { id: 1, resource_type: 'pod', name: 'webapp-001', namespace: 'default',
    cluster: 'demo-cluster', note: '', created_at: '2024-01-01T00:00:00Z' },
  { id: 2, resource_type: 'node', name: 'node-1', namespace: '',
    cluster: 'demo-cluster', note: '', created_at: '2024-01-02T00:00:00Z' },
]

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
  vi.clearAllMocks()
  ;(favoritesApi.list as ReturnType<typeof vi.fn>).mockResolvedValue([])
  document.body.innerHTML = ''
})

function mountView() {
  return mount(FavoritesView, {
    // The confirm dialog is teleported to the body, so it must be attached.
    attachTo: document.body,
    global: { stubs: { RouterLink: RouterLinkStub }, plugins: [i18n] },
  })
}

/** Buttons inside the teleported dialog. */
function dialogButtons(): HTMLButtonElement[] {
  return Array.from(document.querySelectorAll('[role="dialog"] button'))
}

describe('FavoritesView', () => {
  it('renders the empty state when there are no favorites', async () => {
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.text()).toContain('还没有收藏')
    expect(wrapper.text()).toContain('收藏夹')
    wrapper.unmount()
  })

  it('gives each delete button a name that carries its target', async () => {
    ;(favoritesApi.list as ReturnType<typeof vi.fn>).mockResolvedValue(FAVORITES)
    const wrapper = mountView()
    await flushPromises()

    const names = wrapper.findAll('button')
      .map((b) => b.attributes('aria-label') ?? '')
      .filter((l) => l.startsWith('删除'))
    expect(names).toEqual(['删除 webapp-001', '删除 node-1'])
    wrapper.unmount()
  })

  it('asks before deleting and only calls remove after confirmation', async () => {
    ;(favoritesApi.list as ReturnType<typeof vi.fn>).mockResolvedValue(FAVORITES)
    const wrapper = mountView()
    await flushPromises()

    // First click only opens the confirmation — nothing is deleted yet.
    await wrapper.find('button[aria-label="删除 webapp-001"]').trigger('click')
    await flushPromises()
    expect(favoritesApi.remove).not.toHaveBeenCalled()
    expect(document.body.textContent).toContain('删除收藏？')
    expect(document.body.textContent).toContain('webapp-001')

    const confirm = dialogButtons().find((b) => b.textContent?.trim() === '删除')
    expect(confirm, '确认弹层里没有「删除」按钮').toBeTruthy()
    confirm!.click()
    await flushPromises()

    expect(favoritesApi.remove).toHaveBeenCalledWith(1)
    expect(toast.success).toHaveBeenCalled()
    expect(wrapper.text()).not.toContain('webapp-001')
    expect(wrapper.text()).toContain('node-1')
    wrapper.unmount()
  })

  it('cancelling keeps the favorite and does not call the API', async () => {
    ;(favoritesApi.list as ReturnType<typeof vi.fn>).mockResolvedValue(FAVORITES)
    const wrapper = mountView()
    await flushPromises()

    await wrapper.find('button[aria-label="删除 node-1"]').trigger('click')
    await flushPromises()
    const cancel = dialogButtons().find((b) => b.textContent?.trim() === '取消')
    expect(cancel, '确认弹层里没有「取消」按钮').toBeTruthy()
    cancel!.click()
    await flushPromises()

    expect(favoritesApi.remove).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('node-1')
    wrapper.unmount()
  })

  it('keeps the card and reports a rejected delete', async () => {
    ;(favoritesApi.list as ReturnType<typeof vi.fn>).mockResolvedValue(FAVORITES)
    ;(favoritesApi.remove as ReturnType<typeof vi.fn>).mockRejectedValueOnce(new Error('boom'))
    const wrapper = mountView()
    await flushPromises()

    await wrapper.find('button[aria-label="删除 webapp-001"]').trigger('click')
    await flushPromises()
    dialogButtons().find((b) => b.textContent?.trim() === '删除')!.click()
    await flushPromises()

    expect(toast.error).toHaveBeenCalledWith('删除失败，收藏还在')
    expect(wrapper.text()).toContain('webapp-001')
    wrapper.unmount()
  })
})
