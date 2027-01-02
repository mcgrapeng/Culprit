/**
 * 历史检索面板 —— 「不可用」与「零条」在界面上分得开。
 *
 * 这条界面保证比后端那条更要紧：后端返回 `available: false` 是一回事，
 * 界面上显示成一个空表格是另一回事 —— 而后者会被读成「这个命名空间从来
 * 没出过事」。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

vi.mock('@/api/endpoints', () => ({
  logsApi: { history: vi.fn() },
}))

import HistorySearch from '@/components/log/HistorySearch.vue'
import { logsApi } from '@/api/endpoints'
import { getI18n } from '@/i18n'
import { useAiStore } from '@/stores/ai'

const i18n = getI18n()

function mountSearch() {
  return mount(HistorySearch, {
    props: { namespace: 'prod', pod: 'web-0' },
    global: { plugins: [i18n] },
  })
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
  document.body.innerHTML = ''
  i18n.global.locale.value = 'zh-CN'
})

describe('HistorySearch', () => {
  it('没配后端时说「不可用」，不给一个空表格', async () => {
    vi.mocked(logsApi.history).mockResolvedValue({
      backend: '',
      available: false,
      unavailable_reason: '没有配置历史日志后端 —— 只能读当前实例的日志。',
      total: 0, offset: 0, narrowed_from: '',
      has_more: false, trace_match: '',
      level_exact: false, level_read: 0, level_dropped: 0, level_scan_capped: false,
      items: [],
    })
    const w = mountSearch()
    await w.find('[data-search]').trigger('click')
    await flushPromises()

    const text = w.text()
    expect(text).toContain('不可用')
    expect(text).toContain('没有配置历史日志后端')
    // 关键：**不是**「查过了，没有匹配的日志」。
    expect(text).not.toContain('没有匹配的日志')
  })

  it('查过了确实没有时说「零条」，那是关于集群的事实', async () => {
    vi.mocked(logsApi.history).mockResolvedValue({
      backend: 'victorialogs',
      available: true,
      unavailable_reason: '',
      total: 0, offset: 0, narrowed_from: '',
      has_more: false, trace_match: '',
      level_exact: false, level_read: 0, level_dropped: 0, level_scan_capped: false,
      items: [],
    })
    const w = mountSearch()
    await w.find('[data-search]').trigger('click')
    await flushPromises()

    const text = w.text()
    expect(text).toContain('没有匹配的日志')
    expect(text).not.toContain('不可用')
  })

  it('后端连不上时说原因，而不是零条', async () => {
    vi.mocked(logsApi.history).mockResolvedValue({
      backend: 'victorialogs',
      available: false,
      unavailable_reason: 'connection refused',
      total: 0, offset: 0, narrowed_from: '',
      has_more: false, trace_match: '',
      level_exact: false, level_read: 0, level_dropped: 0, level_scan_capped: false,
      items: [],
    })
    const w = mountSearch()
    await w.find('[data-search]').trigger('click')
    await flushPromises()

    expect(w.text()).toContain('connection refused')
    expect(w.text()).not.toContain('没有匹配的日志')
  })

  it('检索失败时给一句人话，不亮浏览器引擎原文', async () => {
    vi.mocked(logsApi.history).mockRejectedValue(new TypeError('Failed to fetch'))
    const w = mountSearch()
    await w.find('[data-search]').trigger('click')
    await flushPromises()

    expect(w.text()).toContain('连不上后端')
    expect(w.text()).not.toContain('Failed to fetch')
  })

  it('把筛选条件交给后端', async () => {
    vi.mocked(logsApi.history).mockResolvedValue({
      backend: 'victorialogs', available: true, unavailable_reason: '',
      total: 0, offset: 0, narrowed_from: '', items: [],
      has_more: false, trace_match: '',
      level_exact: false, level_read: 0, level_dropped: 0, level_scan_capped: false,
    })
    const w = mountSearch()
    await w.find('#history-keyword').setValue('OOMKilled')
    await w.find('#history-since').setValue('24h')
    await w.find('[data-search]').trigger('click')
    await flushPromises()

    expect(logsApi.history).toHaveBeenCalledWith('prod', expect.objectContaining({
      pod: 'web-0',
      keyword: 'OOMKilled',
      since: '24h',
    }))
  })

  it('命名空间是锁死的 —— 一次检索扫的是一个命名空间', async () => {
    vi.mocked(logsApi.history).mockResolvedValue({
      backend: 'victorialogs', available: true, unavailable_reason: '',
      total: 0, offset: 0, narrowed_from: '', items: [],
      has_more: false, trace_match: '',
      level_exact: false, level_read: 0, level_dropped: 0, level_scan_capped: false,
    })
    const w = mountSearch()
    const ns = w.find('#history-ns')
    expect(ns.attributes('disabled')).toBeDefined()
  })

  it('有结果时把行显示出来', async () => {
    vi.mocked(logsApi.history).mockResolvedValue({
      backend: 'victorialogs', available: true, unavailable_reason: '',
      total: 2, offset: 0, narrowed_from: '',
      has_more: false, trace_match: '',
      level_exact: false, level_read: 0, level_dropped: 0, level_scan_capped: false,
      items: [
        { timestamp: '2026-12-12T10:00:00.000Z', content: 'first line', container: 'app', severity: 'info' },
        { timestamp: '2026-12-12T10:00:01.000Z', content: 'second line', container: 'app', severity: 'error' },
      ],
    })
    const w = mountSearch()
    await w.find('[data-search]').trigger('click')
    await flushPromises()

    expect(w.text()).toContain('first line')
    expect(w.text()).toContain('second line')
    expect(w.text()).toContain('victorialogs')
  })
})

describe('HistorySearch — 查询语法 / 分页 / 收窄 / AI', () => {
  it('把查询语法与分页偏移交给后端', async () => {
    vi.mocked(logsApi.history).mockResolvedValue({
      backend: 'victorialogs', available: true, unavailable_reason: '',
      total: 0, offset: 0, narrowed_from: '', items: [],
      has_more: false, trace_match: '',
      level_exact: false, level_read: 0, level_dropped: 0, level_scan_capped: false,
    })
    const w = mountSearch()
    await w.find('#history-query').setValue('level:err -healthz')
    await w.find('#history-until').setValue('2026-12-12T11:00:00Z')
    await w.find('[data-search]').trigger('click')
    await flushPromises()

    expect(logsApi.history).toHaveBeenCalledWith('prod', expect.objectContaining({
      query: 'level:err -healthz',
      until: '2026-12-12T11:00:00Z',
      offset: 0,
    }))
  })

  it('时间窗被收窄时把原始起点说出来，不静默', async () => {
    vi.mocked(logsApi.history).mockResolvedValue({
      backend: 'victorialogs', available: true, unavailable_reason: '',
      total: 1, offset: 0, narrowed_from: '2026-09-01T00:00:00Z',
      has_more: false, trace_match: '',
      level_exact: false, level_read: 0, level_dropped: 0, level_scan_capped: false,
      items: [{ timestamp: '2026-12-12T10:00:00.000Z', content: 'boom', container: 'app', severity: 'error' }],
    })
    const w = mountSearch()
    await w.find('[data-search]').trigger('click')
    await flushPromises()
    expect(w.text()).toContain('2026-09-01T00:00:00Z')
    expect(w.text()).toContain('已收窄')
  })

  it('下一页用 offset=500 去拿，上一页回到 0', async () => {
    const page = {
      backend: 'victorialogs', available: true, unavailable_reason: '',
      total: 500, offset: 0, narrowed_from: '',
      // 满页 = 后面可能还有；组件按「满页」判断有没有下一页，但夹具不该
      // 在交回 500 行的同时说 has_more: false —— 真后端不会这样回答。
      has_more: true, trace_match: '',
      level_exact: false, level_read: 0, level_dropped: 0, level_scan_capped: false,
      items: Array.from({ length: 500 }, (_, i) => ({
        timestamp: '2026-12-12T10:00:00.000Z', content: `line-${i}`, container: 'app', severity: 'info',
      })),
    }
    vi.mocked(logsApi.history).mockResolvedValue(page)
    const w = mountSearch()
    await w.find('[data-search]').trigger('click')
    await flushPromises()

    const next = w.findAll('button').find((b) => b.text().includes('下一页'))
    expect(next, 'a full page should offer next').toBeTruthy()
    await next!.trigger('click')
    await flushPromises()
    expect(logsApi.history).toHaveBeenCalledWith('prod', expect.objectContaining({ offset: 500 }))
  })

  it('换 Pod（props 变化）时同步输入并清掉上一个 Pod 的结果', async () => {
    vi.mocked(logsApi.history).mockResolvedValue({
      backend: 'victorialogs', available: true, unavailable_reason: '',
      total: 1, offset: 0, narrowed_from: '',
      has_more: false, trace_match: '',
      level_exact: false, level_read: 0, level_dropped: 0, level_scan_capped: false,
      items: [{ timestamp: '2026-12-12T10:00:00.000Z', content: 'old-pod-line', container: 'app', severity: 'error' }],
    })
    const w = mountSearch()
    await w.find('[data-search]').trigger('click')
    await flushPromises()
    expect(w.text()).toContain('old-pod-line')

    await w.setProps({ namespace: 'prod', pod: 'web-1', container: 'sidecar' })
    await flushPromises()
    expect((w.find('#history-pod').element as HTMLInputElement).value).toBe('web-1')
    expect((w.find('#history-container').element as HTMLInputElement).value).toBe('sidecar')
    expect(w.text()).not.toContain('old-pod-line')
  })

  it('翻过最后一页拿到空页时仍保留「上一页」，读者能退回来', async () => {
    const page = (offset: number, items: Array<{ timestamp: string; content: string; container: string; severity: string }>) => ({
      backend: 'victorialogs', available: true, unavailable_reason: '',
      total: 500, offset, narrowed_from: '', items,
      has_more: items.length >= 500, trace_match: '',
      level_exact: false, level_read: 0, level_dropped: 0, level_scan_capped: false,
    })
    const full = Array.from({ length: 500 }, (_, i) => ({
      timestamp: '2026-12-12T10:00:00.000Z', content: `line-${i}`, container: 'app', severity: 'info',
    }))
    vi.mocked(logsApi.history)
      .mockResolvedValueOnce(page(0, full))
      .mockResolvedValueOnce(page(500, []))
    const w = mountSearch()
    await w.find('[data-search]').trigger('click')
    await flushPromises()

    const next = w.findAll('button').find((b) => b.text().includes('下一页'))
    await next!.trigger('click')
    await flushPromises()

    const prev = w.findAll('button').find((b) => b.text().includes('上一页'))
    expect(prev, 'an empty page past offset 0 must keep the pager').toBeTruthy()
    await prev!.trigger('click')
    await flushPromises()
    expect(logsApi.history).toHaveBeenLastCalledWith('prod', expect.objectContaining({ offset: 0 }))
  })

  it('「交给 AI 分析」把这一页结果开成粘贴片段目标', async () => {
    vi.mocked(logsApi.history).mockResolvedValue({
      backend: 'victorialogs', available: true, unavailable_reason: '',
      total: 1, offset: 0, narrowed_from: '',
      has_more: false, trace_match: '',
      level_exact: false, level_read: 0, level_dropped: 0, level_scan_capped: false,
      items: [{ timestamp: '2026-12-12T10:00:00.000Z', content: 'boom', container: 'app', severity: 'error' }],
    })
    const w = mountSearch()
    await w.find('[data-search]').trigger('click')
    await flushPromises()

    const btn = w.findAll('button').find((b) => b.text().includes('交给 AI 分析'))
    expect(btn).toBeTruthy()
    await btn!.trigger('click')
    const ai = useAiStore()
    expect(ai.pod?.kind).toBe('snippet')
    expect(ai.pod?.logContent).toContain('boom')
  })

  it('分页按钮读后端 has_more：满页但 has_more=false 不给下一页', async () => {
    vi.mocked(logsApi.history).mockResolvedValue({
      backend: 'victorialogs', available: true, unavailable_reason: '',
      total: 500, offset: 0, narrowed_from: '',
      has_more: false, trace_match: '',
      level_exact: false, level_read: 0, level_dropped: 0, level_scan_capped: false,
      items: Array.from({ length: 500 }, (_, i) => ({
        timestamp: '2026-12-12T10:00:00.000Z', content: `line-${i}`, container: 'app', severity: 'info',
      })),
    })
    const w = mountSearch()
    await w.find('[data-search]').trigger('click')
    await flushPromises()
    const next = w.findAll('button').find((b) => b.text().includes('下一页'))
    expect(next?.attributes('disabled')).toBeDefined()
  })

  it('结果行显示 Pod 归属，并把排序方向交给后端', async () => {
    vi.mocked(logsApi.history).mockResolvedValue({
      backend: 'victorialogs', available: true, unavailable_reason: '',
      total: 1, offset: 0, narrowed_from: '',
      has_more: false, trace_match: '',
      level_exact: false, level_read: 0, level_dropped: 0, level_scan_capped: false,
      items: [{
        timestamp: '2026-12-12T10:00:00.000Z', content: 'boom', container: 'app',
        severity: 'error', pod: 'web-2',
      }],
    })
    const w = mountSearch()
    await w.find('[data-search]').trigger('click')
    await flushPromises()
    expect(w.text()).toContain('web-2')
    expect(w.text()).toContain('ERROR')
    expect(logsApi.history).toHaveBeenCalledWith('prod', expect.objectContaining({ sort: 'desc' }))
  })

  it('未配置 trace 字段时把「按正文匹配」如实说出来', async () => {
    vi.mocked(logsApi.history).mockResolvedValue({
      backend: 'victorialogs', available: true, unavailable_reason: '',
      total: 0, offset: 0, narrowed_from: '',
      has_more: false, trace_match: 'message',
      level_exact: false, level_read: 0, level_dropped: 0, level_scan_capped: false,
      items: [],
    })
    const w = mountSearch()
    await w.find('[data-search]').trigger('click')
    await flushPromises()
    expect(w.text()).toContain('正文子串匹配')
  })
})


// ── 交给 AI 的行序 ──────────────────────────────────────────────────────
//
// prompt 告诉模型 `most recent last`（`templates.py:162,164`），而 AI 面板按
// 「最后 N 行」取片段（`AIPanel.vue:419` 的 `slice(-N)`）。
//
// 历史检索默认 `sort=desc` —— **最新在前**。按原序发出去，末尾就是**最旧**的
// 那一行：prompt 说的「最后是最新」与数据相反，模型的因果顺序整体读反；摘录
// 档位取尾部还会把最新的 N 行丢掉、只留下最旧的 N 行。
//
// 同一份契约在 `PodDetailView.vue:306-310` 已经写明：「日志数组是最新在前…
// 所以这里反转成时间正序」。

describe('HistorySearch 交给 AI 的行序', () => {
  const items = [
    { timestamp: '2026-01-01T00:00:01Z', content: 'OLDEST', container: 'app', severity: 'info' },
    { timestamp: '2026-01-01T00:00:02Z', content: 'MIDDLE', container: 'app', severity: 'info' },
    { timestamp: '2026-01-01T00:00:03Z', content: 'NEWEST', container: 'app', severity: 'error' },
  ]

  async function searchAndAnalyze(sort: 'asc' | 'desc') {
    vi.mocked(logsApi.history).mockResolvedValue({
      backend: 'victorialogs', available: true, unavailable_reason: '',
      total: items.length, offset: 0, narrowed_from: '', has_more: false, trace_match: '',
      level_exact: false, level_read: 0, level_dropped: 0, level_scan_capped: false,
      // 后端按 sort 返回：desc = 最新在前。
      items: sort === 'desc' ? [...items].reverse() : [...items],
    })
    const w = mountSearch()
    await w.find('[data-search]').trigger('click')
    await flushPromises()
    return w
  }

  it('默认倒序时，交给 AI 的最后一行是最新的', async () => {
    const w = await searchAndAnalyze('desc')
    const ai = useAiStore()
    vi.spyOn(ai, 'openSnippet')
    await w.findAll('button').find((b) => b.text().includes('AI'))!.trigger('click')
    await flushPromises()

    const content = (ai.openSnippet as unknown as { mock: { calls: unknown[][] } }).mock.calls[0][0] as { logContent: string }
    const lines = content.logContent.split('\n')
    expect(lines[lines.length - 1]).toContain('NEWEST'), (
      `交给 AI 的最后一行必须是最新的一行（prompt 说 most recent last），实际是：${lines[lines.length - 1]}`
    )
  })

  it('默认倒序时，交给 AI 的第一行是最旧的', async () => {
    const w = await searchAndAnalyze('desc')
    const ai = useAiStore()
    vi.spyOn(ai, 'openSnippet')
    await w.findAll('button').find((b) => b.text().includes('AI'))!.trigger('click')
    await flushPromises()

    const content = (ai.openSnippet as unknown as { mock: { calls: unknown[][] } }).mock.calls[0][0] as { logContent: string }
    expect(content.logContent.split('\n')[0]).toContain('OLDEST')
  })

})

describe('HistorySearch — 级别条件是两步判定的披露', () => {
  /**
   * 级别是 Culprit 分类器给的级别，不是历史后端的字段 —— 后端只能粗筛，
   * 后端读回来再用分类器精确判一遍。这条常驻说明只在**真的带级别条件**时
   * 出现，并且说清「读了多少、筛掉多少」。
   */
  it('带级别条件时出现常驻说明，带读入/筛掉两个数', async () => {
    vi.mocked(logsApi.history).mockResolvedValue({
      backend: 'victorialogs',
      available: true,
      unavailable_reason: '',
      total: 1, offset: 0, narrowed_from: '',
      has_more: false, trace_match: '',
      level_exact: true, level_read: 40, level_dropped: 39, level_scan_capped: false,
      items: [{
        timestamp: '2026-12-12T10:00:00Z', content: 'ERROR boom',
        container: 'app', severity: 'error', pod: 'web-0',
      }],
    })
    const w = mountSearch()
    await w.find('[data-search]').trigger('click')
    await flushPromises()

    const text = w.text()
    expect(text).toContain('40')
    expect(text).toContain('39')
    expect(text).toContain('筛掉')
  })

  /**
   * 撞上带级别条件的扫描上限：后端此时把 `has_more` 报成 false（否则读者会
   * 点进一个永远空的下一页），所以「结果停在这里」这件事只能由这条说明说
   * 出来 —— 否则读者会把「这一页到头了」读成「没有更多日志」。
   */
  it('撞上扫描上限时说「结果停在这里」，而不是让人以为没有更多', async () => {
    vi.mocked(logsApi.history).mockResolvedValue({
      backend: 'victorialogs',
      available: true,
      unavailable_reason: '',
      total: 0, offset: 0, narrowed_from: '',
      has_more: false, trace_match: '',
      level_exact: true, level_read: 5000, level_dropped: 5000, level_scan_capped: true,
      items: [],
    })
    const w = mountSearch()
    await w.find('[data-search]').trigger('click')
    await flushPromises()

    const text = w.text()
    expect(text).toContain('扫描有上限')
    expect(text, '要说清「不是没有更多」').toContain('不是')
  })

  it('没有级别条件时不出现这条说明（不制造噪声）', async () => {
    vi.mocked(logsApi.history).mockResolvedValue({
      backend: 'victorialogs',
      available: true,
      unavailable_reason: '',
      total: 1, offset: 0, narrowed_from: '',
      has_more: false, trace_match: '',
      level_exact: false, level_read: 0, level_dropped: 0, level_scan_capped: false,
      items: [{
        timestamp: '2026-12-12T10:00:00Z', content: 'INFO ok',
        container: 'app', severity: 'info', pod: 'web-0',
      }],
    })
    const w = mountSearch()
    await w.find('[data-search]').trigger('click')
    await flushPromises()

    expect(w.text()).not.toContain('筛掉')
  })
})

