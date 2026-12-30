import { describe, expect, it, beforeEach } from 'vitest'
import { mount } from '@vue/test-utils'
import TimelineDensityStrip from '../TimelineDensityStrip.vue'
import { getI18n } from '@/i18n'
import type { TimelineFactOut } from '@/api/types'

const i18n = getI18n()

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
})

function fact(at: string, kind = 'event'): TimelineFactOut {
  return {
    kind,
    at,
    title: 't',
    subject_kind: 'Pod',
    subject_name: 'p',
    namespace: 'default',
    severity: null,
    count: null,
    revision: null,
    detail: '',
  }
}

function render(facts: TimelineFactOut[], shown = facts.length) {
  return mount(TimelineDensityStrip, {
    props: { facts, shown },
    global: { plugins: [getI18n()] },
  })
}

describe('TimelineDensityStrip', () => {
  it('画出柱子（每个时间桶一根）', () => {
    // 步长由数据自己定（每桶装三四条事实），所以这里不写死「几根柱子」
    // —— 真正的不变量是：**每个桶一根柱子，且没有桶是空的**。
    const w = render([
      fact('2026-01-01T00:00:00Z'),
      fact('2026-01-01T00:00:30Z'),
      fact('2026-01-01T00:20:00Z'),
    ])
    const cols = w.findAll('[title]')
    expect(cols.length).toBeGreaterThan(0)
    // 每根柱子都有「这一段有几条」的可读说明。
    for (const c of cols) expect(c.attributes('title')).toBeTruthy()
  })

  it('事实散得开时画出多根柱子', () => {
    const w = render([
      fact('2026-01-01T00:00:00Z'),
      fact('2026-01-01T02:00:00Z'),
      fact('2026-01-01T04:00:00Z'),
      fact('2026-01-01T06:00:00Z'),
    ])
    expect(w.findAll('[title]').length).toBeGreaterThan(1)
  })

  it('柱子是细柱，不是铺满槽宽的实心块', () => {
    // 桶少的时候（3 条事实 → 2 个桶）槽很宽。若柱子铺满槽宽，两根 700px
    // 的实心块看着像一条进度条，而不像密度图 —— 实测截图就是这样。
    const w = render([
      fact('2026-01-01T01:00:00Z'),
      fact('2026-01-01T03:00:00Z'),
    ])
    const bar = w.findAll('[title]')[0]!
    const inner = bar.find('div > div')
    expect(inner.classes()).toContain('max-w-[10px]')
  })

  it('没有事实时不渲染（空图比没有图更糟）', () => {
    const w = render([])
    expect(w.find('section').exists()).toBe(false)
  })

  it('带一条可读的名字（读屏不能只拿到一根柱子）', () => {
    const w = render([fact('2026-01-01T00:00:00Z'), fact('2026-01-01T00:00:10Z')])
    const section = w.find('section')
    expect(section.attributes('role')).toBe('img')
    const label = section.attributes('aria-label') ?? ''
    // 名字里要带上「显示的是最近几条」——图画的是被截断后的事实。
    expect(label).toContain('2')
  })

  it('图例给出三类事实的词，不只有色块', () => {
    const w = render([fact('2026-01-01T00:00:00Z')])
    const legend = w.text()
    expect(legend).toContain('事件')
    expect(legend).toContain('发布')
    expect(legend).toContain('容器')
  })

  it('三类事实不靠颜色区分 —— 每类有自己的图案', () => {
    // 事件与发布在同一个蓝族里（实测只差 1.63:1，肉眼分不出），所以
    // 图案是**唯一的**区分手段。少了图案，读者就答不出「这批 Pod 是事件
    // 还是发布引起的」。
    const w = render([fact('2026-01-01T00:00:00Z')])
    const html = w.html()
    expect(html).toContain('density-seg--event')
    expect(html).toContain('density-seg--rollout')
    expect(html).toContain('density-seg--container')
  })

  it('不用红绿（状态色）—— 借用会把「一批容器启动了」说成「稳」', () => {
    const w = render([fact('2026-01-01T00:00:00Z')])
    const html = w.html()
    expect(html).toContain('bg-info')
    expect(html).not.toContain('bg-error')
    expect(html).not.toContain('bg-success')
  })

  it('同一桶里按来源分段（三段叠在一根柱子里）', () => {
    const t = '2026-01-01T00:00:00Z'
    const w = render([fact(t, 'event'), fact(t, 'rollout'), fact(t, 'container_start')])
    const col = w.findAll('[title]')[0]!
    expect(col.findAll('div').length).toBeGreaterThanOrEqual(3)
  })

  it('每根柱子有可读的 title（这一段有几条）', () => {
    const w = render([
      fact('2026-01-01T00:00:00Z'),
      fact('2026-01-01T00:00:10Z'),
    ])
    const title = w.findAll('[title]')[0]!.attributes('title') ?? ''
    expect(title).toContain('2')
  })

  it('刻度轴标出时间跨度（读者要知道这条轴覆盖多久）', () => {
    // 两端是**数据**的起止，不是桶起点。桶对齐到步长后，桶起点可能比
    // 真实数据早一整个步长 —— 拿桶起点当轴会显示一个不存在的跨度。
    const w = render([fact('2026-01-01T01:00:00Z'), fact('2026-01-01T03:00:00Z')])
    expect(w.text()).toContain('2026-01-01T01:00:00.000Z')
    expect(w.text()).toContain('2026-01-01T03:00:00.000Z')
  })

  it('轴的两端不同（数据跨了 2 小时，不会两端都显示同一个时刻）', () => {
    const w = render([fact('2026-01-01T01:00:00Z'), fact('2026-01-01T03:00:00Z')])
    const spans = w.findAll('span').map((s) => s.text()).filter((s) => s.includes('2026-01-01T'))
    const from = spans.find((s) => s.includes('01:00:00'))
    const to = spans.find((s) => s.includes('03:00:00'))
    expect(from).toBeDefined()
    expect(to).toBeDefined()
    expect(from).not.toBe(to)
  })
})
