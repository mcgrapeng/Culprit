/**
 * 历史检索的筛选能力 —— 与实时面板同一套。
 *
 * 这几条保证的是「同一个条件下，两个面板命中相同」。
 *
 * 而**筛选在后端做**（不是前端谓词）：历史检索的轴是整个命名空间，
 * 屏幕上的只有一页。前端筛只能筛这一页，那会让读者以为「整个范围就
 * 这些」—— 那是关于集群的一句假事实。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
vi.mock('@/api/endpoints', () => ({
  logsApi: { history: vi.fn(), historyHits: vi.fn() },
}))

vi.mock('@/lib/download', () => ({
  downloadTextFile: vi.fn(),
}))

import HistorySearch from '@/components/log/HistorySearch.vue'
import { logsApi } from '@/api/endpoints'
import { downloadTextFile } from '@/lib/download'
import { getI18n } from '@/i18n'

const i18n = getI18n()

const EMPTY = {
  backend: 'victorialogs', available: true, unavailable_reason: '',
  total: 0, offset: 0, narrowed_from: '', has_more: false, trace_match: '',
  level_exact: false, level_read: 0, level_dropped: 0,
  items: [],
}

function mountSearch() {
  return mount(HistorySearch, {
    props: { namespace: 'prod', pod: 'web-0' },
    global: { plugins: [i18n] },
  })
}

/** 一页带级别与 JSON 字段的行。 */
function rows() {
  return {
    ...EMPTY,
    total: 3,
    items: [
      { timestamp: '2026-12-30T10:00:00Z', content: 'ERROR boom', container: 'app', severity: 'error', pod: 'web-0' },
      { timestamp: '2026-12-30T10:00:01Z', content: '{"result":"ok","status":200}', container: 'app', severity: 'info', pod: 'web-1' },
      { timestamp: '2026-12-30T10:00:02Z', content: '{"result":"fail","status":500}', container: 'app', severity: 'warn', pod: 'web-1' },
    ],
  }
}

/** 点「检索」并等它落地。 */
async function doSearch(w: VueWrapper) {
  await w.find('#history-query').trigger('keydown.enter')
  await flushPromises()
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
  document.body.innerHTML = ''
  i18n.global.locale.value = 'zh-CN'
  // 直方图现在来自后端的分桶统计（`/logs/history/hits`）—— 默认回一个
  // 空分布，单个用例要图就自己给。
  vi.mocked(logsApi.historyHits).mockResolvedValue({
    backend: 'victorialogs', available: true, unavailable_reason: '',
    narrowed_from: '', step_ms: 0, window_floor: '', total: 0, buckets: [],
    level_exact: false, level_approximate: false,
  })
})

describe('HistorySearch — 级别筛选', () => {
  it('点一枚级别芯片 → 把级别下限交给后端', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(rows())
    const w = mountSearch()
    await doSearch(w)

    // 按文字找那枚芯片，不按位置 —— 档位顺序是「从轻到重」（与另两页
    // 一样），按索引点会点到别的档位，而这条断言要的是「点哪枚就送哪档」。
    const chip = w.findAll('[data-filter="severity"] button')
      .find((b) => /error/i.test(b.text()))!
    await chip.trigger('click')
    await flushPromises()

    expect(logsApi.history).toHaveBeenCalledWith('prod', expect.objectContaining({
      // 后端认的是 `err`（与 `level:err` 同一个词）—— 不是 `error`。
      level: 'err',
    }))
  })

  it('级别是**后端条件** —— 不是前端把当前页筛一遍', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(rows())
    const w = mountSearch()
    await doSearch(w)

    // 页面上的行仍是后端返回的全部 —— 前端没有自己筛。
    expect(w.text()).toContain('ERROR boom')
    expect(w.text()).toContain('"result":"fail"')
  })

  it('默认不限制级别', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(rows())
    const w = mountSearch()
    await doSearch(w)
    expect(logsApi.history).toHaveBeenCalledWith('prod', expect.objectContaining({
      level: null,
    }))
  })

  it('芯片上的数字说清是**这一页**的计数', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(rows())
    const w = mountSearch()
    await doSearch(w)

    // 筛选是在**整个范围**上做的（后端条件），而芯片上的数字数的是**这一
    // 页**的行。读者必须知道这两个数字的范围不同 —— 否则「全部 500」会
    // 被读成「整个范围就 500 行」。
    expect(w.text()).toContain('芯片上的数字是这一页的计数')
    const chips = w.findAll('[data-filter="severity"] button')
    expect(chips.length).toBeGreaterThan(0)
    for (const chip of chips) {
      expect(chip.attributes('title'), '每枚级别芯片都要说清计数范围')
        .toContain('这一页')
    }
  })
})

