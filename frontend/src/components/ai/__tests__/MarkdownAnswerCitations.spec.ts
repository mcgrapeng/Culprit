/**
 * P1-23：答案里的逐字引用标出「发出去的第 N 行」。
 *
 * DESIGN.md 的产品人格是**可验证**（「读者要能复制这些串去敲 kubectl」），而
 * AI 答案此前是全界面唯一不可验证的表面：模型说「因为 OOMKilled 重启」，界面
 * 不给任何「这句话来自日志第几行」的锚点。
 *
 * 后端提示词已经要求模型「List the most suspicious log lines verbatim」，所以
 * 答案里本来就有原文，而发出去的那份片段在客户端已知 —— 行号是客户端索引。
 */
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { mount, RouterLinkStub } from '@vue/test-utils'
import MarkdownAnswer from '../MarkdownAnswer.vue'
import { getI18n } from '@/i18n'

const i18n = getI18n()

beforeEach(() => { i18n.global.locale.value = 'zh-CN' })
afterEach(() => { i18n.global.locale.value = 'zh-CN' })

const EXCERPT = [
  '2026-01-01 00:00:01 INFO starting up',
  '2026-01-01 00:00:02 ERROR OOMKilled container web',
  '2026-01-01 00:00:03 WARN back-off restarting failed container',
].join('\n')

function render(text: string, excerpt = '') {
  return mount(MarkdownAnswer, {
    props: { text, excerpt },
    global: { stubs: { RouterLink: RouterLinkStub }, plugins: [getI18n()] },
  })
}

describe('MarkdownAnswer — 引用标注行号', () => {
  it('逐字引用的日志行标出发出去的第几行', () => {
    const w = render(
      '根因是内存不足：`2026-01-01 00:00:02 ERROR OOMKilled container web`',
      EXCERPT,
    )
    expect(w.text()).toContain('L2')
  })

  it('第 3 行标 L3', () => {
    const w = render(
      '`2026-01-01 00:00:03 WARN back-off restarting failed container`',
      EXCERPT,
    )
    expect(w.text()).toContain('L3')
  })

  // 猜错的代价是一个指向错误行的「证据」—— 不给。
  it('不是整行的引用不标行号', () => {
    const w = render('`OOMKilled container web`', EXCERPT)
    expect(w.text()).not.toMatch(/L\d/)
  })

  it('片段里没有的那一行不标行号', () => {
    const w = render('`2026-01-01 00:00:09 ERROR something else entirely`', EXCERPT)
    expect(w.text()).not.toMatch(/L\d/)
  })

  // ask 模式没有片段：上下文是集群快照，没有行号可给。
  it('没有片段时什么都不标', () => {
    const w = render('`2026-01-01 00:00:02 ERROR OOMKilled container web`')
    expect(w.text()).not.toMatch(/L\d/)
  })

  // Pod 名是短的 code span，不能因为「碰巧在日志里」就被当成引用。
  it('短的 code span 不标行号', () => {
    const excerpt = 'nginx-abc restarted\nother line here that is long'
    const w = render('`nginx-abc`', excerpt)
    expect(w.text()).not.toMatch(/L\d/)
  })

  it('引用照常显示原文', () => {
    const w = render(
      '`2026-01-01 00:00:02 ERROR OOMKilled container web`',
      EXCERPT,
    )
    expect(w.text()).toContain('OOMKilled container web')
  })

  // 遮蔽碰撞：两行不同原文被遮成同一行 —— 引用同时对应两个位置，
  // 标行号会有一半概率指错，所以不给角标。
  it('两行不同原文被遮成同一行时不给角标', () => {
    const masked = 'line-0 plain\npassword=*** rest\npassword=*** rest'
    const origin = 'line-0 plain\npassword=hunter2 rest\npassword=s3cret rest'
    const w = mount(MarkdownAnswer, {
      props: { text: '`password=*** rest`', excerpt: masked, excerptOrigin: origin },
      global: { stubs: { RouterLink: RouterLinkStub }, plugins: [getI18n()] },
    })
    expect(w.text()).not.toMatch(/L\d/)
  })

  it('遮蔽后唯一（原文也唯一）的行照常给角标', () => {
    const masked = 'line-0 plain\npassword=*** rest\nline-2 end'
    const origin = 'line-0 plain\npassword=hunter2 rest\nline-2 end'
    const w = mount(MarkdownAnswer, {
      props: { text: '`password=*** rest`', excerpt: masked, excerptOrigin: origin },
      global: { stubs: { RouterLink: RouterLinkStub }, plugins: [getI18n()] },
    })
    expect(w.text()).toContain('L2')
  })
})

/**
 * P1-2：角标从 span 变成按钮。
 *
 * 之前它是一个带 `title` 的 `span`：读者看得见「L2」，却没有任何办法到那一行
 * 去 —— 引用因此只是一个提示，不是证据。而这个产品里读者要做的事正是「看着
 * AI 说的这句话，去日志里确认它」。
 */
