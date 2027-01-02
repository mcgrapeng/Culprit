/**
 * 命中计数 n/N 的行为契约：高亮只解决「看到」，十几处命中要能「走完」。
 */
import { beforeEach, describe, it, expect, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import LogViewer from '../LogViewer.vue'
import type { LogLineOut } from '@/api/types'
import { getI18n } from '@/i18n'

const i18n = getI18n()

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
  sessionStorage.clear()
})

function line(content: string, severity: LogLineOut['severity'] = 'info', container = 'main'): LogLineOut {
  return { timestamp: '2026-01-01T00:00:00Z', severity, container, content }
}

function mountLines() {
  return mount(LogViewer, {
    props: {
      lines: [
        line('timeout at a'),
        line('other'),
        line('timeout at b'),
        line('noise'),
        line('timeout at c'),
      ],
      unreadCount: 0,
    },
    global: { plugins: [i18n] },
  })
}

async function flushSearch(wrapper: ReturnType<typeof mount>) {
  await new Promise((r) => setTimeout(r, 140))
  await wrapper.vm.$nextTick()
}

function counter(wrapper: ReturnType<typeof mount>): string {
  return wrapper.findAll('div[role="status"]')
    .map((d) => d.text())
    .find((t) => /\d+\/\d+|–\/\d+/.test(t)) ?? ''
}

function hitButton(wrapper: ReturnType<typeof mount>, label: string) {
  return wrapper.findAll('button').find((b) => b.attributes('aria-label') === label)
}

describe('LogViewer 命中计数与跳转', () => {
  it('搜完即报「共几处」，走一处数一处', async () => {
    const w = mountLines()
    await w.find('input[aria-label="过滤日志"]').setValue('timeout')
    await flushSearch(w)
    expect(counter(w)).toContain('–/3')

    await hitButton(w, '下一处命中')!.trigger('click')
    expect(counter(w)).toContain('1/3')
    await hitButton(w, '下一处命中')!.trigger('click')
    expect(counter(w)).toContain('2/3')
    w.unmount()
  })

  it('到头环绕（n 走完回到 1，N 从 1 退到最后一处）', async () => {
    const w = mountLines()
    await w.find('input[aria-label="过滤日志"]').setValue('timeout')
    await flushSearch(w)
    const next = hitButton(w, '下一处命中')!
    const prev = hitButton(w, '上一处命中')!
    await next.trigger('click')
    await next.trigger('click')
    await next.trigger('click') // 3/3
    expect(counter(w)).toContain('3/3')
    await next.trigger('click') // 环绕
    expect(counter(w)).toContain('1/3')
    await prev.trigger('click') // 反向环绕
    expect(counter(w)).toContain('3/3')
    w.unmount()
  })

  it('没有文本条件（只有 level: 等字段）不显示命中计数', async () => {
    const w = mountLines()
    await w.find('input[aria-label="过滤日志"]').setValue('level:info')
    await flushSearch(w)
    expect(counter(w)).toBe('')
    w.unmount()
  })

  it('查询变了，旧的「第 n 处」作废', async () => {
    const w = mountLines()
    const input = w.find('input[aria-label="过滤日志"]')
    await input.setValue('timeout')
    await flushSearch(w)
    await hitButton(w, '下一处命中')!.trigger('click')
    expect(counter(w)).toContain('1/3')
    await input.setValue('timeout at b')
    await flushSearch(w)
    expect(counter(w)).toContain('–/1')
    w.unmount()
  })
})

describe('LogViewer — 搜索高亮不破坏 HTML 实体', () => {
  function mountSpecial() {
    return mount(LogViewer, {
      props: {
        lines: [
          line('\x1b[31mfault <x> & amp\x1b[0m', 'error'),
          line('a & b "q"'),
        ],
        unreadCount: 0,
      },
      global: { plugins: [i18n] },
    })
  }

  it('搜 lt / amp 只在真实文本上高亮，不拆坏 &lt; / &amp; 实体', async () => {
    const w = mountSpecial()
    const input = w.find('input[aria-label="过滤日志"]')
    await input.setValue('lt')
    await flushSearch(w)
    expect(w.findAll('mark').map((m) => m.text())).toEqual(['lt'])
    expect(w.text()).toContain('fault <x> & amp')
    expect(w.html()).not.toContain('&<mark')

    await input.setValue('amp')
    await flushSearch(w)
    expect(w.findAll('mark').map((m) => m.text())).toEqual(['amp'])
    expect(w.text()).toContain('fault <x> & amp')
    w.unmount()
  })

  it('搜 < 仍高亮真实的尖括号字符', async () => {
    const w = mountSpecial()
    const input = w.find('input[aria-label="过滤日志"]')
    await input.setValue('<')
    await flushSearch(w)
    expect(w.findAll('mark').map((m) => m.text())).toEqual(['<'])
    expect(w.text()).toContain('fault <x> & amp')
    w.unmount()
  })
})

