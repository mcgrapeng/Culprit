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
