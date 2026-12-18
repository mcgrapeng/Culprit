import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest'
import { downloadTextFile, evidenceFilename } from '../download'

describe('downloadTextFile', () => {
  let clicks: string[] = []
  let revoked: string[] = []

  beforeEach(() => {
    clicks = []
    revoked = []
    ;(globalThis as any).URL.createObjectURL = vi.fn(() => 'blob:mock')
    ;(globalThis as any).URL.revokeObjectURL = vi.fn((u: string) => revoked.push(u))
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      clicks.push(this.download)
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.useRealTimers()
  })

  it('clicks a link carrying the given filename', () => {
    downloadTextFile('report.html', '<html></html>')
    expect(clicks).toEqual(['report.html'])
  })

  it('builds a Blob URL rather than a data: URL', () => {
    downloadTextFile('report.html', '<html></html>')
    expect((globalThis as any).URL.createObjectURL).toHaveBeenCalled()
    const blob = (globalThis as any).URL.createObjectURL.mock.calls[0][0]
    expect(blob).toBeInstanceOf(Blob)
    expect(blob.type).toContain('text/html')
  })

  it('revokes the URL eventually (not immediately — that cancels the download)', () => {
    vi.useFakeTimers()
    downloadTextFile('report.html', '<html></html>')
    expect(revoked).toEqual([])
    vi.advanceTimersByTime(10_000)
    expect(revoked).toEqual(['blob:mock'])
  })
})

describe('evidenceFilename', () => {
  it('names the file after the pod', () => {
    expect(evidenceFilename('default', 'web-1')).toBe(
      'culprit-evidence-default-web-1.html',
    )
  })

  it('keeps the name to safe characters', () => {
    // 一个带 `/` 的名字会让下载落到别的目录去。
    expect(evidenceFilename('ns', 'a/b')).toBe('culprit-evidence-ns-a_b.html')
    expect(evidenceFilename('ns', 'a"b')).toBe('culprit-evidence-ns-a_b.html')
  })

  it('never produces an empty name', () => {
    expect(evidenceFilename('', '')).toContain('pod')
  })
})
