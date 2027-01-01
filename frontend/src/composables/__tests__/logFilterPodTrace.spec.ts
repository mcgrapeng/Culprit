/**
 * 过滤器的 pod 条件、trace 向后兼容、JSON 字段名缓存的行为契约。
 *
 * pod 条件是聚合页的维度：带 `pod` 字段的行精确匹配（`web-1` 不命中
 * `web-10`）。**没有 `pod` 字段的行（单 Pod 面板）不满足这个条件** ——
 * 与后端 `log_match.py` 同一条线，两个面板必须给出同一个答案。
 */
import { describe, expect, it } from 'vitest'
import { ref } from 'vue'
import { useLogFilters, lineJsonFieldNames } from '../useLogFilters'
import { collectJsonFieldNames } from '@/lib/logJson'
import type { LogLineOut } from '@/api/types'

type PodLine = LogLineOut & { pod?: string }

function line(content: string, severity: LogLineOut['severity'] = 'info', container = 'main', pod?: string): PodLine {
  const l: PodLine = { timestamp: '2026-01-01T00:00:00Z', severity, container, content }
  if (pod !== undefined) l.pod = pod
  return l
}

describe('useLogFilters — pod 条件', () => {
  it('pod:web-1 精确匹配带 pod 字段的行（不命中 web-10）', () => {
    const lines = ref<readonly PodLine[]>([
      line('a', 'info', 'main', 'web-1'),
      line('b', 'info', 'main', 'web-10'),
      line('c', 'info', 'main', 'api-1'),
    ])
    const { filtered } = useLogFilters({ lines, search: ref('pod:web-1'), minSeverity: ref(0) })
    expect(filtered.value.map((l) => l.content)).toEqual(['a'])
  })

  it('pod 匹配忽略大小写', () => {
    const lines = ref<readonly PodLine[]>([
      line('a', 'info', 'main', 'Web-1'),
      line('b', 'info', 'main', 'web-2'),
    ])
    const { filtered } = useLogFilters({ lines, search: ref('pod:web-1'), minSeverity: ref(0) })
    expect(filtered.value.map((l) => l.content)).toEqual(['a'])
  })

  it('-pod:web-1 是排除', () => {
    const lines = ref<readonly PodLine[]>([
      line('a', 'info', 'main', 'web-1'),
      line('b', 'info', 'main', 'web-2'),
    ])
    const { filtered } = useLogFilters({ lines, search: ref('-pod:web-1'), minSeverity: ref(0) })
    expect(filtered.value.map((l) => l.content)).toEqual(['b'])
  })

  it('没有 pod 字段的行不满足 pod: 条件（不回落成文本匹配）', () => {
    // 单 Pod 页的行没有 pod 字段：条件不成立。
    //
    // 以前这里回落成「文本里含 pod:<value>」—— 同一个查询在实时面板
    // （回落，命中）与取证（后端严格，不命中）给出不同的行集。后端严格
    // 语义是唯一权威：没有归属就是没有，猜一个会拉进无关的行。
    const lines = ref<readonly PodLine[]>([
      line('pod:web-1 is crashing'),
      line('just foo here'),
    ])
    const { filtered } = useLogFilters({ lines, search: ref('pod:web-1'), minSeverity: ref(0) })
    expect(filtered.value).toEqual([])
  })

  it('没有归属字段时 -pod:web-1 也不排除任何行（排除项同样不成立）', () => {
    const lines = ref<readonly PodLine[]>([
      line('pod:web-1 is crashing'),
      line('just foo here'),
    ])
    const { filtered } = useLogFilters({ lines, search: ref('-pod:web-1'), minSeverity: ref(0) })
    expect(filtered.value.map((l) => l.content)).toEqual(['pod:web-1 is crashing', 'just foo here'])
  })
})