describe('HistorySearch — 未识别的行', () => {
  /** 一页里有一行级别认不出来。 */
  function rowsWithUnrecognised() {
    return {
      ...rows(),
      items: [
        ...rows().items,
        { timestamp: '2026-12-30T10:00:03Z', content: 'plain line', container: 'app', severity: 'unknown', pod: 'web-1' },
      ],
    }
  }

  it('点「未识别」→ 把 level=unknown 交给后端', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(rowsWithUnrecognised())
    const w = mountSearch()
    await doSearch(w)

    const chip = w.findAll('[data-filter="severity"] button')
      .find((b) => b.text().includes(i18n.global.t('log.severityUnknown')))!
    await chip.trigger('click')
    await flushPromises()

    // 后端认 `unknown` —— 它是**没有级别**的那些行，与另两页的「未识别」
    // 是同一件事。后端把它当一等档位（`level=unknown`）。
    expect(logsApi.history).toHaveBeenCalledWith('prod', expect.objectContaining({
      level: 'unknown',
    }))
  })

  it('「未识别」与级别档位互斥 —— 两枚芯片不能同时黑着', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(rowsWithUnrecognised())
    const w = mountSearch()
    await doSearch(w)

    const severityChips = () => w.findAll('[data-filter="severity"] button')
    const unknownChip = () => severityChips()
      .find((b) => b.text().includes(i18n.global.t('log.severityUnknown')))!
    const errorChip = () => severityChips().find((b) => /error/i.test(b.text()))!

    await unknownChip().trigger('click')
    await flushPromises()
    expect(unknownChip().attributes('aria-pressed')).toBe('true')

    // 点档位 → 「未识别」让位。「≥ INFO」与「只看没有级别的行」不能同时
    // 成立 —— 两枚芯片同时黑着就是在说两句互相打架的话。
    await errorChip().trigger('click')
    await flushPromises()
    expect(unknownChip().attributes('aria-pressed')).toBe('false')
    expect(errorChip().attributes('aria-pressed')).toBe('true')
  })

  it('没有未识别的行时不出现这枚芯片', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(rows())
    const w = mountSearch()
    await doSearch(w)

    const chips = w.findAll('[data-filter="severity"] button')
      .map((b) => b.text())
    expect(chips.some((t) => t.includes(i18n.global.t('log.severityUnknown')))).toBe(false)
  })
})

describe('HistorySearch — 正则与大小写', () => {
  it('打开正则开关 → 把 regex 交给后端', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(rows())
    const w = mountSearch()
    await doSearch(w)

    const regexBtn = w.findAll('button').find((b) => b.text() === '.*')
    expect(regexBtn, '没有找到正则开关').toBeDefined()
    await regexBtn!.trigger('click')
    await flushPromises()
    await doSearch(w)

    expect(logsApi.history).toHaveBeenCalledWith('prod', expect.objectContaining({
      regex: true,
    }))
  })

  it('打开大小写开关 → 把 case_sensitive 交给后端', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(rows())
    const w = mountSearch()
    await doSearch(w)

    const caseBtn = w.findAll('button').find((b) => b.text() === 'Aa')
    expect(caseBtn, '没有找到大小写开关').toBeDefined()
    await caseBtn!.trigger('click')
    await flushPromises()
    await doSearch(w)

    expect(logsApi.history).toHaveBeenCalledWith('prod', expect.objectContaining({
      case_sensitive: true,
    }))
  })

  it('后端编不过的正则（RE2 不支持反向引用与环视）提前说清楚', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(rows())
    const w = mountSearch()
    await doSearch(w)

    const regexBtn = w.findAll('button').find((b) => b.text() === '.*')
    await regexBtn!.trigger('click')
    await flushPromises()

    await w.find('#history-query').setValue('(?=foo)')
    await flushPromises()

    // 读者看到的不是「零行」，而是「这个正则这里不支持」。
    expect(w.text()).toContain('编不过')
  })
})

