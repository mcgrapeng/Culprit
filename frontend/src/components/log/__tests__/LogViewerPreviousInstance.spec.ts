import { beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import LogViewer from '../LogViewer.vue'
import { getI18n } from '@/i18n'

// 「上一个实例」的入口 —— 读崩溃前那一轮的日志。
//
// 三件事必须成立：
//   1. **只在容器重启过时出现。** 没重启过就没有上一轮 —— 一个永远读不出
//      东西的开关比没有开关更糟（读者会以为它坏了，或以为集群有问题）。
//   2. **它是一个状态。** 开着的时候要看得出来（aria-pressed + 高亮），
//      状态栏也要说清「你在看上一轮」—— 两个实例的行长得一模一样。
//   3. **切换要发出事件。** 组件自己不读数据，它只报告读者的意图。

beforeEach(() => {
  sessionStorage.clear()
})

function mountViewer(props: Record<string, unknown> = {}) {
  return mount(LogViewer, {
    props: {
      lines: [],
      namespace: 'ns',
      podName: 'pod',
      autoFollow: true,
      streaming: true,
      ...props,
    },
    global: { plugins: [getI18n()] },
    attachTo: document.body,
  })
}

/** The toolbar button — found by its accessible role and pressed state, not
 *  by a test-only attribute. */
function previousButton(w: ReturnType<typeof mountViewer>) {
  return w.findAll('button').find((b) =>
    b.attributes('aria-pressed') !== undefined &&
    (b.text().includes('Previous') || b.text().includes('上一轮')),
  )
}

describe('LogViewer — 上一个实例的入口', () => {
  it('容器重启过时才有这个入口', () => {
    const w = mountViewer({ hasRestarts: true })
    expect(previousButton(w)).toBeTruthy()
  })

  it('没重启过就没有 —— 不给读者一个读不出东西的开关', () => {
    const w = mountViewer({ hasRestarts: false })
    expect(previousButton(w)).toBeFalsy()
  })

  it('不知道有没有重启过时也不显示（保守）', () => {
    // null = 调用方还没加载出来。此时显示入口，读者点下去只会得到
    // 「没有上一轮」—— 那是一条假失败。
    const w = mountViewer({ hasRestarts: null })
    expect(previousButton(w)).toBeFalsy()
  })

  it('切换时发出事件，把读者的意图报给上层', async () => {
    const w = mountViewer({ hasRestarts: true, previousInstance: false })
    await previousButton(w)!.trigger('click')
    expect(w.emitted('update:previous-instance')).toEqual([[true]])
  })

  it('开着的时候看得出来（aria-pressed + 状态栏）', () => {
    const w = mountViewer({ hasRestarts: true, previousInstance: true })
    expect(previousButton(w)!.attributes('aria-pressed')).toBe('true')
    // 状态栏也要说 —— 两个实例的行长得一模一样，读者必须一眼知道自己在
    // 看哪一轮，否则他会以为服务现在就这样。
    expect(w.text()).toContain('previous instance')
  })

  it('没开的时候状态栏不说「上一轮」', () => {
    const w = mountViewer({ hasRestarts: true, previousInstance: false })
    expect(w.text()).not.toContain('previous instance')
  })

  it('「没有上一轮」不是断流 —— 不给「重试」按钮', () => {
    // 重试不会让一个从没重启过的容器长出上一轮。给「重试」等于骗人：
    // 读者会点，然后看到同一个答案。
    const w = mountViewer({
      hasRestarts: true,
      previousInstance: true,
      noPreviousInstance: true,
      error: '这个容器从未重启过',
    })
    const labels = w.findAll('button').map((b) => b.text())
    expect(labels.some((l) => /retry|重试/i.test(l))).toBe(false)
  })
})
