/**
 * 过滤器的 pod 条件、trace 向后兼容、JSON 字段名缓存的行为契约。
 *
 * pod 条件是聚合页的维度：带 `pod` 字段的行精确匹配（`web-1` 不命中
 * `web-10`）；不带该字段的单 Pod 行回落成文本匹配 —— 旧搜索词的行为不丢。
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

  it('无 pod 字段的行回落文本匹配：按老 token 形态 pod:<value> 子串命中', () => {
    // 单 Pod 页没有 pod 字段：`pod:foo` 的旧行为是「pod:foo 当子串搜」，
    // 回落必须保住这个语义，而不是悄悄扩大成搜 foo。
    const lines = ref<readonly PodLine[]>([
      line('pod:web-1 is crashing'),
      line('just foo here'),
    ])
    const { filtered } = useLogFilters({ lines, search: ref('pod:web-1'), minSeverity: ref(0) })
    expect(filtered.value.map((l) => l.content)).toEqual(['pod:web-1 is crashing'])
  })

  it('pod 回落也吃正则/大小写选项（与 text 条件同口径）', () => {
    const lines = ref<readonly PodLine[]>([
      line('POD:WEB-1 is crashing'),
      line('pod:web-1 is crashing'),
    ])
    const { filtered } = useLogFilters({
      lines, search: ref('pod:web-1'), minSeverity: ref(0), caseSensitive: ref(true),
    })
    // 区分大小写：只有字面含 pod:web-1 的行命中，POD:WEB-1 不算。
    expect(filtered.value.map((l) => l.content)).toEqual(['pod:web-1 is crashing'])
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
    // status 成了字段 → 值条件：命中 l2；l1 是 JSON 但没有这个字段 → 不命中。
    expect(filtered.value.map((l) => l.content)).toEqual(['{"status":200}'])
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
