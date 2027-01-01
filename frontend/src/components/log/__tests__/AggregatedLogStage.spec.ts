import { describe, expect, it } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import AggregatedLogStage from '../AggregatedLogStage.vue'
import { getI18n } from '@/i18n'
import type { AggregatedLineOut } from '@/api/types'

const T = '2026-01-01T00:00:01Z'
const SHARED = '11111111-2222-3333-4444-555555555555'

function mk(i: number, over: Partial<AggregatedLineOut> = {}): AggregatedLineOut {
  return {
    timestamp: T,
    content: `line-${i}`,
    pod: i % 2 === 0 ? 'web-a' : 'web-b',
    container: 'app',
    severity: i % 7 === 0 ? 'error' : 'info',
    ...over,
  }
}

function mountStage(lines: AggregatedLineOut[], extra: Record<string, unknown> = {}) {
  const i18n = getI18n()
  i18n.global.locale.value = 'zh-CN'
  return mount(AggregatedLogStage, {
    props: {
      lines,
      citedKey: null,
      selectedLines: new Set<AggregatedLineOut>(),
      ...extra,
    },
    global: { plugins: [i18n] },
    attachTo: document.body,
  })
}

describe('AggregatedLogStage', () => {
  it('5000 行只渲染窗口内的 <tr>，不把全量塞进 DOM', () => {
    const rows = Array.from({ length: 5000 }, (_, i) => mk(i))
    const w = mountStage(rows)
    const dataRows = w.findAll('tbody tr[data-line-index]')
    expect(dataRows.length).toBeGreaterThan(10)
    expect(dataRows.length).toBeLessThan(120)
    expect(w.text()).toContain('line-0')
    expect(w.text()).not.toContain('line-4999')
    w.unmount()
  })

  it('trace 色条按钮交出跨行共享的 traceId（不是行内第一个 UUID）', async () => {
    // 真实形态：每行都有一个不同的 httpRequestId，sessionId 才是跨行共享的那个。
    const u1 = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
    const u2 = 'bbbbbbbb-cccc-dddd-eeee-ffffffffffff'
    // 直接使用严格的 8-4-4-4-12 合法 UUID：
    const req3 = 'cccccccc-dddd-eeee-ffff-111111111111'
    const rows = [
      mk(1, { content: `{"requestId":"${u1}","sessionId":"${SHARED}"}` }),
      mk(2, { content: `{"requestId":"${u2}","sessionId":"${SHARED}"}` }),
      mk(3, { content: `{"requestId":"${req3}","sessionId":"${SHARED}"}` }),
    ]
    const w = mountStage(rows)
    const btn = w.find('button[aria-label^="按 trace_id"]')
    expect(btn.exists()).toBe(true)
    expect(btn.attributes('aria-label')).toContain(SHARED)
    await btn.trigger('click')
    expect(w.emitted('filterTrace')?.[0]).toEqual([SHARED])
    w.unmount()
  })

  it('Cmd/Ctrl 点选多行后，一键把有序选中的行交给 AI 分析', async () => {
    const rows = [mk(1), mk(2), mk(3)]
    const w = mountStage(rows)
    const trs = w.findAll('tr[data-line-index]')
    await trs[0].trigger('click', { metaKey: true })
    const emitted = w.emitted('update:selectedLines')
    expect(emitted).toBeTruthy()
    const sel1 = emitted![0][0] as Set<AggregatedLineOut>
    expect(sel1.size).toBe(1)

    await w.setProps({ selectedLines: sel1 })
    await w.findAll('tr[data-line-index]')[2].trigger('click', { metaKey: true })
    const sel2 = w.emitted('update:selectedLines')!.at(-1)![0] as Set<AggregatedLineOut>
    expect(sel2.size).toBe(2)
    await w.setProps({ selectedLines: sel2 })

    const aiBtn = w.findAll('button').find((b) => b.text().includes('AI 分析选中行'))
    expect(aiBtn, '选中行后应出现 AI 分析选中行按钮').toBeTruthy()
    await aiBtn!.trigger('click')
    const arg = w.emitted('analyzeSelection')?.[0]?.[0] as AggregatedLineOut[]
    expect(arg.map((l) => l.content)).toEqual(['line-1', 'line-3'])
    w.unmount()
  })
})