describe('时间直方图（「尖峰在哪一分钟」）', () => {
  it('有行就有直方图，空行就不渲染', async () => {
    const withLines = mount(LogViewer, {
      props: { lines: [line('a'), line('b')] },
      global: { plugins: [i18n] },
    })
    expect(withLines.find('[role="img"]').exists()).toBe(true)

    const empty = mount(LogViewer, {
      props: { lines: [] },
      global: { plugins: [i18n] },
    })
    expect(empty.find('[role="img"]').exists()).toBe(false)
  })

  it('渲染的桶数跟着时间跨度，且每根柱带 data-histogram-bucket', async () => {
    const rows = Array.from({ length: 6 }, (_, i) => ({
      timestamp: `2026-01-01T00:0${i}:00Z`,
      content: `line ${i}`,
      container: 'web',
      severity: i % 3 === 0 ? 'error' : 'info',
    })) as LogLineOut[]
    const w = mount(LogViewer, {
      props: { lines: rows },
      global: { plugins: [i18n] },
    })
    const bars = w.findAll('[data-histogram-bucket]')
    expect(bars.length).toBeGreaterThan(1)
    // 错误段用 fill-error 叠在柱底，且不是每根柱都有。
    const errRects = w.findAll('rect.fill-error')
    expect(errRects.length).toBeGreaterThan(0)
    expect(errRects.length).toBeLessThanOrEqual(bars.length)
  })
})

describe('查询框自动补全', () => {
  function jsonLines() {
    return [
      { timestamp: '2026-01-01T00:00:01Z', content: JSON.stringify({ result: 'success', status: 200 }), container: 'app', severity: 'info' },
      { timestamp: '2026-01-01T00:00:02Z', content: JSON.stringify({ result: 'failure', status: 500 }), container: 'app', severity: 'error' },
    ] as never
  }

  async function type(w: ReturnType<typeof mount>, text: string) {
    const input = w.find('input[aria-label]')
    await input.setValue(text)
    await input.trigger('input')
    // 把光标放到末尾（happy-dom 的 setValue 不会设 selectionStart）。
    const el = input.element as HTMLInputElement
    el.setSelectionRange(text.length, text.length)
    await input.trigger('input')
    return input
  }

  it('敲 `res` 弹出字段候选，方向键走、Tab 接受、只改那一个 token', async () => {
    const w = mount(LogViewer, { props: { lines: jsonLines() }, global: { plugins: [i18n] } })
    const input = await type(w, 'res')
    const opts = w.findAll('[role="option"]')
    expect(opts.length).toBeGreaterThan(0)
    expect(opts[0]!.text()).toContain('result')

    await input.trigger('keydown', { key: 'Tab' })
    await w.vm.$nextTick()
    expect((input.element as HTMLInputElement).value).toContain('result=')
  })

  it('Esc 关掉候选面板，不清空输入', async () => {
    const w = mount(LogViewer, { props: { lines: jsonLines() }, global: { plugins: [i18n] } })
    const input = await type(w, 'res')
    expect(w.findAll('[role="option"]').length).toBeGreaterThan(0)
    await input.trigger('keydown', { key: 'Escape' })
    await w.vm.$nextTick()
    expect(w.findAll('[role="option"]').length).toBe(0)
    expect((input.element as HTMLInputElement).value).toBe('res')
  })

  it('没有 JSON 字段的纯文本日志不出字段候选', async () => {
    const w = mount(LogViewer, { props: { lines: [line('plain text')] }, global: { plugins: [i18n] } })
    await type(w, 'result')
    const opts = w.findAll('[role="option"]')
    expect(opts.length).toBe(0)
  })

  it('补全的候选不跟着搜索走 —— 否则它会自我削弱', async () => {
    // 读者输入 `res` 时，搜索条件已经变成 `res` —— 而带 `result` 字段的
    // 那两行不含 `res`。若候选按**当前上下文**算，打得越对候选越少：
    // `result` 会在读者打出 `res` 的那一刻消失。
    //
    // 所以补全看的是**全部行**，而芯片看的是当前上下文。
    const w = mount(LogViewer, { props: { lines: jsonLines() }, global: { plugins: [i18n] } })
    const input = await type(w, 'res')
    expect(w.findAll('[role="option"]').length).toBeGreaterThan(0)
    expect(w.findAll('[role="option"]')[0]!.text()).toContain('result')
    // 芯片那边跟着当前上下文走：这批行的 `result` 字段还在（两行都有），
    // 但芯片的「种类数」已经是当前上下文的取值种数（2 —— success/failure）。
    expect(w.find('[data-field-chip="result"]').exists()).toBe(true)
  })
})
