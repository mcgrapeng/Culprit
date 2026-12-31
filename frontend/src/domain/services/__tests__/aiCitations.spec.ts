/**
 * 答案里的引用 → 发出去的日志行号。
 *
 * 匹配规则是**整行精确相等**，不做模糊匹配：猜错的代价是一个指向错误行的
 * 「证据」，而这个产品一直在避免说关于集群的假话。匹配不上就不给引用。
 */
import { describe, expect, it } from 'vitest'
import { attributedEvidenceLine, findCitation, indexExcerpt, stripEvidencePrefix } from '../aiCitations'

const EXCERPT = [
  '2026-01-01 00:00:01 INFO starting',
  '2026-01-01 00:00:02 ERROR OOMKilled container web',
  '2026-01-01 00:00:03 WARN back-off restarting',
  '2026-01-01 00:00:04 INFO recovered',
].join('\n')

describe('indexExcerpt', () => {
  it('把每行映射到它的 1-based 行号', () => {
    const idx = indexExcerpt(EXCERPT)
    expect(idx.get('2026-01-01 00:00:02 ERROR OOMKilled container web')?.line).toBe(2)
    expect(idx.get('2026-01-01 00:00:04 INFO recovered')?.line).toBe(4)
  })

  it('去掉首尾空白之后才算命中', () => {
    const idx = indexExcerpt('   padded line   \nnext')
    expect(idx.get('padded line')?.line).toBe(1)
  })

  it('跳过空行', () => {
    const idx = indexExcerpt('a\n\n   \nb')
    expect(idx.size).toBe(2)
    expect(idx.get('b')?.line).toBe(4)
  })

  // 同一行内容出现多次时保留第一次：读者点进去看到的是最早的那条，而「最早」
  // 在排查时是更有用的那个（那是事情开始的地方）。
  it('重复的行保留第一次出现的位置', () => {
    const idx = indexExcerpt('same\nother\nsame')
    expect(idx.get('same')?.line).toBe(1)
  })

  // 遮蔽碰撞：两行**不同的原文**被遮成同一行之后，模型引用的那句同时对应
  // 两个位置 —— 标哪一个都可能是错的，所以这种 key 不进索引（不给角标）。
  // 原文也重复时不算碰撞（两行真的一模一样），仍保留第一次。
  it('遮蔽碰撞的行不进索引', () => {
    const masked = [
      'line-0 plain',
      'password=*** rest',
      'password=*** rest',
    ].join('\n')
    const origin = [
      'line-0 plain',
      'password=hunter2 rest',
      'password=s3cret rest',
    ].join('\n')
    const idx = indexExcerpt(masked, origin.split('\n'))
    expect(idx.has('password=*** rest')).toBe(false)
    expect(findCitation('password=*** rest', idx)).toBeNull()
    // 没碰撞的行照常可查。
    expect(idx.get('line-0 plain')?.line).toBe(1)
  })

  it('原文也相同的重复行仍保留第一次（不是碰撞）', () => {
    const masked = 'same\nother\nsame'
    const idx = indexExcerpt(masked, masked.split('\n'))
    expect(idx.get('same')?.line).toBe(1)
  })
})

describe('findCitation', () => {
  const idx = indexExcerpt(EXCERPT)

  it('精确命中一行时给出它的行号', () => {
    const c = findCitation('2026-01-01 00:00:02 ERROR OOMKilled container web', idx)
    expect(c).toEqual({ line: 2, text: '2026-01-01 00:00:02 ERROR OOMKilled container web' })
  })

  it('容忍模型引用时多带的空白', () => {
    expect(findCitation('  2026-01-01 00:00:03 WARN back-off restarting  ', idx)?.line).toBe(3)
  })

  // 猜错的代价是一个指向错误行的「证据」—— 不给。
  it('不是整行就不给引用', () => {
    expect(findCitation('OOMKilled container web', idx)).toBeNull()
    expect(findCitation('ERROR OOMKilled', idx)).toBeNull()
  })

  // 太短的不值得当引用：一个 `}` 或 `ok` 在几百行里到处都是，指向它等于噪音。
  it('太短的片段不给引用', () => {
    const short = indexExcerpt('ok\n}\nreally quite long enough line')
    expect(findCitation('ok', short)).toBeNull()
    expect(findCitation('}', short)).toBeNull()
    expect(findCitation('really quite long enough line', short)?.line).toBe(3)
  })

  it('ask 模式没有可对照的片段时什么都不给', () => {
    expect(findCitation('2026-01-01 00:00:02 ERROR OOMKilled container web', null)).toBeNull()
    expect(findCitation('anything at all here', indexExcerpt(''))).toBeNull()
  })
})