describe('AggregatedLogStage — 搜索高亮/命中跳转与错误循环', () => {
  it('搜索文本条件高亮 <mark> 并显示 n/N，按钮逐命中环绕', async () => {
    const rows = [
      mk(0, { content: 'timeout at a', severity: 'info' }),
      mk(1, { content: 'other', severity: 'info' }),
      mk(2, { content: 'timeout at b', severity: 'info' }),
    ]
    const w = mountStage(rows, { search: 'timeout' })
    expect(w.findAll('mark').length).toBe(2)
    const counter = w.findAll('[role="status"]')
      .map((d) => d.text())
      .find((t) => /\d+\/\d+|–\/\d+/.test(t)) ?? ''
    expect(counter).toContain('–/2')
    const next = w.findAll('button').find((b) => b.attributes('aria-label') === '下一处命中')!
    const prev = w.findAll('button').find((b) => b.attributes('aria-label') === '上一处命中')!
    await next.trigger('click')
    expect(counterText(w)).toContain('1/2')
    await next.trigger('click')
    expect(counterText(w)).toContain('2/2')
    await next.trigger('click')
    expect(counterText(w)).toContain('1/2')
    await prev.trigger('click')
    expect(counterText(w)).toContain('2/2')
    w.unmount()
  })

  it('下一个/上一个错误按当前光标环绕：1/3 → 2/3 → 3/3 → 1/3，可到中间行', async () => {
    const rows = [
      mk(0, { severity: 'error' }),
      mk(1, { severity: 'info' }),
      mk(2, { severity: 'error' }),
      mk(3, { severity: 'info' }),
      mk(4, { severity: 'error' }),
    ]
    const w = mountStage(rows)
    expect(errorText(w)).toBe('1/3')
    const next = w.findAll('button').find((b) => b.attributes('aria-label') === '下一个错误')!
    const prev = w.findAll('button').find((b) => b.attributes('aria-label') === '上一个错误')!
    await next.trigger('click')
    expect(errorText(w)).toBe('2/3')
    expect(w.find('tr[data-line-index="2"]').classes()).toContain('lamp-row')
    await next.trigger('click')
    expect(errorText(w)).toBe('3/3')
    expect(w.find('tr[data-line-index="4"]').classes()).toContain('lamp-row')
    await next.trigger('click')
    expect(errorText(w)).toBe('1/3')
    expect(w.find('tr[data-line-index="0"]').classes()).toContain('lamp-row')
    await prev.trigger('click')
    expect(errorText(w)).toBe('3/3')
    expect(w.find('tr[data-line-index="4"]').classes()).toContain('lamp-row')
    w.unmount()
  })

  it('trace 色条按钮有 24×24 触控目标', () => {
    const rows = [mk(0, { content: `{"sessionId":"${SHARED}"}` })]
    const w = mountStage(rows)
    const btn = w.find('button[aria-label^="按 trace_id"]')
    expect(btn.exists()).toBe(true)
    expect(btn.classes()).toContain('size-6')
    w.unmount()
  })
})

function counterText(w: VueWrapper): string {
  return w.findAll('[role="status"]')
    .map((d) => d.text())
    .find((t) => /\d+\/\d+|–\/\d+/.test(t)) ?? ''
}

function errorText(w: VueWrapper): string {
  const group = w.find('[aria-label="错误定位"]')
  if (group.exists()) return group.text().replace(/\s+/g, '')
  // 直接读错误导航组里的计数文本（两个按钮中间那个）。
  const spans = w.findAll('span').map((s) => s.text().trim()).filter((t) => /^\d+\/\d+$/.test(t))
  return spans[0] ?? ''
}

describe('行详情里的字段级加/减条件', () => {
  const JSON_LINE = JSON.stringify({ result: 'success', status: 200, nested: { a: 1 }, spaced: 'a b' })

  async function openDetail(w: ReturnType<typeof mountStage>, idx = 0) {
    const row = w.findAll('tbody tr[data-line-index]')[idx]!
    await row.trigger('click')
    return w
  }

  it('点开一行后列出可筛字段（跳过对象值、跳过带空白的值）', async () => {
    const w = mountStage([mk(0, { content: JSON_LINE })])
    await openDetail(w)
    const detail = w.find('[role="region"][aria-label="选中日志详情"]')
    expect(detail.exists()).toBe(true)
    // 只看字段区的按钮（原文本体里当然有 nested / spaced 这两个词）。
    const labels = detail.findAll('button')
      .map((b) => b.attributes('aria-label') ?? '')
      .filter((l) => l.startsWith('只看 ') || l.startsWith('排除 '))
    // result / status 可筛；nested（对象）与 spaced（值带空白）不给按钮。
    expect(labels).toContain('只看 result=success')
    expect(labels).toContain('排除 status=200')
    expect(labels.some((l) => l.includes('nested'))).toBe(false)
    expect(labels.some((l) => l.includes('spaced'))).toBe(false)
  })

  it('点 + 发 filterField(key, value, false)；点 − 发 exclude=true', async () => {
    const w = mountStage([mk(0, { content: JSON_LINE })])
    await openDetail(w)
    const detail = w.find('[role="region"][aria-label="选中日志详情"]')
    const plus = detail.findAll('button').find((b) => b.attributes('aria-label')?.includes('只看 result=success'))!
    await plus.trigger('click')
    const minus = detail.findAll('button').find((b) => b.attributes('aria-label')?.includes('排除 result=success'))!
    await minus.trigger('click')

    const evs = w.emitted('filterField') as unknown[][]
    expect(evs).toHaveLength(2)
    expect(evs[0]).toEqual(['result', 'success', false])
    expect(evs[1]).toEqual(['result', 'success', true])
  })

  it('非 JSON 行不出现字段区', async () => {
    const w = mountStage([mk(0, { content: 'plain text line' })])
    await openDetail(w)
    const detail = w.find('[role="region"][aria-label="选中日志详情"]')
    expect(detail.text()).not.toContain('字段')
  })
})

