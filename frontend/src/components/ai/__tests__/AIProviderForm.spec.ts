import { describe, expect, it } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import AIProviderForm from '../AIProviderForm.vue'
import { getI18n } from '@/i18n'

describe('AIProviderForm — 自定义 OpenAI 兼容端点', () => {
  it('勾选自定义 OpenAI 兼容端点后保存 provider=openai 且带上 api_base', async () => {
    const i18n = getI18n()
    i18n.global.locale.value = 'zh-CN'
    const w = mount(AIProviderForm, {
      props: { open: true, initial: { name: '企业内部网关', provider: 'openai', model: 'my-model', api_key: 'sk-internal-1234' } },  // gitleaks:allow
      global: { plugins: [i18n] },
      attachTo: document.body,
    })
    await flushPromises()
    const checkbox = document.querySelector('#custom-openai-compatible') as HTMLInputElement
    expect(checkbox, '表单应提供自定义 OpenAI 兼容端点开关').toBeTruthy()
    checkbox.click()
    await w.vm.$nextTick()

    const baseInput = document.querySelector('#provider-base') as HTMLInputElement
    baseInput.value = 'https://llm-gw.internal.corp/v1'
    baseInput.dispatchEvent(new Event('input'))
    await w.vm.$nextTick()

    const formEl = document.querySelector('form') as HTMLFormElement
    formEl.dispatchEvent(new Event('submit', { cancelable: true }))
    await w.vm.$nextTick()

    const saved = w.emitted('save')?.[0]?.[0] as Record<string, unknown>
    expect(saved.provider).toBe('openai')
    expect(saved.api_base).toBe('https://llm-gw.internal.corp/v1')
    w.unmount()
  })

  it('允许填写任何 LiteLLM provider 名（不只 6 个预设）', async () => {
    const i18n = getI18n()
    i18n.global.locale.value = 'zh-CN'
    const w = mount(AIProviderForm, {
      props: { open: true },
      global: { plugins: [i18n] },
      attachTo: document.body,
    })
    await flushPromises()
    const toggle = document.querySelector('#custom-provider') as HTMLInputElement
    expect(toggle, '表单应允许自定义服务商').toBeTruthy()
    toggle.click()
    await w.vm.$nextTick()
    const input = document.querySelector('#provider-provider-custom') as HTMLInputElement
    expect(input).toBeTruthy()
    input.value = 'openrouter'
    input.dispatchEvent(new Event('input'))
    await w.vm.$nextTick()
    const name = document.querySelector('#provider-name') as HTMLInputElement
    name.value = 'OpenRouter'
    name.dispatchEvent(new Event('input'))
    const model = document.querySelector('#provider-model') as HTMLInputElement
    model.value = 'openai/gpt-4o-mini'
    model.dispatchEvent(new Event('input'))
    // 非 ollama 服务商要密钥 —— 后端同样的约束，表单先拦住。
    const key = document.querySelector('#provider-key') as HTMLInputElement
    key.value = 'sk-openrouter-1234'
    key.dispatchEvent(new Event('input'))
    await w.vm.$nextTick()
    const formEl = document.querySelector('form') as HTMLFormElement
    formEl.dispatchEvent(new Event('submit', { cancelable: true }))
    await w.vm.$nextTick()
    const saved = w.emitted('save')?.[0]?.[0] as Record<string, unknown>
    expect(saved.provider).toBe('openrouter')
    w.unmount()
  })

  it('edit form exposes temperature and max_tokens as numbers', async () => {
    const i18n = getI18n()
    i18n.global.locale.value = 'zh-CN'
    const w = mount(AIProviderForm, {
      props: {
        open: true,
        initial: {
          name: 'gateway', provider: 'openai', model: 'my-model',
          api_key: 'sk-internal-1234', temperature: 0.2, max_tokens: 1024,  // gitleaks:allow
        },
      },
      global: { plugins: [i18n] },
      attachTo: document.body,
    })
    await flushPromises()
    const temp = document.querySelector('#provider-temperature') as HTMLInputElement
    const tokens = document.querySelector('#provider-max-tokens') as HTMLInputElement
    expect(temp, '表单应提供 temperature 输入框').toBeTruthy()
    expect(tokens, '表单应提供 max_tokens 输入框').toBeTruthy()
    expect(temp.value).toBe('0.2')
    expect(tokens.value).toBe('1024')
    temp.value = '0.7'
    temp.dispatchEvent(new Event('input'))
    tokens.value = '2048'
    tokens.dispatchEvent(new Event('input'))
    await w.vm.$nextTick()
    const formEl = document.querySelector('form') as HTMLFormElement
    formEl.dispatchEvent(new Event('submit', { cancelable: true }))
    await w.vm.$nextTick()
    const saved = w.emitted('save')?.[0]?.[0] as Record<string, unknown>
    expect(saved.temperature).toBe(0.7)
    expect(saved.max_tokens).toBe(2048)
    w.unmount()
  })
})