describe('MarkdownAnswer — 引用角标可以点', () => {
  it('角标是按钮而不是 span', () => {
    const w = render('`2026-01-01 00:00:02 ERROR OOMKilled container web`', EXCERPT)
    const badge = w.findAll('button').find((b) => b.text() === 'L2')
    expect(badge, '找不到角标').toBeTruthy()
  })

  it('点击角标发出 cite 事件，带的是那一行的原文而不是行号', () => {
    // 带原文：行号只对发给模型的那份片段有意义，而日志面板的缓冲可能已经
    // 变了 —— 原文能在当前缓冲里重新定位，行号不能。
    const w = render('`2026-01-01 00:00:02 ERROR OOMKilled container web`', EXCERPT)
    const badge = w.findAll('button').find((b) => b.text() === 'L2')!
    badge.trigger('click')
    expect(w.emitted('cite')).toEqual([['2026-01-01 00:00:02 ERROR OOMKilled container web']])
  })

  it('角标的无障碍名说清它会跳到哪里', () => {
    const w = render('`2026-01-01 00:00:02 ERROR OOMKilled container web`', EXCERPT)
    const badge = w.findAll('button').find((b) => b.text() === 'L2')!
    expect(badge.attributes('aria-label')).toContain('第 2 行')
  })

  // 08-P3-3：角标的 title / aria-label 曾经硬编码中文 —— 英文界面与读屏用户
  // 拿到的是外语串（DESIGN.md 为术语解释立的同一条规矩）。
  it('英文界面下角标的名字是英文，且带行号', () => {
    // 注册的 locale 码是 'en-US'（i18n/index.ts 的 messages），不是 'en'。
    i18n.global.locale.value = 'en-US'
    const w = render('`2026-01-01 00:00:02 ERROR OOMKilled container web`', EXCERPT)
    const badge = w.findAll('button').find((b) => b.text() === 'L2')!
    const label = badge.attributes('aria-label') ?? ''
    expect(label).toContain('line 2')
    expect(label).not.toContain('第')
    expect(badge.attributes('title')).toContain('Line 2')
  })

  // 10px 抬到 12px：DESIGN.md 的底线是「中文不使用 12px 以下的字号」，而它
  // 变成按钮之后还要能点。
  it('角标不再用 10px 字号', () => {
    const w = render('`2026-01-01 00:00:02 ERROR OOMKilled container web`', EXCERPT)
    expect(w.html()).not.toContain('text-[10px]')
    expect(w.html()).toContain('text-xs')
  })

  it('不是引用的 code span 不产生按钮', () => {
    const w = render('`OOMKilled container web`', EXCERPT)
    expect(w.findAll('button')).toHaveLength(0)
  })
})

/**
 * 真实集群走查发现的缺陷：模型按 prompt 要求把逐字引用放在 ```text 代码块里
 * （实测某个 vLLM 模型的答案有 2 个 pre、210 处可匹配行），而角标只挂在
 * **行内** `code` 上 —— 代码块走 `renderBlock` 的另一条分支，一个角标都不出现。
 *
 * 也就是说这个功能在真实场景下从未兑现：读者看得见模型引用的日志行，却点不到
 * 那一行。
 */
describe('MarkdownAnswer — 代码块里的引用', () => {
  const badgeTexts = (w: ReturnType<typeof render>) =>
    w.findAll('button').map((b) => b.text().trim()).filter((t) => /^L\d+$/.test(t))

  it('代码块里逐字引用的行标出行号', () => {
    const w = render(
      '## Suspicious Log Lines\n\n```text\n2026-01-01 00:00:02 ERROR OOMKilled container web\n```\n',
      EXCERPT,
    )
    expect(badgeTexts(w)).toEqual(['L2'])
  })

  // 模型实测输出的是带 `- ` 的列表（prompt 给的模板就是这样）。
  it('剥掉模型加的 "- " 列表前缀后仍能匹配', () => {
    const w = render(
      '```text\n- 2026-01-01 00:00:02 ERROR OOMKilled container web\n- 2026-01-01 00:00:03 WARN back-off restarting failed container\n```\n',
      EXCERPT,
    )
    expect(badgeTexts(w)).toEqual(['L2', 'L3'])
  })

  it('代码块里每一行各自一个角标', () => {
    const w = render(
      '```\n2026-01-01 00:00:01 INFO starting up\n2026-01-01 00:00:03 WARN back-off restarting failed container\n```\n',
      EXCERPT,
    )
    expect(badgeTexts(w)).toEqual(['L1', 'L3'])
  })

  // 不给一个猜错的证据 —— 代码块里匹配不上的行照常显示，只是没有角标。
  it('代码块里匹配不上的行不标角标', () => {
    const w = render('```\n2026-01-01 00:00:09 ERROR something else entirely\n```\n', EXCERPT)
    expect(badgeTexts(w)).toEqual([])
    expect(w.text()).toContain('something else entirely')
  })

  // 代码块不是引用列表：模型也会拿它装命令、配置、堆栈。
  it('普通代码块不产生角标', () => {
    const w = render('```\nkubectl describe pod nginx\nkubectl logs nginx\n```\n', EXCERPT)
    expect(badgeTexts(w)).toEqual([])
  })

  it('代码块里的角标点击后带出那一行原文', () => {
    const w = render(
      '```text\n- 2026-01-01 00:00:02 ERROR OOMKilled container web\n```\n',
      EXCERPT,
    )
    const badge = w.findAll('button').find((b) => b.text().trim() === 'L2')!
    badge.trigger('click')
    expect(w.emitted('cite')).toEqual([['2026-01-01 00:00:02 ERROR OOMKilled container web']])
  })

  // 行内 code 的行为不能因为这次修复而改变。
  it('行内 code 的角标不受影响', () => {
    const w = render('根因：`2026-01-01 00:00:02 ERROR OOMKilled container web`', EXCERPT)
    expect(badgeTexts(w)).toEqual(['L2'])
  })
})