describe('HistorySearch — JSON 字段芯片', () => {
  it('列出这批行的 JSON 字段名', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(rows())
    const w = mountSearch()
    await doSearch(w)

    const chips = w.findAll('[data-field-chip]').map((b) => b.attributes('data-field-chip'))
    expect(chips).toContain('result')
    expect(chips).toContain('status')
  })

  it('点开一枚低基数字段 → 列出它的取值', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(rows())
    const w = mountSearch()
    await doSearch(w)

    const chip = w.findAll('[data-field-chip]').find((b) => b.attributes('data-field-chip') === 'result')
    await chip!.trigger('click')
    await flushPromises()

    // 取值清单是**面板**，不是浮层。
    expect(w.text()).toContain('ok')
    expect(w.text()).toContain('fail')
  })

  it('点一个字段值 → 把 key=value 写进查询', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(rows())
    const w = mountSearch()
    await doSearch(w)

    const chip = w.findAll('[data-field-chip]').find((b) => b.attributes('data-field-chip') === 'result')
    await chip!.trigger('click')
    await flushPromises()

    const valueBtn = w.findAll('button').find((b) => b.text().startsWith('fail'))
    await valueBtn!.trigger('click')
    await flushPromises()

    await doSearch(w)
    expect(logsApi.history).toHaveBeenCalledWith('prod', expect.objectContaining({
      query: 'result=fail',
    }))
  })

  it('字段值芯片上的行数说清是**这一页**的计数', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(rows())
    const w = mountSearch()
    await doSearch(w)

    const chip = w.findAll('[data-field-chip]').find((b) => b.attributes('data-field-chip') === 'result')
    await chip!.trigger('click')
    await flushPromises()

    // 「result=fail（3 行）」最容易被读成「筛出来有 3 行」—— 而那是**整
    // 个范围**上的后端条件。所以这一行说清它数的是这一页。
    const valueBtn = w.findAll('button').find((b) => b.text().startsWith('fail'))
    expect(valueBtn!.attributes('title')).toContain('这一页')
  })

  it('时间戳与级别不进芯片 —— 它们已经在别的列里说过了', async () => {
    vi.mocked(logsApi.history).mockResolvedValue({
      ...EMPTY,
      total: 1,
      items: [{
        timestamp: '2026-12-30T10:00:00Z', content: '{"timestamp":"x","level":"info","event":"boot"}',
        container: 'app', severity: 'info', pod: 'web-0',
      }],
    })
    const w = mountSearch()
    await doSearch(w)

    const chips = w.findAll('[data-field-chip]').map((b) => b.attributes('data-field-chip'))
    expect(chips).toContain('event')
    expect(chips).not.toContain('timestamp')
    expect(chips).not.toContain('level')
  })
})

describe('HistorySearch — 下载', () => {
  it('下载这一页，带上归属（时间戳 / Pod / 容器 / 级别）', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(rows())
    const w = mountSearch()
    await doSearch(w)

    const dl = w.findAll('button').find((b) => b.text().includes('下载'))
    expect(dl, '没有找到下载按钮').toBeDefined()
    await dl!.trigger('click')

    expect(downloadTextFile).toHaveBeenCalled()
    const [name, text] = vi.mocked(downloadTextFile).mock.calls[0]!
    expect(name).toContain('prod')
    // 跨 Pod 的检索：**哪一行是哪个副本打的**是检索最有价值的部分。
    expect(text).toContain('[web-1]')
    expect(text).toContain('[ERROR]')
    expect(text).toContain('ERROR boom')
  })

  it('没有结果时不下载', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(EMPTY)
    const w = mountSearch()
    await doSearch(w)
    // 没有结果就没有下载按钮。
    expect(w.findAll('button').find((b) => b.text().includes('下载'))).toBeUndefined()
  })
})

