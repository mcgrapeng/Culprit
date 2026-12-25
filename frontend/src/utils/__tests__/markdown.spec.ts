import { describe, expect, it } from 'vitest'
import { parseInline, parseMarkdown } from '../markdown'

describe('parseInline', () => {
  it('reads plain text as text', () => {
    expect(parseInline('hello')).toEqual([{ type: 'text', value: 'hello' }])
  })

  it('reads strong, emphasis and code spans', () => {
    expect(parseInline('**bold**')).toEqual([
      { type: 'strong', children: [{ type: 'text', value: 'bold' }] },
    ])
    expect(parseInline('*soft*')).toEqual([
      { type: 'em', children: [{ type: 'text', value: 'soft' }] },
    ])
    expect(parseInline('\`x = 1\`')).toEqual([{ type: 'code', value: 'x = 1' }])
  })

  it('reads a link', () => {
    expect(parseInline('[docs](https://example.com/a)')).toEqual([
      {
        type: 'link',
        href: 'https://example.com/a',
        children: [{ type: 'text', value: 'docs' }],
      },
    ])
  })

  it('refuses a javascript: link and keeps it as text', () => {
    const out = parseInline('[click](javascript:alert(1))')
    expect(out.some((n) => n.type === 'link')).toBe(false)
    expect(JSON.stringify(out)).not.toContain('javascript:')
  })

  it('keeps a code span’s contents literal', () => {
    const out = parseInline('\`**not bold**\`')
    expect(out).toEqual([{ type: 'code', value: '**not bold**' }])
  })
})

describe('parseMarkdown', () => {
  it('reads paragraphs, headings and rules', () => {
    const blocks = parseMarkdown('# Title\n\nA paragraph.\n\n---')
    expect(blocks.map((b) => b.type)).toEqual(['heading', 'p', 'rule'])
  })

  it('reads bullet and ordered lists', () => {
    const blocks = parseMarkdown('- one\n- two\n\n1. first\n2. second')
    expect(blocks[0]).toMatchObject({ type: 'list', ordered: false })
    expect(blocks[0]!.type === 'list' && blocks[0]!.items.length).toBe(2)
    expect(blocks[1]).toMatchObject({ type: 'list', ordered: true })
  })

  it('reads a fenced code block and leaves its contents alone', () => {
    const blocks = parseMarkdown('\`\`\`bash\nkubectl get pods\n**not bold**\n\`\`\`')
    expect(blocks[0]).toMatchObject({ type: 'code', lang: 'bash' })
    expect(blocks[0]!.type === 'code' && blocks[0]!.code).toBe('kubectl get pods\n**not bold**')
  })

  it('keeps the line breaks of a wrapped paragraph', () => {
    // A model that wraps a Chinese sentence across two lines would gain a
    // space in the middle of a word if the lines were joined with one.
    const blocks = parseMarkdown('第一行\n第二行')
    expect(blocks[0]!.type === 'p' && blocks[0]!.children[0]).toEqual({
      type: 'text',
      value: '第一行\n第二行',
    })
  })

  it('reads a block quote', () => {
    const blocks = parseMarkdown('> quoted')
    expect(blocks[0]).toMatchObject({ type: 'quote' })
  })

  it('never produces html — a tag is just text', () => {
    const blocks = parseMarkdown('<img src=x onerror=alert(1)>')
    expect(blocks[0]!.type === 'p' && blocks[0]!.children[0]).toEqual({
      type: 'text',
      value: '<img src=x onerror=alert(1)>',
    })
  })
})

// ── 真实模型输出的形状 ──────────────────────────────────────────────
//
// 下面这组输入取自真实集群的一次分析（一个 vLLM 模型对
// app-file-parser-api 的答案）。模型**没有**用 `#` 写标题，而是用
// `1. Root Cause` 这种「有序列表当标题」的写法 —— ��� prompt 没有规定
// 输出格式，模型就会自己选，而它选的这个���形状正好是解析器最不擅长的。
//
// 这组测试盯的是「答案**读起来**对不对」，不是「解析器的内部形状」：
// 章节要像章节，编号要连续，嵌套要分层。任何一条退化，读者拿到的
// 就是一张从「1.」重新开始十几次的列表。

