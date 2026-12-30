/**
 * AI 面板片段同步的行为契约：跟着屏幕走，但不串台。
 */
import { beforeEach, describe, expect, it } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useAiStore } from '@/stores/ai'

describe('ai store · refreshAnalyzeSource', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('面板开着且正在分析同一个 Pod 时，片段与范围一起更新', () => {
    const ai = useAiStore()
    ai.openAnalyze({ namespace: 'default', name: 'web-0', logContent: 'old', scope: '' })
    ai.refreshAnalyzeSource('default', 'web-0', 'new lines', 'level>=error')
    expect(ai.pod?.logContent).toBe('new lines')
    expect(ai.pod?.scope).toBe('level>=error')
  })

  it('面板关着时什么都不做', () => {
    const ai = useAiStore()
    ai.openAnalyze({ namespace: 'default', name: 'web-0', logContent: 'old' })
    ai.close()
    ai.refreshAnalyzeSource('default', 'web-0', 'new', '')
    expect(ai.pod).toBeNull()
  })

  it('关闭之后不碰日志片段（面板没了，片段也没了）', () => {
    const ai = useAiStore()
    ai.openAnalyze({ namespace: 'default', name: 'web-0', logContent: 'old' })
    ai.close()
    ai.refreshAnalyzeSource('default', 'web-0', 'new', '')
    expect(ai.pod).toBeNull()
  })

  it('别的 Pod 的刷新不串台', () => {
    const ai = useAiStore()
    ai.openAnalyze({ namespace: 'default', name: 'web-0', logContent: 'old' })
    ai.refreshAnalyzeSource('default', 'web-1', 'other pod', '')
    expect(ai.pod?.logContent).toBe('old')
  })

  it('事件入口的证据随 openAnalyze 设置、随 close 清空', () => {
    const ai = useAiStore()
    ai.openAnalyze({
      namespace: 'default', name: 'web-0', logContent: '',
      context: 'RAW EVENTS', contextSummary: 's', contextIsUserSupplied: true,
    })
    expect(ai.pod?.context).toBe('RAW EVENTS')
    expect(ai.pod?.contextSummary).toBe('s')
    expect(ai.pod?.contextIsUserSupplied).toBe(true)
    ai.close()
    expect(ai.pod).toBeNull()
  })

  it('新一次打开不带上一次的证据', () => {
    const ai = useAiStore()
    ai.openAnalyze({
      namespace: 'default', name: 'web-0', logContent: '',
      context: 'RAW', contextSummary: 's',
    })
    ai.openAnalyze({ namespace: 'd', name: 'p', logContent: 'x' })
    expect(ai.pod?.context).toBeUndefined()
    expect(ai.pod?.contextSummary).toBeUndefined()
  })
})

describe('AI store — 证据形态不被串台', () => {
  it('事件提问那条路不会被日志筛选覆盖', () => {
    // **关键的一条。**
    //
    // 事件提问的证据是事件原文（context），不是日志行。日志筛选一变就
    // 把它换成日志，于是发出去的变成「日志 + 事件原文」两份证据 ——
    // 而面板上的披露只说了一种，读者不知道自己发出去的是两份。
    //
    // 而且那不是读者要的：他是**看着事件**问的。
    const ai = useAiStore()
    ai.openAnalyze({
      namespace: 'default', name: 'web-1',
      logContent: '',
      context: 'Warning OOMKilled',
      contextIsUserSupplied: true,
      scope: 'events=3',
    })
    ai.refreshAnalyzeSource('default', 'web-1', 'some log line', 'level=error')
    expect(ai.pod?.logContent).toBe('')
    expect(ai.pod?.context).toBe('Warning OOMKilled')
  })

  it('日志那条路照旧跟着筛选走', () => {
    // 过滤 → 问 → 再过滤 → 再问 是主流程 —— 日志片段必须跟着屏幕走。
    const ai = useAiStore()
    ai.openAnalyze({ namespace: 'default', name: 'web-1', logContent: 'old line' })
    ai.refreshAnalyzeSource('default', 'web-1', 'new line', 'level=error')
    expect(ai.pod?.logContent).toBe('new line')
    expect(ai.pod?.scope).toBe('level=error')
  })

  it('节点那条路不会被日志覆盖', () => {
    // 节点的事实是**结构化**的（状态、原因、余量），塞进日志会让模型按
    // 日志的读法去读它。
    //
    // 命名空间用同一个 —— `refreshAnalyzeSource` 先比 namespace 与 name，
    // 两者都要对得上才会走到那几行守卫。
    const ai = useAiStore()
    ai.openNode({
      kind: 'node', namespace: 'default', name: 'worker-7',
      logContent: '', context: '# Cluster: demo',
    })
    ai.refreshAnalyzeSource('default', 'worker-7', 'some log line', 'level=error')
    expect(ai.pod?.logContent).toBe('')
    expect(ai.pod?.context).toBe('# Cluster: demo')
  })
})