describe('AIProviderForm — 提交前的必填校验', () => {
  it('空名称就地报错且不发出 save（不关弹窗）', async () => {
    const i18n = getI18n()
    i18n.global.locale.value = 'zh-CN'
    const w = mount(AIProviderForm, {
      props: { open: true },
      global: { plugins: [i18n] },
      attachTo: document.body,
    })
    await flushPromises()
    // 只填模型和密钥，名称留空。
    const model = document.querySelector('#provider-model') as HTMLInputElement
    model.value = 'gpt-4o-mini'
    model.dispatchEvent(new Event('input'))
    const key = document.querySelector('#provider-key') as HTMLInputElement
    key.value = 'sk-test-1234'
    key.dispatchEvent(new Event('input'))
    await w.vm.$nextTick()
    const formEl = document.querySelector('form') as HTMLFormElement
    formEl.dispatchEvent(new Event('submit', { cancelable: true }))
    await w.vm.$nextTick()
    expect(w.emitted('save')).toBeUndefined()
    expect(document.body.textContent).toContain('名称不能为空')
    w.unmount()
  })

  it('非 ollama 服务商缺密钥时就地报错', async () => {
    const i18n = getI18n()
    i18n.global.locale.value = 'zh-CN'
    const w = mount(AIProviderForm, {
      props: { open: true },
      global: { plugins: [i18n] },
      attachTo: document.body,
    })
    await flushPromises()
    const name = document.querySelector('#provider-name') as HTMLInputElement
    name.value = '主线'
    name.dispatchEvent(new Event('input'))
    await w.vm.$nextTick()
    const formEl = document.querySelector('form') as HTMLFormElement
    formEl.dispatchEvent(new Event('submit', { cancelable: true }))
    await w.vm.$nextTick()
    expect(w.emitted('save')).toBeUndefined()
    expect(document.body.textContent).toContain('非 Ollama 服务商需要 API 密钥')
    w.unmount()
  })

  it('ollama 不需要密钥', async () => {
    const i18n = getI18n()
    i18n.global.locale.value = 'zh-CN'
    const w = mount(AIProviderForm, {
      props: { open: true, initial: { name: 'local', provider: 'ollama', model: 'qwen2.5' } },
      global: { plugins: [i18n] },
      attachTo: document.body,
    })
    await flushPromises()
    const formEl = document.querySelector('form') as HTMLFormElement
    formEl.dispatchEvent(new Event('submit', { cancelable: true }))
    await w.vm.$nextTick()
    const saved = w.emitted('save')?.[0]?.[0] as Record<string, unknown>
    expect(saved?.provider).toBe('ollama')
    w.unmount()
  })

  it('编辑时留空 api_key 是合法的（表示沿用已存的那把）', async () => {
    // API 只发掩码后的 key，所以编辑回填的 api_key 永远是空的 ——
    // 后端把空 key 读作「保留已存的那把」。新建才必须填。
    const i18n = getI18n()
    i18n.global.locale.value = 'zh-CN'
    const w = mount(AIProviderForm, {
      props: {
        open: true,
        initial: {
          id: 7, name: '主线', provider: 'openai', model: 'gpt-4o-mini', api_key: '',
        },
      },
      global: { plugins: [i18n] },
      attachTo: document.body,
    })
    await flushPromises()
    const formEl = document.querySelector('form') as HTMLFormElement
    formEl.dispatchEvent(new Event('submit', { cancelable: true }))
    await w.vm.$nextTick()
    expect(w.emitted('save')).toBeTruthy()
    w.unmount()
  })
})

