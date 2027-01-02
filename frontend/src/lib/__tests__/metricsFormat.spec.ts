/**
 * 资源用量的格式化。
 *
 * 守的是三件事：
 *
 * 1. **读不到是 `—`，不是 0** —— 0 是一句关于资源的事实；
 * 2. 字节换算成人类能读的单位（`402653184` 读者读不出来）；
 * 3. 核的单位选择（小核写毫核，大核写核）。
 */
import { describe, expect, it } from 'vitest'

import { formatBytes, formatCores, formatPct } from '@/lib/metricsFormat'

describe('formatBytes', () => {
  it('把字节换算成二进制单位', () => {
    expect(formatBytes(1024)).toBe('1.0 KiB')
    expect(formatBytes(128 * 1024 ** 2)).toBe('128.0 MiB')
    expect(formatBytes(1024 ** 3)).toBe('1.0 GiB')
  })

  it('字节以下不写小数', () => {
    expect(formatBytes(512)).toBe('512 B')
    expect(formatBytes(0)).toBe('0 B')
  })

  it('读不到是破折号，不是 0', () => {
    expect(formatBytes(null)).toBe('—')
    expect(formatBytes(undefined)).toBe('—')
    expect(formatBytes(Number.NaN)).toBe('—')
  })
})

describe('formatCores', () => {
  it('小于 0.1 核写毫核', () => {
    expect(formatCores(0.03)).toBe('30m')
    expect(formatCores(0.1)).toBe('0.1')
  })

  it('普通的核数去掉多余的零', () => {
    expect(formatCores(2)).toBe('2')
    expect(formatCores(1.5)).toBe('1.5')
  })

  it('读不到是破折号，不是 0', () => {
    expect(formatCores(null)).toBe('—')
    expect(formatCores(undefined)).toBe('—')
  })

  it('真的 0 就是 0', () => {
    expect(formatCores(0)).toBe('0')
  })
})

describe('formatPct', () => {
  it('小的百分比保留一位，大的取整', () => {
    expect(formatPct(0)).toBe('0%')
    expect(formatPct(4.25)).toBe('4.3%')
    expect(formatPct(45.6)).toBe('46%')
  })

  it('读不到是破折号，不是 0%', () => {
    // 这一条是整个 A4 的核心：读不到不能被印成「0%」——
    // 那会让读者以为「这个 Pod 一点 CPU 都没用」。
    expect(formatPct(null)).toBe('—')
    expect(formatPct(undefined)).toBe('—')
  })
})