describe('ai store — 工作负载目标与 Pod 目标不串台', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('Pod 的刷新不覆盖同名工作负载的片段', () => {
    // 一个叫 `web` 的 Deployment 和一个叫 `web` 的 Pod 可以同时存在。
    // 只比 ns+name 的话，Pod 页的一次筛选刷新会把多副本片段覆成
    // 一个进程的行 —— 模型会以为这是同一个容器。
    const ai = useAiStore()
    ai.openAnalyze({
      kind: 'workload', workloadKind: 'Deployment',
      namespace: 'default', name: 'web',
      logContent: '[web-1/app] old',
    })
    ai.refreshAnalyzeSource('default', 'web', 'pod line', 'level=error')
    expect(ai.pod?.logContent).toBe('[web-1/app] old')
  })

  it('工作负载的刷新不覆盖同名 Pod 的片段', () => {
    const ai = useAiStore()
    ai.openAnalyze({
      namespace: 'default', name: 'web', logContent: 'pod line',
    })
    ai.refreshAnalyzeSource('default', 'web', '[web-1/app] agg', '', 'Deployment')
    expect(ai.pod?.logContent).toBe('pod line')
  })

  it('同一个工作负载的刷新照常更新（带 kind 也一样）', () => {
    const ai = useAiStore()
    ai.openAnalyze({
      kind: 'workload', workloadKind: 'Deployment',
      namespace: 'default', name: 'web',
      logContent: '[web-1/app] old', scope: 'lines=1/1',
    })
    ai.refreshAnalyzeSource('default', 'web', '[web-1/app] new', 'lines=2/4', 'Deployment')
    expect(ai.pod?.logContent).toBe('[web-1/app] new')
    expect(ai.pod?.scope).toBe('lines=2/4')
  })

  it('另一种工作负载类型也不算同一个目标', () => {
    // Deployment web 与 StatefulSet web 同名：一个是 ReplicaSet 的哈希名，
    // 一个是 `web-0` 固定名 —— 两份不同的轴。
    const ai = useAiStore()
    ai.openAnalyze({
      kind: 'workload', workloadKind: 'Deployment',
      namespace: 'default', name: 'web',
      logContent: '[web-1/app] old',
    })
    ai.refreshAnalyzeSource('default', 'web', '[web-0/app] sts', '', 'StatefulSet')
    expect(ai.pod?.logContent).toBe('[web-1/app] old')
  })

  it('工作负载的 request 保留 workloadKind', () => {
    const ai = useAiStore()
    ai.openAnalyze({
      kind: 'workload', workloadKind: 'StatefulSet',
      namespace: 'default', name: 'db', logContent: 'x',
    })
    expect(ai.pod?.kind).toBe('workload')
    expect(ai.pod?.workloadKind).toBe('StatefulSet')
  })
})

describe('AI 上下文取样时刻（08-P3-3）', () => {
  it('带 context 的请求自动盖取样时刻，不带 context 的不盖', () => {
    const ai = useAiStore()
    ai.openAnalyze({
      namespace: 'default', name: 'p', logContent: '',
      context: 'RAW EVENTS', contextSummary: 'x',
    })
    expect(ai.pod?.contextTakenAt).toMatch(/^\d{4}-\d{2}-\d{2}T/)

    ai.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a' })
    expect(ai.pod?.contextTakenAt).toBeUndefined()
  })

  it('上一次的取样时刻不串到下一次打开', () => {
    const ai = useAiStore()
    ai.openAnalyze({
      namespace: 'default', name: 'p', logContent: '',
      context: 'SNAPSHOT',
      contextTakenAt: '2026-12-25T08:00:00.000Z',
    })
    ai.openAnalyze({
      namespace: 'default', name: 'p', logContent: '',
      context: 'RAW EVENTS', contextSummary: 'y',
    })
    expect(ai.pod?.contextTakenAt).not.toBe('2026-12-25T08:00:00.000Z')
    expect(ai.pod?.contextTakenAt).toMatch(/^\d{4}-\d{2}-\d{2}T/)
  })

  it('已带的取样时刻不被覆盖（后端快照的 as_of 优先）', () => {
    const ai = useAiStore()
    ai.openAnalyze({
      namespace: 'default', name: 'p', logContent: '',
      context: 'SNAPSHOT',
      contextTakenAt: '2026-12-25T08:00:00.000Z',
    })
    expect(ai.pod?.contextTakenAt).toBe('2026-12-25T08:00:00.000Z')
  })
})


// ── 关掉面板不清答案（导出要用它）────────────────────────────────────
//
// 答案留在 store 里是因为导出按钮在 Pod 详情页工具栏、面板是 App.vue 的
// 兄弟组件 —— 关面板去读日志再导出，是读者的正常动线。
//
// 「上一问的答案不该被当成本次的结论」由 `bindLastAnswerTo` 保证：换到另一个
// 对象时清掉属于旧对象的那条。**而空目标不算换对象** —— 关面板时 `pod` 被
// 置 null，`currentTargetKey` 变成空串；把它当作换目标会立刻清掉答案，正好
// 抵消这条修复。

describe('答案的生命周期', () => {
  it('close() 不清答案', async () => {
    const { useAiStore } = await import('@/stores/ai')
    const ai = useAiStore()
    ai.setLastAnswer('根因是缓存击穿', 'gpt-4o-mini')
    ai.close()
    expect(ai.lastAnswer).toBe('根因是缓存击穿')
  })

  it('空目标不清答案（关面板时 currentTargetKey 是空串）', async () => {
    const { useAiStore } = await import('@/stores/ai')
    const ai = useAiStore()
    ai.bindLastAnswerTo('pod||default|web-0')
    ai.setLastAnswer('根因', 'gpt-4o-mini')
    ai.bindLastAnswerTo('')   // 面板关闭
    expect(ai.lastAnswer, '空目标不是换对象').toBe('根因')
  })

  it('换到另一个对象时清掉属于旧对象的答案', async () => {
    const { useAiStore } = await import('@/stores/ai')
    const ai = useAiStore()
    ai.bindLastAnswerTo('pod||default|web-0')
    ai.setLastAnswer('web-0 的根因', 'gpt-4o-mini')
    ai.bindLastAnswerTo('pod||default|web-1')
    expect(ai.lastAnswer, '换 Pod 后旧答案不能被当成本次结论').toBe('')
  })
})