describe('parseMarkdown —— 模型真实答案的形状', () => {
  const MODEL_ANSWER = [
    '1. Root Cause',
    '',
    'The provided logs show a successful startup sequence with no errors.',
    '',
    '2. Suspicious Log Lines',
    '',
    'No suspicious lines exist in the provided logs.',
    '',
    '3. Severity',
    '',
    'info',
    '',
    '4. Next-Step Actions (Ordered by Effectiveness)',
    '',
    '1. Check Kubernetes pod events and termination reason',
    '',
    '1. Verify liveness/readiness probe configuration',
    '',
    '1. Review resource limits and node-level pressure',
  ].join('\n')

  it('「1. 标题」这种写法要读成标题，不是列表项', () => {
    // 模型的章节标题：一行、一个编号、没有正文跟着，后面跟的是段落。
    // 它和真列表的区别只有「后面跟什么」—— 所以判据不能只看这一行。
    const blocks = parseMarkdown(MODEL_ANSWER)
    const headings = blocks.filter((b) => b.type === 'heading')
    expect(headings.length).toBeGreaterThanOrEqual(4)
  })

  it('章节标题要保留自己的编号', () => {
    // 读者靠编号找「第 4 节」。编号丢了，四个标题就长得一模一样。
    const blocks = parseMarkdown(MODEL_ANSWER)
    const h = blocks.find((b) => b.type === 'heading')
    expect(h).toBeDefined()
    const text = h!.type === 'heading'
      ? h!.children.map((c) => (c.type === 'text' ? c.value : '')).join('')
      : ''
    expect(text).toMatch(/^\d+\./)
  })

  it('章节标题要能看出是标题（层级信息在块上）', () => {
    const blocks = parseMarkdown(MODEL_ANSWER)
    const h = blocks.find((b) => b.type === 'heading')
    expect(h && h.type === 'heading' && h.level).toBeTruthy()
  })

  it('真列表仍然是列表，不会被误判成标题', () => {
    // 反向的坑：`- one` 和真列表不能因为「后面跟的是段落」就变成标题。
    const blocks = parseMarkdown('- one\n- two\n\nA paragraph.')
    expect(blocks[0]!.type).toBe('list')
    expect(blocks[1]!.type).toBe('p')
  })

  it('紧跟段落的单条编号项仍是列表项', () => {
    // 只有**后面还有别的编号项**时，单条编号项才可能是标题。
    // 孤立的一条编号项就是列表项。
    const blocks = parseMarkdown('1. only item\n\nParagraph after.')
    expect(blocks[0]!.type).toBe('list')
  })

  it('章节里的子项要连成一个列表，而不是每个各成一个', () => {
    // 这是截图里最刺眼的那条：四个「1.」各自成列表，于是每一个都从
    // 「1.」重新开始。读者看到的是 1、1、1、1。
    const blocks = parseMarkdown(MODEL_ANSWER)
    const lists = blocks.filter((b) => b.type === 'list')
    // 四个子项应当属于**同一个**列表。
    const last = lists[lists.length - 1]
    expect(last!.type === 'list' && last!.items.length).toBe(3)
  })

  it('有序列表要记住自己的起始编号', () => {
    // 解析器不存起始号，渲染器用 CSS `list-decimal` —— 于是「3.」
    // 渲染成「1.」。编号是读者定位内容的唯一线索。
    const blocks = parseMarkdown('3. third\n4. fourth')
    expect(blocks[0]!.type === 'list' && blocks[0]!.start).toBe(3)
  })

  it('嵌套列表要分层，不能拍平进父项的正文', () => {
    const blocks = parseMarkdown('1. parent\n   1. child a\n   1. child b')
    const list = blocks[0]!
    expect(list.type === 'list' && list.items.length).toBe(1)
    const item = list.type === 'list' ? list.items[0]! : null
    // 父项的正文里不能出现子项的文字。
    const flat = item!.children.map((n) => (n.type === 'text' ? n.value : '')).join('')
    expect(flat).toBe('parent')
    // 子项要留在子列表里，而不是被拍进正文。
    expect(item!.items.length).toBe(2)
    const childTexts = item!.items.map((c) =>
      c.children.map((n) => (n.type === 'text' ? n.value : '')).join(''),
    )
    expect(childTexts).toEqual(['child a', 'child b'])
  })
})
