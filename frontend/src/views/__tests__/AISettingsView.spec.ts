import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, RouterLinkStub, flushPromises } from '@vue/test-utils'

vi.mock('vue-router', async (orig) => {
  const actual = await orig<typeof import('vue-router')>()
  return {
    ...actual,
    useRoute: () => ({ query: {}, path: '/settings/ai' }),
    useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  }
})

vi.mock('@/api/endpoints', () => ({
  aiApi: {
    listProviders: vi.fn(async () => []),
    addProvider: vi.fn(),
    updateProvider: vi.fn(),
    deleteProvider: vi.fn(),
    setDefault: vi.fn(),
    enableProvider: vi.fn(),
    disableProvider: vi.fn(),
  },
}))

vi.mock('vue-sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}))

import AISettingsView from '../AISettingsView.vue'
import { aiApi } from '@/api/endpoints'
import { toast } from 'vue-sonner'
import { getI18n } from '@/i18n'

const i18n = getI18n()

const provider = {
  id: 7,
  name: 'Ollama',
  provider: 'ollama',
  model: 'llama3',
  api_base: 'http://127.0.0.1:11434/v1',
  temperature: 0.7,
  max_tokens: 2048,
  is_default: true,
  enabled: true,
  api_key_masked: '***',
}

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
  vi.clearAllMocks()
  ;(aiApi.listProviders as ReturnType<typeof vi.fn>).mockResolvedValue([])
  document.body.innerHTML = ''
})

function mountView() {
  return mount(AISettingsView, {
    global: { stubs: { RouterLink: RouterLinkStub }, plugins: [i18n] },
    attachTo: document.body,
  })
}

/** The dialog is teleported to the body, so the DOM is queried there. */
function buttonByText(text: string): HTMLButtonElement {
  const btn = Array.from(document.querySelectorAll('button'))
    .find((b) => b.textContent?.trim() === text)
  if (!btn) throw new Error(`no "${text}" button in the DOM`)
  return btn
}

