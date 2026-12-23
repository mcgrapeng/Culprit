import { describe, expect, it } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { Sheet, SheetContent, SheetTitle, SheetDescription } from '../sheet'
import { getI18n } from '@/i18n'

describe('SheetContent 无障碍', () => {
  it('右上角图标关闭按钮带有可读 aria-label，不成为无名按钮', async () => {
    const w = mount(Sheet, {
      props: { open: true },
      slots: { default: `<SheetContent><SheetTitle>标题</SheetTitle><SheetDescription>说明</SheetDescription></SheetContent>` },
      global: { plugins: [getI18n()], components: { SheetContent, SheetTitle, SheetDescription } },
      attachTo: document.body,
    })
    await flushPromises()
    const close = Array.from(document.querySelectorAll('[role="dialog"] button'))
      .find((b) => b.querySelector('.sr-only'))
    expect(close, '关闭按钮必须有 sr-only 文本').toBeTruthy()
    expect(close?.querySelector('.sr-only')?.textContent?.trim().length).toBeGreaterThan(0)
    w.unmount()
  })

  it('关闭按钮文案可本地化，不再把英文 Close 写死', async () => {
    const w = mount(Sheet, {
      props: { open: true },
      slots: { default: `<SheetContent close-label="关闭"><SheetTitle>标题</SheetTitle><SheetDescription>说明</SheetDescription></SheetContent>` },
      global: { plugins: [getI18n()], components: { SheetContent, SheetTitle, SheetDescription } },
      attachTo: document.body,
    })
    await flushPromises()
    const close = Array.from(document.querySelectorAll('[role="dialog"] button'))
      .find((b) => b.querySelector('.sr-only'))
    expect(close?.querySelector('.sr-only')?.textContent?.trim()).toBe('关闭')
    w.unmount()
    document.body.innerHTML = ''
  })
})
