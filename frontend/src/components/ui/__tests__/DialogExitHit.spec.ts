/**
 * 浮层退场期间不吞点击（02-P2-15）。
 *
 * reka 的 Presence 在 animationend 前保持挂载：Esc 关掉对话框 / Sheet 之后
 * 的 150ms 里，遮罩与面板本体若仍是 `pointer-events: auto`，读者接下来的
 * 那一次点击（点日志行、点按钮）会落空 —— 「点不动、卡了一下」。
 * `data-[state=closed]:pointer-events-none` 让退场中的浮层立即让出命中。
 */
import { describe, expect, it } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import Dialog from '@/components/ui/dialog/Dialog.vue'
import DialogContent from '@/components/ui/dialog/DialogContent.vue'
import Sheet from '@/components/ui/sheet/Sheet.vue'
import SheetContent from '@/components/ui/sheet/SheetContent.vue'

const NO_SWALLOW = 'data-[state=closed]:pointer-events-none'

describe('浮层退场期不吞点击', () => {
  it('Dialog 的遮罩与本体都在 closed 态让出命中', async () => {
    const w = mount(Dialog, {
      props: { open: true },
      slots: { default: '<DialogContent />' },
      global: { components: { DialogContent } },
      attachTo: document.body,
    })
    await flushPromises()
    // teleport 到 body —— 只能在 document 上查。
    const overlay = document.querySelector('[class*="overlay-scrim"]')
    expect(overlay, '遮罩没渲染').not.toBeNull()
    expect(overlay!.classList.contains(NO_SWALLOW)).toBe(true)

    const content = document.querySelector('[role="dialog"]')
    expect(content, '面板本体没渲染').not.toBeNull()
    expect(content!.classList.contains(NO_SWALLOW)).toBe(true)
    w.unmount()
    document.body.innerHTML = ''
  })

  it('Sheet 的遮罩与本体都在 closed 态让出命中', async () => {
    const w = mount(Sheet, {
      props: { open: true },
      slots: { default: '<SheetContent side="right" />' },
      global: { components: { SheetContent } },
      attachTo: document.body,
    })
    await flushPromises()
    const overlay = document.querySelector('[class*="overlay-scrim"]')
    expect(overlay, '遮罩没渲染').not.toBeNull()
    expect(overlay!.classList.contains(NO_SWALLOW)).toBe(true)

    const content = document.querySelector('[role="dialog"]')
    expect(content, '面板本体没渲染').not.toBeNull()
    expect(content!.classList.contains(NO_SWALLOW)).toBe(true)
    w.unmount()
    document.body.innerHTML = ''
  })
})
