/**
 * Dialog 关闭后焦点回到触发器（03-P3-4 回归守卫）。
 *
 * 焦点陷阱与「关回触发点」全靠 reka-ui 的默认行为（DialogContent 没有显式
 * 传 `onCloseAutoFocus`），而仓库里没有任何 activeElement 回归断言 ——
 * reka 升级改了 FocusScope 默认、或有人给 DialogContent 加 `:modal="false"`
 * 之后，⌘K 关掉焦点落到 body，键盘用户的下一次 Tab 从头开始，测试不会红。
 */
import { describe, expect, it } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { nextTick } from 'vue'
import Dialog from '@/components/ui/dialog/Dialog.vue'
import DialogContent from '@/components/ui/dialog/DialogContent.vue'
import { getI18n } from '@/i18n'

const i18n = getI18n()

/** 等 reka 的 FocusScope 把焦点安置完（它有一串 nextTick / rAF）。 */
async function settleFocus() {
  await flushPromises()
  await nextTick()
  await new Promise((r) => setTimeout(r, 0))
  await flushPromises()
}

describe('Dialog 焦点回归', () => {
  it('打开时焦点在对话框里，关闭后回到触发按钮', async () => {
    const trigger = document.createElement('button')
    trigger.textContent = '打开'
    document.body.appendChild(trigger)
    trigger.focus()
    expect(document.activeElement).toBe(trigger)

    const w = mount(Dialog, {
      props: { open: false },
      slots: {
        default: `<DialogContent><button id="inside">里面</button></DialogContent>`,
      },
      global: { components: { DialogContent }, plugins: [i18n] },
      attachTo: document.body,
    })
    await settleFocus()

    await w.setProps({ open: true })
    await settleFocus()
    const content = document.querySelector('[role="dialog"]')
    expect(content, '对话框没渲染').not.toBeNull()
    expect(content!.contains(document.activeElement), '打开时焦点不在对话框里').toBe(true)

    await w.setProps({ open: false })
    await settleFocus()
    expect(document.activeElement, '关闭后焦点没回到触发按钮').toBe(trigger)

    w.unmount()
    trigger.remove()
    document.body.innerHTML = ''
  })

  it('关闭按钮不留下焦点环给鼠标用户（focus-visible 而非 focus）', async () => {
    const w = mount(Dialog, {
      props: { open: true },
      slots: { default: '<DialogContent />' },
      global: { components: { DialogContent }, plugins: [i18n] },
      attachTo: document.body,
    })
    await settleFocus()
    const closeBtn = document.querySelector('[role="dialog"] button') as HTMLButtonElement
    expect(closeBtn, '关闭按钮没渲染').not.toBeNull()
    // 类名里的约定：focus-visible:outline-none focus-visible:ring-2 —— 鼠标
    // 点击（:focus-visible 不成立）不留环，键盘 Tab 才有。
    expect(closeBtn.className).toContain('focus-visible:ring-2')
    w.unmount()
    document.body.innerHTML = ''
  })

  it('关闭按钮文案可本地化（默认 Close 保持兼容）', async () => {
    const w = mount(Dialog, {
      props: { open: true },
      slots: { default: '<DialogContent close-label="关闭" />' },
      global: { components: { DialogContent }, plugins: [i18n] },
      attachTo: document.body,
    })
    await settleFocus()
    const close = document.querySelector('[role="dialog"] button .sr-only')
    expect(close?.textContent?.trim()).toBe('关闭')
    w.unmount()
    document.body.innerHTML = ''
  })
})
