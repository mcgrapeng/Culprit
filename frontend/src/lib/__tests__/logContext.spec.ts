/**
 * 行的前后上下文 —— grep -C 的那件事。
 */
import { describe, expect, it } from 'vitest'
import { contextAround, DEFAULT_CONTEXT_RADIUS, MAX_CONTEXT_RADIUS } from '../logContext'

const lines = ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h', 'i']

describe('contextAround', () => {
  it('取中间一行的前后各 radius 行', () => {
    expect(contextAround(lines, 4, 2)).toEqual({
      before: ['c', 'd'],
      after: ['f', 'g'],
      index: 4,
    })
  })

  it('第一行前面没有东西（不绕回、不补空行）', () => {
    expect(contextAround(lines, 0, 2)).toEqual({
      before: [],
      after: ['b', 'c'],
      index: 0,
    })
  })

  it('最后一行后面没有东西', () => {
    expect(contextAround(lines, 8, 2)).toEqual({
      before: ['g', 'h'],
      after: [],
      index: 8,
    })
  })

  it('半径大于可用行数时按边界截断', () => {
    expect(contextAround(lines, 1, DEFAULT_CONTEXT_RADIUS)).toEqual({
      before: ['a'],
      after: ['c', 'd', 'e'],
      index: 1,
    })
  })

  it('下标越界 / 半径非正 → 空上下文，index 为 -1', () => {
    expect(contextAround(lines, -1, 2)).toEqual({ before: [], after: [], index: -1 })
    expect(contextAround(lines, 99, 2)).toEqual({ before: [], after: [], index: -1 })
    expect(contextAround(lines, 4, 0)).toEqual({ before: [], after: [], index: -1 })
  })

  it('空数组不受影响', () => {
    expect(contextAround([], 0, 2)).toEqual({ before: [], after: [], index: -1 })
  })

  it('半径常量是合理值', () => {
    expect(DEFAULT_CONTEXT_RADIUS).toBe(3)
    expect(MAX_CONTEXT_RADIUS).toBe(10)
  })
})