describe('AISettingsView', () => {
  it('renders the empty state when no provider is configured', async () => {
    const wrapper = mount(AISettingsView, {
      global: { stubs: { RouterLink: RouterLinkStub }, plugins: [i18n] },
    })
    await flushPromises()
    expect(wrapper.text()).toContain('没有 Provider')
  })

  it('opens the edit dialog on the provider being edited', async () => {
    ;(aiApi.listProviders as ReturnType<typeof vi.fn>).mockResolvedValue([provider])
    const wrapper = mountView()
    await flushPromises()

    // The edit button carries the localized label as its aria-label.
    const edit = wrapper.findAll('button').find((b) => b.attributes('aria-label') === '编辑')
    expect(edit).toBeDefined()
    edit!.trigger('click')
    await flushPromises()

    // The form used to keep the creation defaults: an edit showed an empty
    // name and the stock model, and the save was rejected.
    const name = document.querySelector('#provider-name') as HTMLInputElement
    const model = document.querySelector('#provider-model') as HTMLInputElement
    expect(name.value).toBe('Ollama')
    expect(model.value).toBe('llama3')
  })

  it('saves the provider being edited, not the creation defaults', async () => {
    ;(aiApi.listProviders as ReturnType<typeof vi.fn>).mockResolvedValue([provider])
    const wrapper = mountView()
    await flushPromises()

    const edit = wrapper.findAll('button').find((b) => b.attributes('aria-label') === '编辑')
    edit!.trigger('click')
    await flushPromises()

    buttonByText('保存').click()
    await flushPromises()

    expect(aiApi.updateProvider).toHaveBeenCalledWith(
      7,
      expect.objectContaining({ name: 'Ollama', model: 'llama3', is_default: true }),
    )
  })

  it('keeps provider extra settings when editing and saving', async () => {
    ;(aiApi.listProviders as ReturnType<typeof vi.fn>).mockResolvedValue([
      { ...provider, extra: { api_version: '2024-02-01' } },
    ])
    const wrapper = mountView()
    await flushPromises()
    const edit = wrapper.findAll('button').find((b) => b.attributes('aria-label') === '编辑')
    edit!.trigger('click')
    await flushPromises()
    buttonByText('保存').click()
    await flushPromises()
    expect(aiApi.updateProvider).toHaveBeenCalledWith(
      7,
      expect.objectContaining({ extra: { api_version: '2024-02-01' } }),
    )
  })

  it('reports a rejected save instead of swallowing it', async () => {
    ;(aiApi.listProviders as ReturnType<typeof vi.fn>).mockResolvedValue([provider])
    ;(aiApi.updateProvider as ReturnType<typeof vi.fn>).mockRejectedValue({
      response: { data: { detail: 'api_key required for non-ollama provider' } },
    })
    const wrapper = mountView()
    await flushPromises()

    const edit = wrapper.findAll('button').find((b) => b.attributes('aria-label') === '编辑')
    edit!.trigger('click')
    await flushPromises()

    buttonByText('保存').click()
    await flushPromises()

    expect(toast.error).toHaveBeenCalledWith('非 Ollama 服务商需要 API 密钥')
  })

  it('reports a rejected delete', async () => {
    ;(aiApi.listProviders as ReturnType<typeof vi.fn>).mockResolvedValue([provider])
    ;(aiApi.deleteProvider as ReturnType<typeof vi.fn>).mockRejectedValue({
      response: { data: { detail: 'provider not found' } },
    })
    const wrapper = mountView()
    await flushPromises()

    const del = wrapper.findAll('button').find((b) => b.attributes('aria-label') === '删除')
    del!.trigger('click')
    await flushPromises()

    buttonByText('删除').click()
    await flushPromises()

    expect(toast.error).toHaveBeenCalledWith('这个 Provider 已不存在（可能已被删除）')
  })

  it('reports a rejected set-default', async () => {
    // The "set as default" button only shows for a provider that is not
    // the default one yet.
    ;(aiApi.listProviders as ReturnType<typeof vi.fn>).mockResolvedValue([
      { ...provider, is_default: false },
    ])
    ;(aiApi.setDefault as ReturnType<typeof vi.fn>).mockRejectedValue({
      response: { data: { detail: 'provider not found' } },
    })
    const wrapper = mountView()
    await flushPromises()

    const setDefault = wrapper.findAll('button').find((b) => b.text().trim() === '设为默认')
    setDefault!.trigger('click')
    await flushPromises()

    expect(toast.error).toHaveBeenCalledWith('这个 Provider 已不存在（可能已被删除）')
  })

  it('已启用的那行给「停用」，未启用的给「启用」', async () => {
    // 按钮的名字跟着**当前状态**走，而不是永远叫「启用」—— 后者读起来
    // 像「点了就能启用」，而它其实会把当前那个停掉。
    ;(aiApi.listProviders as ReturnType<typeof vi.fn>).mockResolvedValue([
      provider,
      { ...provider, id: 8, name: '远端', enabled: false, is_default: false },
    ])
    const wrapper = mountView()
    await flushPromises()

    const labels = wrapper.findAll('button').map((b) => b.text().trim())
    expect(labels.filter((l) => l === '停用')).toHaveLength(1)
    expect(labels.filter((l) => l === '启用')).toHaveLength(1)
  })

  it('点「启用」调 enableProvider，点「停用」调 disableProvider', async () => {
    ;(aiApi.listProviders as ReturnType<typeof vi.fn>).mockResolvedValue([
      provider,
      { ...provider, id: 8, name: '远端', enabled: false, is_default: false },
    ])
    const wrapper = mountView()
    await flushPromises()

    const enable = wrapper.findAll('button').find((b) => b.text().trim() === '启用')
    await enable!.trigger('click')
    await flushPromises()
    expect(aiApi.enableProvider).toHaveBeenCalledWith(8)

    const disable = wrapper.findAll('button').find((b) => b.text().trim() === '停用')
    await disable!.trigger('click')
    await flushPromises()
    expect(aiApi.disableProvider).toHaveBeenCalledWith(7)
  })

  it('新建时默认**不**启用 —— 配置新模型不该抢走「启用」的名额', async () => {
    // 以前表单里 enabled 默认 true 而界面上看不见也改不了，于是「添加
    // 模型」总是带着 enabled=true 去，后端一看已有启用的就回 409。
    ;(aiApi.listProviders as ReturnType<typeof vi.fn>).mockResolvedValue([provider])
    const wrapper = mountView()
    await flushPromises()

    wrapper.findAll('button').find((b) => b.text().includes('添加'))!.trigger('click')
    await flushPromises()

    // 表单现在先做必填校验（空表单不会发出请求），所以先把必填项填上。
    const setField = (id: string, value: string) => {
      const el = document.querySelector(id) as HTMLInputElement
      el.value = value
      el.dispatchEvent(new Event('input'))
    }
    setField('#provider-name', '本地模型')
    setField('#provider-model', 'llama3')
    setField('#provider-key', 'sk-test-1234')  // gitleaks:allow
    await wrapper.vm.$nextTick()

    buttonByText('保存').click()
    await flushPromises()

    expect(aiApi.addProvider).toHaveBeenCalledWith(
      expect.objectContaining({ enabled: false }),
    )
  })

  it('勾上「启用」会说清它会接管现在那个', async () => {
    // 接管是一件读者该知道的事，不是一个静默的副作用。
    ;(aiApi.listProviders as ReturnType<typeof vi.fn>).mockResolvedValue([provider])
    const wrapper = mountView()
    await flushPromises()

    wrapper.findAll('button').find((b) => b.text().includes('添加'))!.trigger('click')
    await flushPromises()

    const checkbox = Array.from(document.querySelectorAll('input[type=checkbox]'))
      .find((el) => el.closest('label')?.textContent?.includes('启用这个模型')) as HTMLInputElement
    expect(checkbox).toBeTruthy()
    checkbox.click()
    await flushPromises()

    expect(document.body.textContent).toContain('启用它会停用现在正在用的那个模型')
  })
})