/**
 * 真实运行暴露的两处缺口：
 * 1. 模型把 Pod 日志里的 ANSI 颜色码原样带回答案，界面显示出 `[31m... [0m`；
 * 2. 提示词要求模型用 `- {line}` 列表逐字引用日志行，而列表项纯文本不挂角标
 *    —— 引用行号只有代码块和行内 code 才有，最常见的列表引用反而点不到。
 */
describe('MarkdownAnswer — 列表引用与 ANSI 清洗', () => {
  it('列表项里的整行逐字引用也标行号并可点击', () => {
    const w = render('- 2026-01-01 00:00:02 ERROR OOMKilled container web', EXCERPT)
    const badge = w.findAll('button').find((b) => b.text().trim() === 'L2')
    expect(badge, '列表项里的逐字引用没有角标').toBeTruthy()
    badge!.trigger('click')
    expect(w.emitted('cite')).toEqual([['2026-01-01 00:00:02 ERROR OOMKilled container web']])
  })

  it('模型带回的 ANSI 转义被清掉，且引用仍能匹配', () => {
    const ansiExcerpt = '\x1b[31m2026-01-01 00:00:02 ERROR OOMKilled container web\x1b[0m'
    const w = render('- \x1b[31m2026-01-01 00:00:02 ERROR OOMKilled container web\x1b[0m', ansiExcerpt)
    expect(w.text()).not.toContain('[31m')
    expect(w.text()).not.toContain('[0m')
    expect(w.text()).not.toContain('\x1b')
    const badge = w.findAll('button').find((b) => b.text().trim() === 'L1')
    expect(badge, '清掉 ANSI 后引用应匹配到 L1').toBeTruthy()
  })
})

/**
 * 服务端取证的引用 —— 与浏览器片段**不是同一套坐标**。
 *
 * 模型引用取证里的一行时，标 `L{n}` 会指错行（浏览器片段的第 n 行是完全
 * 另一行）。所以用 `R{n}`，点击发出的是 `citeRetrieval`，去向也不同。
 */
describe('MarkdownAnswer — 服务端取证的引用', () => {
  const RETRIEVED = [
    '2026-01-01T00:00:01Z [error] [web-2/app] boom from the cluster',
    '2026-01-01T00:00:02Z [info] [web-2/app] all good',
  ]

  function renderWithRetrieval(text: string, excerpt = '', retrievalLines = RETRIEVED) {
    return mount(MarkdownAnswer, {
      props: { text, excerpt, retrievalLines },
      global: { stubs: { RouterLink: RouterLinkStub }, plugins: [getI18n()] },
    })
  }

  it('逐字引用取证的行标出 R 角标（不是 L）', () => {
    const w = renderWithRetrieval(
      '`2026-01-01T00:00:01Z [error] [web-2/app] boom from the cluster`',
    )
    expect(w.text()).toContain('R1')
    expect(w.text()).not.toMatch(/L\d/)
  })

  it('点击 R 角标发出 citeRetrieval，带那一行的原文', () => {
    const w = renderWithRetrieval(
      '`2026-01-01T00:00:01Z [error] [web-2/app] boom from the cluster`',
    )
    const badge = w.findAll('button').find((b) => b.text().trim() === 'R1')!
    badge.trigger('click')
    expect(w.emitted('citeRetrieval')).toEqual([
      ['2026-01-01T00:00:01Z [error] [web-2/app] boom from the cluster'],
    ])
  })

  it('浏览器片段里的行仍标 L，两套坐标不混用', () => {
    const w = renderWithRetrieval(
      '`2026-01-01 00:00:02 ERROR OOMKilled container web`',
      EXCERPT,
    )
    expect(w.text()).toContain('L2')
    const badges = w.findAll('button').map((b) => b.text().trim())
    expect(badges.some((t) => /^R\d+$/.test(t)), '不该出现 R 角标').toBe(false)
  })

  it('取证行含内嵌换行时按数组下标计数，不串号', () => {
    const w = renderWithRetrieval(
      '`2026-01-01T00:00:02Z [warn] [web-2/app] second actually`',
      '',
      ['2026-01-01T00:00:01Z [info] [web-2/app] first\nwith a continuation line',
       '2026-01-01T00:00:02Z [warn] [web-2/app] second actually'],
    )
    expect(w.text()).toContain('R2')
  })
})
