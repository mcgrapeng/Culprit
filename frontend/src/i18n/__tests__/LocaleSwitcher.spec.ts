import { describe, expect, it } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import LocaleSwitcher from '@/i18n/LocaleSwitcher.vue'
import { getI18n } from '@/i18n'

// `setLocale` writes through the `getI18n()` singleton, so the component and the
// switch must share one instance — exactly what `main.ts` installs. A locally
// created i18n here would leave `aria-pressed` bound to an instance that nothing
// ever mutates, and the click would silently not register.
function mountSwitcher() {
  const i18n = getI18n()
  // The singleton outlives each test; rewind so `mountSwitcher` is order-independent.
  i18n.global.locale.value = 'zh-CN'
  return mount(LocaleSwitcher, { global: { plugins: [i18n] } })
}

describe('LocaleSwitcher', () => {
  it('renders both language options', () => {
    const w = mountSwitcher()
    expect(w.text()).toContain('中文')
    expect(w.text()).toContain('EN')
  })

  it('marks the active language with aria-pressed', async () => {
    const w = mountSwitcher()
    const [zh, enBtn] = w.findAll('button')
    expect(zh.attributes('aria-pressed')).toBe('true')
    expect(enBtn.attributes('aria-pressed')).toBe('false')
    await enBtn.trigger('click')
    await w.vm.$nextTick()
    expect(w.findAll('button')[1].attributes('aria-pressed')).toBe('true')
  })

  it('exposes an accessible name on the group', () => {
    const w = mountSwitcher()
    expect(w.find('[role="group"]').attributes('aria-label')).toBeTruthy()
  })

  // 轨态（桌面侧栏恒为轨态）：两枚分段按钮塞不进 52px 的轨，所以只留
  // 一枚图标按钮 —— 它是**动作**（切到另一门语言），不是一组选项。
  it('轨态只留一枚按钮，且名字说明会切到哪一门', () => {
    const w = mount(LocaleSwitcher, { props: { collapsed: true }, global: { plugins: [getI18n()] } })
    const buttons = w.findAll('button')
    expect(buttons.length, '轨态应当只有一枚按钮').toBe(1)
    // 名字是「语言 — EN」：说明的是**点了会切到哪一门**，不是「这是一个
    // 语言选择器」—— 轨里只有一枚按钮，它是动作。
    expect(buttons[0].attributes('aria-label')).toContain('EN')
  })

  it('轨态那枚按钮点了就切到另一门语言', async () => {
    const i18n = getI18n()
    i18n.global.locale.value = 'zh-CN'
    const w = mount(LocaleSwitcher, { props: { collapsed: true }, global: { plugins: [i18n] } })
    await w.find('button').trigger('click')
    await flushPromises()
    expect(i18n.global.locale.value).toBe('en-US')
  })

  // 轨态按钮上的短标签要说清「现在读的是哪一门」—— 不展开也知道状态。
  it('轨态按钮上标着当前这一门语言', async () => {
    const i18n = getI18n()
    i18n.global.locale.value = 'zh-CN'
    const w = mount(LocaleSwitcher, { props: { collapsed: true }, global: { plugins: [i18n] } })
    expect(w.text()).toContain('中')
    i18n.global.locale.value = 'en-US'
    await w.vm.$nextTick()
    expect(w.text()).toContain('EN')
  })
})
