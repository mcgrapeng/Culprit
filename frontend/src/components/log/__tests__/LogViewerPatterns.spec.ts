/**
 * 实时面板的**模式聚类** —— 三界面能力差的最后一块。
 *
 * 这三条守的是「与另两页同一口径」：口径不一致就是缺陷。
 */
import { afterEach, beforeEach, describe, it, expect } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import LogViewer from '../LogViewer.vue'
import type { LogLineOut } from '@/api/types'
import { getI18n } from '@/i18n'

const i18n = getI18n()

// 对话框与菜单都 teleport 到 body：不卸载的话上一个用例的面板会留在
// `document.body` 里，下一个用例的断言就骂到了别人身上（实测过）。
enableAutoUnmount(afterEach)

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
  sessionStorage.clear()
})

function line(
  content: string,
  severity: LogLineOut['severity'] = 'info',
  container = 'main',
): LogLineOut {
  return { timestamp: '2026-01-01T00:00:00Z', severity, container, content }
}

function mountLines(lines: LogLineOut[]) {
  return mount(LogViewer, {
    props: { lines, unreadCount: 0 },
    global: { plugins: [i18n] },
    // 跳转要走真实的滚动容器：不挂到文档上，`scrollTop` 写不进去，
    // `revealGroup` 的落点也就无从验证。
    attachTo: document.body,
  })
}

/**
 * 打开「⋯」菜单里的模式面板。
 *
 * 菜单内容 teleport 到 body（reka-ui 的 PopoverContent），所以要去
 * `document` 里找 —— 而且它是个异步组件，得先 `flushPromises`。
 */
async function openPatternDialog(w: ReturnType<typeof mount>) {
  await w.find('button[aria-label="更多"]').trigger('click')
  await w.vm.$nextTick()
  await flushPromises()
  await w.vm.$nextTick()
  const entry = [...document.querySelectorAll('button')]
    .find((b) => b.getAttribute('aria-label') === '日志模式')
  expect(entry, '「⋯」菜单里要有模式聚类入口').toBeTruthy()
  entry!.click()
  await flushPromises()
  await w.vm.$nextTick()
}

/** 对话框内容也在 body 里。 */
function dialogText(): string {
  return document.body.textContent ?? ''
}

/** 对话框里所有 button（含 aria-label）。 */
function dialogButtons(): HTMLButtonElement[] {
  return [...document.querySelectorAll('button')] as HTMLButtonElement[]
}

describe('实时面板的模式聚类', () => {
  it('把同一形态的行聚合到一条模板，页脚报「共 N 类」', async () => {
    const w = mountLines([
      line('connect to 10.0.0.1:80 refused after 12ms'),
      line('connect to 10.0.0.2:80 refused after 34ms'),
      line('health check ok'),
    ])
    await openPatternDialog(w)
    const text = dialogText()
    expect(text, '两条 refuseds 该合成一条模板').toContain('connect to <IP>:<N> refused after <N>')
    // 计数与模板总数都报出来。
    expect(text).toMatch(/2 行/)
  })

  it('模板只看**当前可见的行** —— 筛选收窄之后模板跟着变', async () => {
    const w = mountLines([
      line('connect to 10.0.0.1:80 refused'),
      line('health check ok'),
    ])
    await w.find('input[aria-label="过滤日志"]').setValue('health')
    await new Promise((r) => setTimeout(r, 140))
    await w.vm.$nextTick()
    await openPatternDialog(w)
    const text = dialogText()
    expect(text).toContain('health check ok')
    expect(text, '被筛掉的那一类不该还在').not.toContain('refused')
  })

  it('「只看这一类」把模板的固定片段写成查询条件（占位符不进查询）', async () => {
    const w = mountLines([
      line('connect to 10.0.0.1:80 refused'),
      line('health check ok'),
    ])
    await openPatternDialog(w)
    const include = dialogButtons()
      .find((b) => (b.getAttribute('aria-label') ?? '').includes('只看这一类'))
    include!.click()
    await w.vm.$nextTick()
    const input = w.find('input[aria-label="过滤日志"]').element as HTMLInputElement
    expect(input.value, '<IP> 是变量，不能写进查询').not.toContain('<IP>')
    expect(input.value).toContain('"connect to"')
  })

  it('「排除这一类」写的是带 `-` 的条件', async () => {
    const w = mountLines([
      line('connect to 10.0.0.1:80 refused'),
      line('health check ok'),
    ])
    await openPatternDialog(w)
    const exclude = dialogButtons()
      .find((b) => (b.getAttribute('aria-label') ?? '').includes('排除这一类'))
    exclude!.click()
    await w.vm.$nextTick()
    const input = w.find('input[aria-label="过滤日志"]').element as HTMLInputElement
    expect(input.value).toContain('-"connect to"')
  })

  it('点模板跳到那一类的第一行 —— 落在折叠组里时把折叠展开', async () => {
    // 用折叠组做目标：happy-dom 没有布局，滚动位置与渲染窗口都是桩，
    // 「那一行进没进窗口」测不出来；而「折叠被展开」是真的语义，也正是
    // `revealGroup` 在最坏情况下必须做的那件事（Cite.spec 走的同一条路）。
    const dup = 'connect to 10.0.0.1:80 refused'
    const w = mountLines([line(dup), line(dup), line(dup), line('health check ok')])
    await w.vm.$nextTick()
    await flushPromises()
    // 折叠着：屏幕上只有一行，带「×3」。
    expect(w.findAll('[data-gkey]').filter((g) => g.text().includes('refused'))).toHaveLength(1)
    expect(w.text()).toContain('×3')

    await openPatternDialog(w)
    const pick = dialogButtons().find((b) =>
      (b.getAttribute('title') ?? '').includes('跳到这一类')
      && (b.textContent ?? '').includes('refused'))
    expect(pick, '找不到 refused 那一条模板').toBeTruthy()
    pick!.click()
    await w.vm.$nextTick()
    await flushPromises()

    expect(document.body.textContent, '跳完要收起面板').not.toContain('这一屏的日志模式')
    // 折叠打开了：那个折叠组里的三行都渲染出来了（折叠时只有一行 + ×3）。
    const rows = w.findAll('[data-gkey]').map((g) => g.text()).join('\n')
    expect(
      rows.split('refused').length - 1,
      '跳转要把折叠组打开 —— 否则读者落在「×3」上而不是那一行',
    ).toBe(3)
  })
})