describe('AIProviderForm — 上下文窗口', () => {
  it('留空表示自动探测，提交 0', async () => {
    const i18n = getI18n()
    i18n.global.locale.value = 'zh-CN'
    const w = mount(AIProviderForm, {
      props: { open: true, initial: { name: 'x', provider: 'ollama', model: 'llama3' } },
      global: { plugins: [i18n] },
      attachTo: document.body,
    })
    await flushPromises()
    const formEl = document.querySelector('form') as HTMLFormElement
    formEl.dispatchEvent(new Event('submit', { cancelable: true }))
    await w.vm.$nextTick()
    const saved = w.emitted('save')?.[0]?.[0] as Record<string, unknown>
    expect(saved.context_window).toBe(0)
    w.unmount()
  })

  it('填了窗口就原样提交', async () => {
    const i18n = getI18n()
    i18n.global.locale.value = 'zh-CN'
    const w = mount(AIProviderForm, {
      props: { open: true, initial: { name: 'x', provider: 'ollama', model: 'llama3' } },
      global: { plugins: [i18n] },
      attachTo: document.body,
    })
    await flushPromises()
    const input = document.querySelector('#provider-context-window') as HTMLInputElement
    expect(input, '表单应提供上下文窗口输入').toBeTruthy()
    input.value = '32768'
    input.dispatchEvent(new Event('input'))
    await w.vm.$nextTick()
    const formEl = document.querySelector('form') as HTMLFormElement
    formEl.dispatchEvent(new Event('submit', { cancelable: true }))
    await w.vm.$nextTick()
    const saved = w.emitted('save')?.[0]?.[0] as Record<string, unknown>
    expect(saved.context_window).toBe(32768)
    w.unmount()
  })

  it('越界的窗口被拦住，弹窗不提交', async () => {
    const i18n = getI18n()
    i18n.global.locale.value = 'zh-CN'
    const w = mount(AIProviderForm, {
      props: { open: true, initial: { name: 'x', provider: 'ollama', model: 'llama3' } },
      global: { plugins: [i18n] },
      attachTo: document.body,
    })
    await flushPromises()
    const input = document.querySelector('#provider-context-window') as HTMLInputElement
    input.value = '64'
    input.dispatchEvent(new Event('input'))
    await w.vm.$nextTick()
    const formEl = document.querySelector('form') as HTMLFormElement
    formEl.dispatchEvent(new Event('submit', { cancelable: true }))
    await w.vm.$nextTick()
    expect(w.emitted('save')).toBeFalsy()
    w.unmount()
  })
})