describe('HistorySearch — 直方图 / 模式 / 自动补全', () => {
  it('直方图来自后端的分桶统计（整个范围），不是拿这一页自己数', async () => {
    vi.mocked(logsApi.history).mockResolvedValue({
      ...rows(),
      items: [
        { timestamp: '2026-12-30T10:00:00Z', content: 'ERROR boom', container: 'app', severity: 'error', pod: 'web-0' },
      ],
    })
    vi.mocked(logsApi.historyHits).mockResolvedValue({
      backend: 'victorialogs', available: true, unavailable_reason: '',
      narrowed_from: '', step_ms: 60_000, window_floor: '', total: 9999,
      buckets: [
        { start: 1000, end: 61000, count: 3, errors: 1 },
        { start: 61000, end: 121000, count: 9996, errors: 0 },
      ],
      level_exact: false, level_approximate: false,
    })
    const w = mountSearch()
    await doSearch(w)

    // 直方图是 role="img"（一整排柱子对读屏是噪音，只报一句话）。
    expect(w.find('[role="img"]').exists(), '直方图应当出现').toBe(true)
    // **整个范围**的总数写在旁边 —— 这一页只有 1 行，但总数是 9999：
    // 这是「分布不是这一页自己数的」最直接的证据。
    expect(w.text()).toContain('9999')
    expect(w.text()).toContain('整个范围')
  })

  it('带级别条件时说清这张图是近似口径 —— 与列表的精确判定可能不一致', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(rows())
    vi.mocked(logsApi.historyHits).mockResolvedValue({
      backend: 'victorialogs', available: true, unavailable_reason: '',
      narrowed_from: '', step_ms: 60_000, window_floor: '', total: 9999,
      buckets: [{ start: 1000, end: 61000, count: 9999, errors: 1 }],
      level_exact: false, level_approximate: true,
    })
    const w = mountSearch()
    await doSearch(w)

    // 分布是后端分桶数出来的 —— 要精确判定就得把整个范围读回来逐行分类，
    // 那正是「廉价统计整个范围」要避免的。所以这张图是近似口径，而下面
    // 的列表是精确判定。读者拿图上的峰与列表里的行数对账时，差在哪必须
    // 说清楚。
    expect(w.text()).toContain('近似口径')
    expect(w.text()).toContain('精确判定')
  })

  it('不带级别条件时不提近似 —— 没有级别口径问题', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(rows())
    vi.mocked(logsApi.historyHits).mockResolvedValue({
      backend: 'victorialogs', available: true, unavailable_reason: '',
      narrowed_from: '', step_ms: 60_000, window_floor: '', total: 9999,
      buckets: [{ start: 1000, end: 61000, count: 9999, errors: 1 }],
      level_exact: false, level_approximate: false,
    })
    const w = mountSearch()
    await doSearch(w)

    expect(w.text()).not.toContain('近似口径')
  })

  it('后端分桶统计的图不报错误数 —— 报 0 是说谎', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(rows())
    vi.mocked(logsApi.historyHits).mockResolvedValue({
      backend: 'victorialogs', available: true, unavailable_reason: '',
      narrowed_from: '', step_ms: 60_000, window_floor: '', total: 9999,
      buckets: [{ start: 1000, end: 61000, count: 9999, errors: 0 }],
      level_exact: false, level_approximate: false,
    })
    const w = mountSearch()
    await doSearch(w)

    // 后端分桶统计数不出错误数 —— 级别字段名没有统一约定，按级别分组就得
    // 先知道写在哪个字段里。所以摘要一个字都不提错误数：「错误 0 行」不是
    // 「没有错误」，是「没算」。
    const summary = w.find('[role="img"]').attributes('aria-label') ?? ''
    expect(summary).not.toContain('错误')
    expect(summary).not.toContain('errors')
  })

  it('分布读不到时说清楚，不画一张空图', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(rows())
    vi.mocked(logsApi.historyHits).mockResolvedValue({
      backend: 'victorialogs', available: false,
      unavailable_reason: '连不上 VictoriaLogs',
      narrowed_from: '', step_ms: 0, window_floor: '', total: 0, buckets: [],
      level_exact: false, level_approximate: false,
    })
    const w = mountSearch()
    await doSearch(w)

    expect(w.find('[role="img"]').exists(), '读不到就不画图').toBe(false)
    expect(w.text()).toContain('读不到日志量分布')
    expect(w.text()).toContain('连不上 VictoriaLogs')
  })

  it('翻页不重拉分布 —— 条件没变，重算一次是整个范围的重扫描', async () => {
    vi.mocked(logsApi.history).mockResolvedValue({ ...rows(), has_more: true })
    vi.mocked(logsApi.historyHits).mockResolvedValue({
      backend: 'victorialogs', available: true, unavailable_reason: '',
      narrowed_from: '', step_ms: 60_000, window_floor: '', total: 10,
      buckets: [{ start: 1000, end: 61000, count: 10, errors: 0 }],
      level_exact: false, level_approximate: false,
    })
    const w = mountSearch()
    await doSearch(w)
    const first = vi.mocked(logsApi.historyHits).mock.calls.length

    await w.findAll('button').find((b) => b.text().includes('下一页'))!.trigger('click')
    await flushPromises()

    expect(vi.mocked(logsApi.history).mock.calls.length).toBeGreaterThan(1)
    expect(vi.mocked(logsApi.historyHits).mock.calls.length, '翻页不该再拉分布')
      .toBe(first)
  })

  it('没给起点时把 30 天的兜底下限说出来', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(rows())
    vi.mocked(logsApi.historyHits).mockResolvedValue({
      backend: 'victorialogs', available: true, unavailable_reason: '',
      narrowed_from: '', step_ms: 60_000,
      window_floor: '2026-12-03T00:00:00Z', total: 5,
      buckets: [{ start: 1000, end: 61000, count: 5, errors: 0 }],
      level_exact: false, level_approximate: false,
    })
    const w = mountSearch()
    await doSearch(w)
    // 图上只有 30 天，得让读者知道 —— 否则以为这是全部历史。
    expect(w.text()).toContain('30 天')
    expect(w.text()).toContain('2026-12-03T00:00:00Z')
  })

  it('没有行时不画直方图 —— 空图会被读成「这段时间没日志」', async () => {
    vi.mocked(logsApi.history).mockResolvedValue({ ...EMPTY, items: [] })
    const w = mountSearch()
    await doSearch(w)
    expect(w.find('[role="img"]').exists()).toBe(false)
  })

  it('模式面板：默认关着，点开才列出模板与计数', async () => {
    i18n.global.locale.value = 'zh-CN'
    vi.mocked(logsApi.history).mockResolvedValue({
      ...rows(),
      items: [
        { timestamp: '2026-12-30T10:00:00Z', content: 'GET /healthz 200', container: 'app', severity: 'info', pod: 'web-0' },
        { timestamp: '2026-12-30T10:00:01Z', content: 'GET /healthz 500', container: 'app', severity: 'error', pod: 'web-0' },
      ],
    })
    const w = mountSearch()
    await doSearch(w)

    expect(w.find('#history-pattern-panel').exists(), '模式面板默认不该出现').toBe(false)
    const toggle = w.findAll('button').find((b) => b.text().includes('日志模式'))
    expect(toggle, '找不到模式开关').toBeDefined()
    await toggle!.trigger('click')
    await flushPromises()

    const panel = w.find('#history-pattern-panel')
    expect(panel.exists()).toBe(true)
    // 两行归一化后是同一条模板（200 / 500 是 <N>）。
    expect(panel.text()).toContain('<N>')
  })

  it('模式面板「只看这一类」把片段写进查询并重查（筛选是后端条件）', async () => {
    i18n.global.locale.value = 'zh-CN'
    vi.mocked(logsApi.history).mockResolvedValue({
      ...rows(),
      items: [
        { timestamp: '2026-12-30T10:00:00Z', content: 'connection refused to db', container: 'app', severity: 'error', pod: 'web-0' },
        { timestamp: '2026-12-30T10:00:01Z', content: 'connection refused to db', container: 'app', severity: 'error', pod: 'web-0' },
      ],
    })
    const w = mountSearch()
    await doSearch(w)
    const callsBefore = vi.mocked(logsApi.history).mock.calls.length

    await w.findAll('button').find((b) => b.text().includes('日志模式'))!.trigger('click')
    await flushPromises()
    // 「只看这一类」是 title / aria-label，不是按钮文字（按钮里只有 ✓/+ 图标）。
    const includeBtn = w.findAll('#history-pattern-panel button')
      .find((b) => (b.attributes('title') ?? '').includes('只看这一类'))
    expect(includeBtn, '找不到「只看这一类」').toBeDefined()
    await includeBtn!.trigger('click')
    await flushPromises()

    // 片段进了查询框…
    expect((w.find('#history-query').element as HTMLInputElement).value).toContain('connection refused')
    // …而且触发了重新检索（这一页的筛选是后端条件）。
    expect(vi.mocked(logsApi.history).mock.calls.length).toBeGreaterThan(callsBefore)
  })

  it('查询框带 combobox 语义与候选列表的 id', async () => {
    vi.mocked(logsApi.history).mockResolvedValue(rows())
    const w = mountSearch()
    await doSearch(w)
    const input = w.find('#history-query')
    expect(input.attributes('role')).toBe('combobox')
    expect(input.attributes('aria-controls')).toBe('history-query-suggestions')
  })
})