describe('ANSI 日志的引用匹配', () => {
  it('模型不带 ESC 控制码逐字引用时，仍能匹配带 ANSI 的原始日志行并返回原文供回跳', () => {
    const raw = '\x1b[31mFATAL OutOfMemoryError: Java heap space\x1b[0m'
    const idx = indexExcerpt(`info normal line\n${raw}\nlast line`)
    const c = findCitation('FATAL OutOfMemoryError: Java heap space', idx)
    expect(c?.line).toBe(2)
    // 回跳用原始行（含 ANSI），与日志面板里的 l.content 逐字相等
    expect(c?.text).toBe(raw)
  })
})

/**
 * 发给模型的那一行 —— 三个入口共用的唯一格式。
 *
 * `<ISO-8601 时间戳> [<LEVEL>] [<归属>] <原始内容>`
 *
 * 后端 prompt 按这个形状向模型解释前缀（`templates.py`），降噪也只抹「归属
 * 前缀紧跟的那个」时间戳。所以这两端必须与这里逐字一致，而行数与行序不变
 * —— 角标的坐标系是客户端列表下标。
 */
describe('attributedEvidenceLine', () => {
  it('单 Pod 的行：时间戳 + 小写级别 + 容器归属 + 原文', () => {
    expect(attributedEvidenceLine({
      timestamp: '2026-12-02T10:08:31.542Z', severity: 'ERROR', container: 'app',
      content: 'boom',
    })).toBe('2026-12-02T10:08:31.542Z [error] [app] boom')
  })

  it('聚合日志的行：归属是 [pod/container]', () => {
    expect(attributedEvidenceLine({
      timestamp: '2026-12-02T10:08:31.542Z', severity: 'info',
      pod: 'web-1', container: 'app', content: 'boom',
    })).toBe('2026-12-02T10:08:31.542Z [info] [web-1/app] boom')
  })

  it('原始内容一个字节都不改 —— 应用自己的前缀也留着', () => {
    const content = '2026-12-02T10:08:30Z [error] password=hunter2'
    const line = attributedEvidenceLine({
      timestamp: '2026-12-02T10:08:31.542Z', severity: 'warn', container: 'app', content,
    })
    expect(line.endsWith(` ${content}`)).toBe(true)
  })

  it('没有级别就是 unknown，不编一个级别出来', () => {
    expect(attributedEvidenceLine({ timestamp: 'T', content: 'x' })).toBe('T [unknown] x')
    expect(attributedEvidenceLine({ timestamp: 'T', severity: '   ', content: 'x' })).toBe('T [unknown] x')
  })

  it('拿不到归属就不写归属括号 —— 后端 prompt 说的是「没有前缀就没有归属」', () => {
    expect(attributedEvidenceLine({ timestamp: 'T', severity: 'info', container: '  ', content: 'x' }))
      .toBe('T [info] x')
  })
})

/**
 * 带前缀的行上，角标仍然靠**整行精确相等**挂行号 —— 坐标系不变。
 *
 * 后端 prompt 要求模型「逐字引用整行，归属前缀一并带上」，所以模型引用的
 * 就是带前缀的那一行，而发出去的那份片段也是带前缀的同一批行。
 */
describe('带归属前缀的引用角标', () => {
  const PREFIXED = [
    attributedEvidenceLine({ timestamp: '2026-12-02T10:08:31.542Z', severity: 'info', container: 'app', content: 'starting' }),
    attributedEvidenceLine({ timestamp: '2026-12-02T10:08:32.542Z', severity: 'error', container: 'app', content: 'OOMKilled container web' }),
    attributedEvidenceLine({ timestamp: '2026-12-02T10:08:33.542Z', severity: 'warn', container: 'app', content: 'back-off restarting' }),
  ].join('\n')

  it('模型逐字引用带前缀的整行时挂到正确的行号', () => {
    const idx = indexExcerpt(PREFIXED)
    const c = findCitation('2026-12-02T10:08:32.542Z [error] [app] OOMKilled container web', idx)
    expect(c?.line).toBe(2)
  })

  it('只引用正文（漏了前缀）不给角标 —— 猜错的代价是一个指向错误行的「证据」', () => {
    const idx = indexExcerpt(PREFIXED)
    expect(findCitation('OOMKilled container web', idx)).toBeNull()
  })

  it('行数不变：前缀不吞行也不加行', () => {
    expect(PREFIXED.split('\n')).toHaveLength(3)
  })
})