describe('AIProviderForm — 高级参数 extra', () => {
  function mountForm(initial?: Record<string, unknown>) {
    const i18n = getI18n()
    i18n.global.locale.value = 'zh-CN'
    return mount(AIProviderForm, {
      props: { open: true, initial },
      global: { plugins: [i18n] },
      attachTo: document.body,
    })
  }

  function openExtra(w: Awaited<ReturnType<typeof mountForm>>) {
    const toggle = Array.from(document.querySelectorAll('button'))
      .find((b) => b.getAttribute('aria-controls') === 'provider-extra')
    expect(toggle, '表单应提供「高级参数」入口').toBeTruthy()
    toggle!.click()
    return w.vm.$nextTick()
  }

  function submit(w: Awaited<ReturnType<typeof mountForm>>) {
    const formEl = document.querySelector('form') as HTMLFormElement
    formEl.dispatchEvent(new Event('submit', { cancelable: true }))
    return w.vm.$nextTick()
  }

  it('没有入口时高级参数是收起来的（大多数模型不需要它）', async () => {
    const w = mountForm()
    await flushPromises()
    expect(document.querySelector('#provider-extra'), '默认不该展开').toBeNull()
    await openExtra(w)
    expect(document.querySelector('#provider-extra'), '点了就该展开').toBeTruthy()
    w.unmount()
  })

  it('编辑一个已配 extra 的模型时，入口本来就是打开的', async () => {
    const w = mountForm({
      name: 'x', provider: 'openai', model: 'm', api_key: 'k',
      extra: { top_p: 0.9 },
    })
    await flushPromises()
    const area = document.querySelector('#provider-extra') as HTMLTextAreaElement
    expect(area, '已配了 extra 就该展开 —— 否则读者看不见自己在改什么').toBeTruthy()
    expect(JSON.parse(area.value)).toEqual({ top_p: 0.9 })
    w.unmount()
  })

  it('提交时 extra 的值保持 JSON 原形状（浮点 / 数组 / 对象），不是字符串', async () => {
    const w = mountForm({ name: 'x', provider: 'openai', model: 'm', api_key: 'k' })
    await flushPromises()
    await openExtra(w)
    const area = document.querySelector('#provider-extra') as HTMLTextAreaElement
    area.value = '{"top_p": 0.9, "stop": ["END"], "thinking": {"type": "enabled"}}'
    area.dispatchEvent(new Event('input'))
    await w.vm.$nextTick()
    await submit(w)

    const saved = w.emitted('save')?.[0]?.[0] as Record<string, unknown>
    expect(saved.extra).toEqual({ top_p: 0.9, stop: ['END'], thinking: { type: 'enabled' } })
    w.unmount()
  })

  it('留空 = 不发任何额外参数', async () => {
    const w = mountForm({ name: 'x', provider: 'openai', model: 'm', api_key: 'k' })
    await flushPromises()
    await submit(w)
    const saved = w.emitted('save')?.[0]?.[0] as Record<string, unknown>
    expect(saved.extra).toEqual({})
    w.unmount()
  })

  it('JSON 解析失败时不提交、对话框不关，并就地说明', async () => {
    const w = mountForm({ name: 'x', provider: 'openai', model: 'm', api_key: 'k' })
    await flushPromises()
    await openExtra(w)
    const area = document.querySelector('#provider-extra') as HTMLTextAreaElement
    area.value = '{"top_p": 0.9,'
    area.dispatchEvent(new Event('input'))
    await w.vm.$nextTick()
    await submit(w)

    expect(w.emitted('save'), '半截 JSON 不能发出去').toBeUndefined()
    expect(w.emitted('update:open'), '对话框不能关 —— 读者得当场改').toBeUndefined()
    const alert = document.querySelector('[role="alert"]')
    expect(alert?.textContent ?? '').toContain('JSON')
    w.unmount()
  })

  it('数组不是对象：同样拒绝并说明', async () => {
    const w = mountForm({ name: 'x', provider: 'openai', model: 'm', api_key: 'k' })
    await flushPromises()
    await openExtra(w)
    const area = document.querySelector('#provider-extra') as HTMLTextAreaElement
    area.value = '[1, 2]'
    area.dispatchEvent(new Event('input'))
    await w.vm.$nextTick()
    await submit(w)

    expect(w.emitted('save'), '数组不是 extra 的形状').toBeUndefined()
    expect(document.querySelector('[role="alert"]')?.textContent ?? '').toContain('对象')
    w.unmount()
  })
})
