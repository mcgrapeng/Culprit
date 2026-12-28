/**
 * 严重度格子的四色契约 —— Acuity Cell Rule 的闸门。
 *
 * DESIGN.md 的 Acuity Cell Rule：「四个颜色只说四件事：立即处理（红）/
 * 需要看一眼（琥珀）/ 稳定（绿）/ 没有级别（灰）」。Verdict Cell Rule 再
 * 加一条：「同一个对象的严重度格子在全局只有一种颜色 …… 不允许某处用胶囊、
 * 另一处用圆点」。
 *
 * 而 LogViewer 与 AggregatedLogStage 曾经各写了一份映射：同一条 `debug`
 * 行在单 Pod 面板是灰的、在聚合舞台是绿的 —— 一份映射在聚合舞台把
 * 「未知级别」读成「稳定」，另一份在日志面板把「debug」读成「没有级别」。
 * 读者要么重新学一遍图例，要么把一行 debug 读成「这一行是健康的」。
 *
 * 这条闸门把映射钉在四个语义上：颜色跟着**级别**走，不跟着**它在哪个界面**
 * 走。
 */
import { describe, expect, it } from 'vitest'
import { severityAcuityClass } from '@/lib/severityAcuity'

/** 故障桶：与 `useLogSeverityCounts` / `isErrorSeverity` 同一张表。 */
const ERROR_KEYS = ['error', 'err', 'critical', 'fatal', 'alert', 'emergency']
const WARN_KEYS = ['warn', 'warning']
const INFO_KEYS = ['info', 'notice']
const DEBUG_KEYS = ['trace', 'debug']

describe('severityAcuityClass：四个颜色只说四件事', () => {
  it('故障级别是红的（act now）', () => {
    for (const s of ERROR_KEYS) {
      expect(severityAcuityClass(s), `${s} 应当是红的`).toBe('bg-error')
    }
  })

  it('告警级别是琥珀的（look at it）', () => {
    for (const s of WARN_KEYS) {
      expect(severityAcuityClass(s), `${s} 应当是琥珀的`).toBe('bg-warning')
    }
  })

  it('信息级别是绿的（stable）', () => {
    for (const s of INFO_KEYS) {
      expect(severityAcuityClass(s), `${s} 应当是绿的`).toBe('bg-success')
    }
  })

  it('trace / debug 是灰的 —— 它们没有需要人看的级别，不是「稳定」', () => {
    // 这条就是聚合舞台原来错的那一档：fallthrough 落到 `bg-success`，
    // 于是一条 debug 行在聚合舞台上读成「稳定」，在日志面板读成「没有级别」。
    for (const s of DEBUG_KEYS) {
      expect(severityAcuityClass(s), `${s} 不应当是绿的（那是「稳定」）`).not.toBe('bg-success')
      expect(severityAcuityClass(s), `${s} 应当是灰的（没有级别）`).toBe(
        'bg-muted-foreground/80',
      )
    }
  })

  it('未识别的级别也是灰的，而且比 debug 再暗一档', () => {
    // 「分类器根本没读出级别」比「读出来了，是 debug」更弱一档 —— 未知行的
    // 计数在上面那排芯片里已经写着，行首的格子只需要说「没有级别」。
    for (const s of ['unknown', '', 'garbage', 'noticeable']) {
      expect(severityAcuityClass(s), `${JSON.stringify(s)} 不应当是绿的`).not.toBe('bg-success')
      expect(severityAcuityClass(s), `${JSON.stringify(s)} 应当是未知那一档灰`).toBe(
        'bg-muted-foreground/65',
      )
    }
  })

  it('空值与 null 不猜成绿 —— 没有级别不是「稳定」', () => {
    expect(severityAcuityClass(null)).toBe('bg-muted-foreground/65')
    expect(severityAcuityClass(undefined)).toBe('bg-muted-foreground/65')
  })

  it('大小写不敏感（后端给的级别词不保证大小写）', () => {
    expect(severityAcuityClass('ERROR')).toBe('bg-error')
    expect(severityAcuityClass('Warning')).toBe('bg-warning')
    expect(severityAcuityClass('INFO')).toBe('bg-success')
    expect(severityAcuityClass('Debug')).toBe('bg-muted-foreground/80')
  })

  it('debug / trace 与 unknown 都是灰 —— 两个界面因此同色', () => {
    // 这一条是 Verdict Cell Rule 的行级版本：同一条日志在两个界面上必须是
    // 同一种颜色。LogViewer 与 AggregatedLogStage 现在都调这个函数，所以
    // 「同色」由**同一份映射**保证，而不是靠两处分别写对。
    expect(severityAcuityClass('debug')).toBe(severityAcuityClass('trace'))
  })
})
