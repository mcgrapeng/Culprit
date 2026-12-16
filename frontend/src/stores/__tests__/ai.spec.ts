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