describe('HistorySearch — 高亮 / 无障碍 / 键盘', () => {
  function stub(items: unknown[]) {
    vi.mocked(logsApi.history).mockResolvedValue({
      backend: 'victorialogs', available: true, unavailable_reason: '',
      total: items.length, offset: 0, narrowed_from: '',
      has_more: false, trace_match: '',
      level_exact: false, level_read: 0, level_dropped: 0, level_scan_capped: false,
      items: items as never[],
    })
  }
  const row = (content: string) => ({
    timestamp: '2026-12-12T10:00:00Z', content, container: 'app',
    severity: 'error', pod: 'web-0',
  })

  it('查询里的词高亮成 <mark class="hit-mark">', async () => {
    stub([row('ERROR connection refused'), row('INFO ok')])
    const w = mountSearch()
    await w.find('[data-search]').trigger('click')
    await flushPromises()

    // 查询框里敲词；高亮读的是**查询框**（与聚合页同一口径）。
    await w.find('#history-query').setValue('refused')
    await flushPromises()

    const marks = w.findAll('mark.hit-mark')
    expect(marks.length, '命中的那段应当有 <mark>').toBeGreaterThan(0)
    expect(marks[0]!.text()).toBe('refused')
  })

  it('日志区域带 role="log" 与 aria-live="off"', async () => {
    stub([row('ERROR boom')])
    const w = mountSearch()
    await w.find('[data-search]').trigger('click')
    await flushPromises()

    const log = w.find('[role="log"]')
    expect(log.exists(), '结果区应当有 role="log"').toBe(true)
    expect(log.attributes('aria-live')).toBe('off')
  })

  it('每行带 data-row —— n/N 跳转靠它定位', async () => {
    stub([row('ERROR a'), row('ERROR b')])
    const w = mountSearch()
    await w.find('[data-search]').trigger('click')
    await flushPromises()
    expect(w.find('[data-row="0"]').exists()).toBe(true)
    expect(w.find('[data-row="1"]').exists()).toBe(true)
  })
})
