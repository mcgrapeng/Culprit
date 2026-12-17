/**
 * Tooltip 的行为契约。
 *
 * 这个组件是从原生 `title=` 换过来的，而换的时候有一个坑值得守着：
 * reka 的 `TooltipRoot` / `TooltipTrigger` 无条件 `injectTooltipProviderContext()`，
 * 那个 inject **没有 fallback**（缺 provider 直接 throw）。而 LogViewer 是被
 * 直接 `mount()` 的（不经过 App.vue），所以 Provider 必须住在组件自己里面 ——
 * 挪到 App.vue 会让 92 个测试文件里每一个挂载日志面板的用例都抛。
 */
import { afterEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { defineComponent, h } from 'vue'
import { TooltipProvider } from 'reka-ui'
import { Tooltip } from '../tooltip'

const Harness = defineComponent({
  props: { content: { type: String, default: '' } },
  setup(props) {
    return () =>
      h(Tooltip, { content: props.content }, {
        trigger: () => h('button', { 'aria-label': 'toggle' }, 'btn'),
      })
  },
})

/**
 * 两个按钮共用一个 Provider —— 工具栏的真实形状。
 *
 * `standalone: false` 让两枚都不自建 Provider（每枚自建 = 各自一个
 * `isOpenDelayed`，而 `TooltipRoot.onTriggerEnter` 读的正是它）。
 */
const SharedHarness = defineComponent({
  setup() {
    return () =>
      h(TooltipProvider, { delayDuration: 400, skipDelayDuration: 300 }, {
        default: () => [
          h(Tooltip, { content: 'first', standalone: false }, {
            trigger: () => h('button', { 'aria-label': 'first' }, 'one'),
          }),
          h(Tooltip, { content: 'second', standalone: false }, {
            trigger: () => h('button', { 'aria-label': 'second' }, 'two'),
          }),
        ],
      })
  },
})

function triggerOf(w: ReturnType<typeof mount>) {
  return w.find('button')
}

/**
 * 当前渲染在 body 里的 tooltip 文本。
 *
 * **不能查 `document.body.innerHTML` 里有没有那个词。** 触发器的
 * `aria-label` 与 tooltip 的 `content` 是同一个字符串（它们本来就说同一件事），
 * 所以 `toContain('first')` 会命中**按钮属性**而不是 tooltip —— 断言恒真，
 * tooltip 根本没渲染也照旧通过。查 `[role="tooltip"]` 元素才是在问「气泡
 * 有没有真的出现」。
 */
function tooltipTexts(): string[] {
  return [...document.querySelectorAll('[role="tooltip"]')]
    .map((el) => el.textContent?.trim() ?? '')
}

// tooltip 是 teleport 到 body 的，而用例不 unmount 的话上一条留下的内容还在
// body 里 —— 下一条查「有没有渲染 tooltip」就会看到别人的。
//
// **不能直接 `document.body.innerHTML = ''`。** Vue 自己的节点被从 DOM 树上
// 抽走之后，它下一次 patch 会对一个已经不在的父节点调 `insertBefore`
// （实测：`TypeError: Cannot read properties of null (reading 'insertBefore')`，
// 报在 runtime-core 的 processCommentNode）。unmount 让 Vue 自己拆 teleport。
const mounted: Array<ReturnType<typeof mount>> = []

function mountHarness(content: string) {
  const w = mount(Harness, { props: { content }, attachTo: document.body })
  mounted.push(w)
  return w
}

afterEach(() => {
  while (mounted.length) mounted.pop()?.unmount()
})

describe('Tooltip', () => {
  it('mounts without an outer provider', () => {
    // 没有这一条，Provider 一旦被挪走，这里就是 `Injection ... not found`。
    const w = mountHarness('tip')
    expect(triggerOf(w).exists()).toBe(true)
  })

  it('does not wrap the trigger in an extra element', () => {
    // `as-child`：包一层会让工具栏的 flex 多出一个匿名盒子，`[&_svg]`
    // 之类的选择器也会失效。
    const w = mountHarness('tip')
    expect(triggerOf(w).element.parentElement?.tagName).toBe('DIV')
    expect(w.findAll('button')).toHaveLength(1)
  })

  it('opens on pointer hover after the delay', async () => {
    const w = mountHarness('tip text')
    await triggerOf(w).trigger('pointermove', { pointerType: 'mouse' })
    // 首枚等 delayDuration（400ms）—— 掠过工具栏不该弹出一排说明。
    await new Promise((r) => setTimeout(r, 500))
    expect(document.body.innerHTML).toContain('tip text')
  })

  it('opens immediately on keyboard focus', async () => {
    const w = mountHarness('tip text')
    await triggerOf(w).trigger('focus')
    await w.vm.$nextTick()
    expect(document.body.innerHTML).toContain('tip text')
  })

  it('renders no tooltip wiring when the label is empty', async () => {
    const w = mountHarness('')
    await triggerOf(w).trigger('focus')
    await w.vm.$nextTick()
    // 空内容时触发器不能挂着 `aria-describedby`：那会指向一个永远不渲染的
    // 节点，读屏会去念它。查属性而不是查 HTML 子串（模板注释里就写着
    // tooltip-content 这个词）。
    expect(triggerOf(w).attributes('aria-describedby')).toBeUndefined()
    expect(document.querySelector('[role="tooltip"]')).toBeNull()
  })

  it('standalone=false 用的是外层 Provider —— 第二枚瞬开', async () => {
    // 自建 Provider 时 `isOpenDelayed` 是那枚按钮自己的（reka-ui/dist/Tooltip/
    // TooltipProvider.js:51），而 `TooltipRoot.onTriggerEnter` 读的正是它
    // （TooltipRoot.js:99）—— 所以「首枚延迟、后续瞬开」从来没生效过：工具栏上
    // 9 枚按钮 = 9 个互不相干的 isOpenDelayed。这条守的是改完之后两枚确实共用
    // 一个：第二枚在 skipDelayDuration 窗口内零延迟出现。
    const w = mount(SharedHarness, { attachTo: document.body })
    mounted.push(w)
    const buttons = w.findAll('button')
    expect(buttons).toHaveLength(2)

    // 首枚：等 delayDuration（400ms）。
    await buttons[0]!.trigger('pointermove', { pointerType: 'mouse' })
    await new Promise((r) => setTimeout(r, 500))
    expect(tooltipTexts()).toContain('first')

    // 第二枚：**不睡**就该在。首枚开着时 Provider 的 `onOpen` 已把
    // `isOpenDelayed` 置 false，所以 `onTriggerEnter` 走的是 `handleOpen()`
    // 而不是 `handleDelayedOpen()` —— 零延迟。
    //
    // 这里**不发 pointerleave**：`disableHoverableContent` 默认 false，所以
    // `onTriggerLeave` 只 `clearTimer()`、不关（TooltipTrigger.js:68 →
    // TooltipRoot.js:113），而 `onClose` 才是把窗口置回 true 的那个。不发
    // pointerleave 才是「首枚还开着时移向第二枚」的真实形状。
    await buttons[1]!.trigger('pointermove', { pointerType: 'mouse' })
    await w.vm.$nextTick()
    expect(tooltipTexts()).toContain('second')
  })

  it('自建 Provider 的两枚不共享窗口 —— 改之前的形状（回归参照）', async () => {
    // 这条是反面参照：两枚各自 standalone（默认 true）时，第二枚照旧等满
    // 400ms。把它留在测试里，是为了下一个人改 `standalone` 默认值或把 Provider
    // 挪走时，看得到「共享」与「不共享」的实际差别 —— 而不是只看到一个通过。
    const Independent = defineComponent({
      setup() {
        return () => [
          h(Tooltip, { content: 'solo-first' }, {
            trigger: () => h('button', { 'aria-label': 'solo-first' }, 'one'),
          }),
          h(Tooltip, { content: 'solo-second' }, {
            trigger: () => h('button', { 'aria-label': 'solo-second' }, 'two'),
          }),
        ]
      },
    })
    const w = mount(Independent, { attachTo: document.body })
    mounted.push(w)
    const buttons = w.findAll('button')

    await buttons[0]!.trigger('pointermove', { pointerType: 'mouse' })
    await new Promise((r) => setTimeout(r, 500))
    expect(tooltipTexts()).toContain('solo-first')

    // 第二枚不睡就**不在** —— 它有自己的 isOpenDelayed（true）。
    await buttons[1]!.trigger('pointermove', { pointerType: 'mouse' })
    await w.vm.$nextTick()
    expect(tooltipTexts()).not.toContain('solo-second')
  })
})