describe('useLogFilters — trace 条件（向后兼容）', () => {
  const tid = '11111111-2222-3333-4444-555555555555'

  it('默认走 cachedTraceId：行里嵌的 UUID 命中', () => {
    const lines = ref<readonly LogLineOut[]>([
      line(`started ${tid}`),
      line('unrelated noise'),
    ])
    const { filtered, traceFilterActive } = useLogFilters({ lines, search: ref(`trace:${tid}`), minSeverity: ref(0) })
    expect(traceFilterActive.value).toBe(true)
    expect(filtered.value.map((l) => l.content)).toEqual([`started ${tid}`])
  })

  it('traceIdOf 选项仍然生效且优先于默认行为（签名不变）', () => {
    // 面板画竖条用的是 applicationSessionId —— traceIdOf 注入的是它，
    // 行里嵌的另一个 UUID（httpRequestId）不该赢。
    const custom = 'aaaaaaa1-1111-2222-3333-444455555555'
    const lines = ref<readonly LogLineOut[]>([
      line(`session=${custom} request=${tid}`),
      line(`session=other request=${tid}`),
    ])
    const traceIdOf = (l: LogLineOut): string | null =>
      l.content.match(/session=([0-9a-f-]{8,})/)?.[1] ?? null
    const { filtered } = useLogFilters({ lines, search: ref(`trace:${custom}`), minSeverity: ref(0), traceIdOf })
    expect(filtered.value).toHaveLength(1)
    expect(filtered.value[0].content).toContain(custom)
  })

  it('引号包裹的 trace payload 照样命中（container:"app" 同理）', () => {
    const lines = ref<readonly LogLineOut[]>([
      line(`a ${tid}`),
      line('b'),
      line('c', 'info', 'app'),
      line('d', 'info', 'sidecar'),
    ])
    const { filtered } = useLogFilters({ lines, search: ref(`trace:"${tid}"`), minSeverity: ref(0) })
    expect(filtered.value.map((l) => l.content)).toEqual([`a ${tid}`])
    const { filtered: byContainer } = useLogFilters({ lines, search: ref('container:"app"'), minSeverity: ref(0) })
    expect(byContainer.value.map((l) => l.content)).toEqual(['c'])
  })
})

describe('useLogFilters — JSON 字段名缓存', () => {
  it('lineJsonFieldNames 与 collectJsonFieldNames 的语义逐行一致（非 JSON 行为空列表）', () => {
    const plain = line('plain text, not json')
    const json = line('{"Result":1,"status":200}')
    const broken = line('{"trailing":')
    const arrayish = line('[1,2,3]')
    expect(lineJsonFieldNames(plain)).toEqual([])
    expect(lineJsonFieldNames(broken)).toEqual([])
    expect(lineJsonFieldNames(arrayish)).toEqual([])
    expect(lineJsonFieldNames(json)).toEqual(['result', 'status'])
    // 同一行对象重复调用命中缓存（同一数组引用 = 没有重复解析）。
    expect(lineJsonFieldNames(json)).toBe(lineJsonFieldNames(json))
    // 并集与全量收集一致 —— 缓存不许改变语义。
    const all = [plain, json, broken, arrayish]
    const union = new Set(all.flatMap(lineJsonFieldNames))
    expect(union).toEqual(collectJsonFieldNames(all.map((l) => l.content)))
  })

  it('lines 换成含新字段的新对象后，key=value 认得出新字段（不再误判回落子串）', () => {
    const l1 = line('{"other":"x"}')
    const lines = ref<readonly LogLineOut[]>([l1])
    const { filtered } = useLogFilters({ lines, search: ref('status=200'), minSeverity: ref(0) })
    // 此刻这批日志没有 status 字段 → a=b 式回落子串：l1 里没有字面量 status=200。
    expect(filtered.value).toHaveLength(0)
    const l2 = line('{"status":200}')
    lines.value = [l1, l2]
    // status 成了字段 → 值条件：命中 l2；l1 是 JSON 但没有这个字段 → unknown
    // （保留，与后端 `_json_state` 同一口径：读不出字段不构成排除的理由）。
    expect(filtered.value.map((l) => l.content))
      .toEqual(['{"other":"x"}', '{"status":200}'])
  })

  it('同一行对象被复用（数组换了引用、行没换）时不重复解析出新 key', () => {
    const l1 = line('{"status":200}')
    const lines = ref<readonly LogLineOut[]>([l1])
    const { filtered } = useLogFilters({ lines, search: ref('status=200'), minSeverity: ref(0) })
    expect(filtered.value).toHaveLength(1)
    // 数组换成同一批行对象：缓存命中，结果稳定。
    lines.value = [l1]
    expect(filtered.value.map((l) => l.content)).toEqual(['{"status":200}'])
  })
})
