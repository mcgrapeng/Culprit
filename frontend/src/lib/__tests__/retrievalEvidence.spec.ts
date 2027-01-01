/**
 * 服务端取证行 → 结构（时间戳 / 级别 / 归属 / 正文）。
 *
 * 形状由后端 `ai_retrieval._attributed` 决定，与
 * `domain/services/aiCitations.ts` 的 `attributedEvidenceLine` 同一份契约。
 * 解析错了会让证据列表显示错误的组 / 容器 —— 那是关于「哪一行是哪个副本
 * 说的」的假事实。
 */
import { describe, expect, it } from 'vitest'
import { parseRetrievalLine } from '../retrievalEvidence'

describe('parseRetrievalLine', () => {
  it('拆出时间戳、级别、pod/container 与正文', () => {
    const l = parseRetrievalLine(
      '2026-01-01T00:00:01Z [error] [web-1/app] boom connection refused',
    )
    expect(l.timestamp).toBe('2026-01-01T00:00:01Z')
    expect(l.severity).toBe('error')
    expect(l.pod).toBe('web-1')
    expect(l.container).toBe('app')
    expect(l.content).toBe('boom connection refused')
  })

  it('没有级别时把唯一的方括号读成归属（后端 unknown 不印级别）', () => {
    const l = parseRetrievalLine('2026-01-01T00:00:01Z [web-1/app] plain')
    expect(l.severity).toBe('')
    expect(l.pod).toBe('web-1')
    expect(l.container).toBe('app')
    expect(l.content).toBe('plain')
  })

  it('只有容器名时 pod 留空', () => {
    const l = parseRetrievalLine('2026-01-01T00:00:01Z [info] [sidecar] hello')
    expect(l.pod).toBe('')
    expect(l.container).toBe('sidecar')
  })

  it('content 里的方括号不被当成前缀', () => {
    const l = parseRetrievalLine('2026-01-01T00:00:01Z [info] [app] [WARN] x')
    expect(l.content).toBe('[WARN] x')
  })

  it('没有前缀的行原样保留为正文（不丢证据）', () => {
    const l = parseRetrievalLine('just a bare line')
    expect(l.content).toBe('just a bare line')
    expect(l.severity).toBe('')
    expect(l.pod).toBe('')
    expect(l.raw).toBe('just a bare line')
  })

  it('raw 与输入逐字相同（引用角标按整行匹配）', () => {
    const raw = '2026-01-01T00:00:01Z [error] [web-1/app] boom'
    expect(parseRetrievalLine(raw).raw).toBe(raw)
  })
})