describe('stripEvidencePrefix', () => {
  it('剥掉我们加的前缀，回到日志面板里的那一行', () => {
    const content = 'boom'
    const line = attributedEvidenceLine({
      timestamp: '2026-12-02T10:08:31.542Z', severity: 'error', container: 'app', content,
    })
    expect(stripEvidencePrefix(line)).toBe(content)
  })

  it('聚合归属 [pod/container] 同样剥得掉', () => {
    const line = attributedEvidenceLine({
      timestamp: '2026-12-02T10:08:31.542Z', severity: 'error',
      pod: 'web-1', container: 'app', content: 'boom',
    })
    expect(stripEvidencePrefix(line)).toBe('boom')
  })

  it('只剥行首一次 —— 应用自己的输出恰好长成这个形状时不被误剥', () => {
    const content = '2026-12-02T10:08:30Z [error] second stamp'
    const line = attributedEvidenceLine({
      timestamp: '2026-12-02T10:08:31.542Z', severity: 'error', container: 'app', content,
    })
    expect(stripEvidencePrefix(line)).toBe(content)
  })

  it('不是我们加的前缀就原样返回', () => {
    expect(stripEvidencePrefix('plain log line')).toBe('plain log line')
    expect(stripEvidencePrefix('[error] no timestamp')).toBe('[error] no timestamp')
  })
})

/**
 * 一条日志的 `content` 里嵌着换行时，续行也得带归属前缀。
 *
 * 发送链路按 `\n` 把片段拆成一行一份地发给模型 —— 只给首行加前缀的话，
 * 续行就是一条没有时间戳、没有级别的孤儿行，模型无从知道它属于哪个容器。
 */
describe('多行条目的续行归属', () => {
  it('content 含内嵌换行时每一行都带同一份前缀', () => {
    const line = attributedEvidenceLine({
      timestamp: '2026-12-02T10:08:31.542Z', severity: 'error', container: 'app',
      content: 'first line\nsecond line\nthird line',
    })
    expect(line.split('\n')).toEqual([
      '2026-12-02T10:08:31.542Z [error] [app] first line',
      '2026-12-02T10:08:31.542Z [error] [app] second line',
      '2026-12-02T10:08:31.542Z [error] [app] third line',
    ])
  })

  it('没有归属时续行同样不带归属括号', () => {
    const line = attributedEvidenceLine({ timestamp: 'T', severity: 'info', content: 'a\nb' })
    expect(line).toBe('T [info] a\nT [info] b')
  })

  it('单行内容保持逐字节不变', () => {
    const line = attributedEvidenceLine({
      timestamp: 'T', severity: 'info', container: 'app', content: 'single line',
    })
    expect(line).toBe('T [info] [app] single line')
  })

  it('stripEvidencePrefix 逐行还原，拼回去就是面板里的那条多行原文', () => {
    const content = 'first line\nsecond line'
    const line = attributedEvidenceLine({
      timestamp: '2026-12-02T10:08:31.542Z', severity: 'error', container: 'app', content,
    })
    expect(stripEvidencePrefix(line)).toBe(content)
  })

  it('多行里每一行都能被单独剥掉前缀（模型引用其中一行）', () => {
    const line = attributedEvidenceLine({
      timestamp: '2026-12-02T10:08:31.542Z', severity: 'error', container: 'app',
      content: 'first line\nsecond line',
    })
    expect(stripEvidencePrefix(line.split('\n')[1]!)).toBe('second line')
  })

  it('含换行的内容里，模型逐字引用续行也拿得到角标', () => {
    const excerpt = attributedEvidenceLine({
      timestamp: '2026-12-02T10:08:31.542Z', severity: 'error', container: 'app',
      content: 'first line\nsecond line',
    })
    const idx = indexExcerpt(excerpt)
    const c = findCitation('2026-12-02T10:08:31.542Z [error] [app] second line', idx)
    expect(c?.line).toBe(2)
    expect(stripEvidencePrefix(c!.text)).toBe('second line')
  })
})