describe('行详情里的上下文（grep -C）', () => {
  async function openRow(w: ReturnType<typeof mountStage>, idx: number) {
    const row = w.findAll('tbody tr[data-line-index]')[idx]!
    await row.trigger('click')
    return w
  }

  it('中间那行显示前后相邻行，按轴顺序（跨副本）', async () => {
    const rows = Array.from({ length: 9 }, (_, i) =>
      mk(i, { content: `line-${i}`, pod: i % 2 === 0 ? 'web-a' : 'web-b' }))
    const w = mountStage(rows)
    await openRow(w, 4)
    const block = w.find('[data-context-block]')
    expect(block.exists()).toBe(true)
    expect(block.text()).toContain('line-1')
    expect(block.text()).toContain('line-7')
    // 中间的详情行也在上下文列表里（它是锚点）。
    expect(block.text()).toContain('line-4')
  })

  it('第一行没有前置上下文，后面只到半径为止', async () => {
    // 默认半径是 3：第 0 行后面是 line-1..line-3，再往后的没有。
    const rows = Array.from({ length: 9 }, (_, i) => mk(i, { content: `line-${i}` }))
    const w = mountStage(rows)
    await openRow(w, 0)
    const block = w.find('[data-context-block]')
    expect(block.exists()).toBe(true)
    expect(block.text()).toContain('line-1')
    expect(block.text()).toContain('line-3')
    expect(block.text()).not.toContain('line-4')
  })

  it('只有一行的轴：上下文区不渲染（没有可说的邻居）', async () => {
    const w = mountStage([mk(0, { content: 'only line' })])
    await openRow(w, 0)
    expect(w.find('[data-context-block]').exists()).toBe(false)
  })
})

describe('日志模式面板（Patterns）', () => {
  it('按「日志模式」打开面板，列出模板与次数，并如实报截断', async () => {
    const rows = [
      mk(0, { content: 'connection refused from 10.0.0.1', severity: 'error' }),
      mk(1, { content: 'connection refused from 10.0.0.2', severity: 'error' }),
      mk(2, { content: 'GET /healthz 200', severity: 'info' }),
    ]
    const w = mountStage(rows)
    const toggle = w.findAll('button').find((b) => b.text().includes('日志模式'))!
    await toggle.trigger('click')
    const panel = w.find('#agg-pattern-panel')
    expect(panel.exists()).toBe(true)
    expect(panel.text()).toContain('connection refused from <IP>')
    expect(panel.text()).toContain('2 行')
    expect(panel.text()).toContain('其中错误 2')
  })

  it('点「只看这一类」实测发出 filterPattern（不改查询串本身）', async () => {
    const w = mountStage([mk(0, { content: 'connection refused from 10.0.0.1' })])
    await w.findAll('button').find((b) => b.text().includes('日志模式'))!.trigger('click')
    const include = w.findAll('button').find((b) => b.attributes('title') === '只看这一类')!
    await include.trigger('click')
    const evs = w.emitted('filterPattern') as unknown[][]
    expect(evs).toHaveLength(1)
    expect(evs[0]![0]).toBe('connection refused from <IP>')
    expect(evs[0]![1]).toBe(false)
  })

  it('点「排除这一类」发 exclude=true', async () => {
    const w = mountStage([mk(0, { content: 'connection refused from 10.0.0.1' })])
    await w.findAll('button').find((b) => b.text().includes('日志模式'))!.trigger('click')
    await w.findAll('button').find((b) => b.attributes('title') === '排除这一类')!.trigger('click')
    const evs = w.emitted('filterPattern') as unknown[][]
    expect(evs[0]![1]).toBe(true)
  })
})
