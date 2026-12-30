import { describe, expect, it } from 'vitest'
import { mount, RouterLinkStub } from '@vue/test-utils'
import MarkdownAnswer from '../MarkdownAnswer.vue'
import { getI18n } from '@/i18n'

function render(text: string, pods?: string[]) {
  return mount(MarkdownAnswer, {
    props: { text, ...(pods ? { pods } : {}) },
    global: { stubs: { RouterLink: RouterLinkStub }, plugins: [getI18n()] },
  })
}

describe('MarkdownAnswer', () => {
  it('renders a heading as a heading', () => {
    const w = render('## 为什么这个 Pod 在重启')
    // 层级跟着面板嵌套走：面板小节是 h3，答案正文在它里面，所以是 h4 / h5。
    expect(w.find('h4').exists()).toBe(true)
    expect(w.find('h4').text()).toBe('为什么这个 Pod 在重启')
  })

  it('renders a bullet list as a list', () => {
    const w = render('- 第一条\n- 第二条')
    expect(w.findAll('li').length).toBe(2)
    expect(w.find('ul').exists()).toBe(true)
  })

  it('renders strong and emphasis as elements', () => {
    const w = render('这是**重点**，那是*次要*')
    expect(w.find('strong').text()).toBe('重点')
    expect(w.find('em').text()).toBe('次要')
  })

  it('renders a fenced code block as <pre><code>', () => {
    const w = render('\`\`\`bash\nkubectl get pods\n\`\`\`')
    expect(w.find('pre code').text()).toBe('kubectl get pods')
  })

  // 长日志行折行，不横向滚：消息正文与行尾的 `L42` 角标一旦被推到屏幕外，
  // 「最可疑日志行」那一节就只剩几行一模一样的开头（真实截图）。
  it('代码块折行而不是横向滚动', () => {
    const w = render('\`\`\`text\n- [app-app-rag-5544d697ff7-vs9dv/app-rag] warning: embedding service unreachable\n\`\`\`')
    const classes = w.find('pre').classes()
    expect(classes).toContain('whitespace-pre-wrap')
    expect(classes).toContain('break-words')
    expect(classes).not.toContain('whitespace-pre')
    expect(classes).not.toContain('overflow-x-auto')
  })

  it('does not turn markup into elements — the text stays text', () => {
    // The whole point of rendering a tree instead of an HTML string.
    const w = render('<img src=x onerror="alert(1)">')
    expect(w.find('img').exists()).toBe(false)
    expect(w.text()).toContain('<img src=x')
  })

  it('does not make a javascript: link clickable', () => {
    const w = render('[点我](javascript:alert(1))')
    expect(w.find('a').exists()).toBe(false)
  })

  it('makes an http link safe to click', () => {
    const w = render('[文档](https://example.com/a)')
    const a = w.find('a')
    expect(a.exists()).toBe(true)
    expect(a.attributes('href')).toBe('https://example.com/a')
    expect(a.attributes('rel')).toBe('noopener noreferrer')
  })
})

// ── Pod 名链接化 ──────────────────────────────────────────────────────
//
// 模型说「default/nginx 重启了 21,320 次」时，读者要验证得自己复制粘贴。
// 但**不能拿正则猜**哪个词是 Pod 名 —— 猜错就是一个指向不存在 Pod 的假
// 链接。所以只有调用方给的真实列表里的名字才会被链接。
describe('MarkdownAnswer — Pod 名链接化', () => {
  it('links a pod name that is in the provided list', () => {
    const w = render('`default/nginx` 重启了 21,320 次', ['default/nginx'])
    const link = w.findComponent(RouterLinkStub)
    expect(link.exists()).toBe(true)
    expect(link.props('to')).toEqual({ name: 'pod-detail', params: { namespace: 'default', name: 'nginx' } })
    expect(link.text()).toBe('default/nginx')
  })

  it('links a bare pod name when it is unambiguous', () => {
    const w = render('nginx 在重启', ['default/nginx'])
    expect(w.findComponent(RouterLinkStub).exists()).toBe(true)
  })

  it('does NOT link a name that is not in the list', () => {
    // 模型编了一个名字，或者读者在别处看到的 —— 不能给假链接。
    const w = render('`kube-system/coredns` 也有问题', ['default/nginx'])
    expect(w.findComponent(RouterLinkStub).exists()).toBe(false)
    expect(w.text()).toContain('kube-system/coredns')
  })

  it('does NOT link a bare name that is ambiguous across namespaces', () => {
    // 两个 namespace 里都有 nginx：裸名不知道该去哪，宁可不链接。
    const w = render('nginx 在重启', ['default/nginx', 'prod/nginx'])
    expect(w.findComponent(RouterLinkStub).exists()).toBe(false)
  })

  it('still links the fully-qualified form of an ambiguous name', () => {
    const w = render('`prod/nginx` 在重启', ['default/nginx', 'prod/nginx'])
    const link = w.findComponent(RouterLinkStub)
    expect(link.exists()).toBe(true)
    expect(link.props('to')).toEqual({ name: 'pod-detail', params: { namespace: 'prod', name: 'nginx' } })
  })

  it('prefers the longest match so ns/name is not split', () => {
    const w = render('`default/nginx` 在重启', ['default/nginx', 'nginx'])
    const links = w.findAllComponents(RouterLinkStub)
    expect(links.length).toBe(1)
    expect(links[0]!.text()).toBe('default/nginx')
  })

  it('links nothing when no pod list is given', () => {
    const w = render('`default/nginx` 在重启')
    expect(w.findComponent(RouterLinkStub).exists()).toBe(false)
  })

  it('keeps injection impossible while linking', () => {
    // 链接化是在 VNode 层做的，不经过 HTML 字符串。
    const w = render('<img src=x onerror="alert(1)"> default/nginx', ['default/nginx'])
    expect(w.find('img').exists()).toBe(false)
  })

  it('does not link a pod name inside a longer identifier', () => {
    // Bare `web` used to match inside `web-2` and `myweb`, producing a link
    // to the wrong pod.
    const w = render('web-2 与 myweb 都在运行，web 也在', ['default/web'])
    const links = w.findAllComponents(RouterLinkStub)
    expect(links).toHaveLength(1)
    expect(links[0]!.text()).toBe('web')
  })

  it('does not link a bare name that is the suffix of another namespace ref', () => {
    const w = render('other/web 与 web', ['default/web'])
    const links = w.findAllComponents(RouterLinkStub)
    expect(links).toHaveLength(1)
    expect(links[0]!.text()).toBe('web')
  })
})

/**
 * 真实模型答案的渲染结果。
 *
 * 之前的测试只测了「面板能打开」「披露文案对」「提问框能填」—— 没测
 * 「答案渲染出来长什么样」。于是一个读者打开面板就能看到的排版缺陷，
 * 测试看不到：截图里四个章节没有层级、子项都从 1 重新开始。
 */
describe('MarkdownAnswer —— 真实模型答案的形状', () => {
  // 一份按真实答案的形状写的样本（见线上截图）。
  const ANSWER = [
    '1. Root Cause',
    '',
    'The provided logs show a successful startup sequence.',
    '',
    '2. Suspicious Log Lines',
    '',
    'No suspicious lines exist in the provided logs.',
    '',
    '3. Severity',
    '',
    'info',
    '',
    '4. Next-Step Actions',
    '',
    '1. Check pod events',
    '',
    '1. Verify probe configuration',
    '',
    '1. Review resource limits',
  ].join('\n')

  it('四个章节各自成为一个标题，而不是一个有序列表', () => {
    const w = render(ANSWER)
    const headings = w.findAll('h5')
    expect(headings.length).toBe(4)
    expect(headings[0]!.text()).toContain('Root Cause')
    expect(headings[3]!.text()).toContain('Next-Step Actions')
  })

  it('章节标题保留自己的编号', () => {
    // 编号是读者说「第 4 节」的唯一依据。
    const w = render(ANSWER)
    const h = w.findAll('h5')
    expect(h[0]!.text()).toMatch(/^1\./)
    expect(h[3]!.text()).toMatch(/^4\./)
  })

  it('三个子项连成一个列表，不是三个各自从 1 开始的列表', () => {
    // 截图里最刺眼的那条：读者看到的是 1、1、1。
    const w = render(ANSWER)
    const lists = w.findAll('ol')
    expect(lists.length).toBe(1)
    expect(lists[0]!.findAll('li').length).toBe(3)
  })

  it('有序列表的起始编号写进 DOM', () => {
    // `3.` 不能渲染成 `1.`。
    const w = render('3. third\n4. fourth')
    const ol = w.find('ol')
    expect(ol.exists()).toBe(true)
    expect(ol.attributes('start')).toBe('3')
  })

  it('起始编号为 1 时不写 start 属性', () => {
    const w = render('1. first\n2. second')
    expect(w.find('ol').attributes('start')).toBeUndefined()
  })

  it('嵌套列表是嵌套的 <ol>，不是拍进父项的文字', () => {
    const w = render('1. parent\n   1. child a\n   1. child b')
    const outer = w.find('ol')
    // 外层只有**一个** <li>（父项）；子项不在这一层。
    expect(outer.element.children.length).toBe(1)
    const item = outer.find('li')
    // 父项自己的文字只是 parent，不含子项的文字。
    expect(item.text()).toContain('parent')
    // 子列表存在，且就在父项里。
    const inner = item.find('ol')
    expect(inner.exists()).toBe(true)
    expect(inner.findAll('li').map((n) => n.text())).toEqual(['child a', 'child b'])
  })

  it('子列表的起始编号也保留', () => {
    const w = render('1. parent\n   3. child from three')
    const inner = w.find('li ol')
    expect(inner.exists()).toBe(true)
    expect(inner.attributes('start')).toBe('3')
  })
})

describe('MarkdownAnswer —— 表格渲染', () => {
  const MD = '| Pod | 重启 | 状态 |\n| --- | ---: | --- |\n| webapp-1 | **3** | Running |\n| `cache-0` | 0 | Running |'

  it('渲染成真正的 <table>（表头、tbody、每行列数）', () => {
    const w = render(MD)
    expect(w.find('table').exists()).toBe(true)
    expect(w.findAll('thead th').map((th) => th.text())).toEqual(['Pod', '重启', '状态'])
    const rows = w.findAll('tbody tr')
    expect(rows).toHaveLength(2)
    expect(rows[0]!.findAll('td')).toHaveLength(3)
    expect(rows[0]!.findAll('td')[0]!.text()).toBe('webapp-1')
  })

  it('对齐写进单元格的 style', () => {
    const w = render(MD)
    expect(w.findAll('td')[1]!.attributes('style')).toContain('text-align: right')
  })

  it('单元格里的行内标记照常渲染成元素', () => {
    const w = render(MD)
    expect(w.find('tbody strong').text()).toBe('3')
    expect(w.find('tbody code').text()).toBe('cache-0')
  })

  it('单元格里的 HTML 标签只是文字 —— 不产生元素，不走 v-html', () => {
    const w = render('| 日志 |\n|---|\n| <img src=x onerror="alert(1)"> |')
    expect(w.find('img').exists()).toBe(false)
    expect(w.find('td').text()).toContain('<img src=x')
  })

  it('单元格里的 javascript: 链接不可点', () => {
    const w = render('| 链接 |\n|---|\n| [点我](javascript:alert(1)) |')
    expect(w.find('a').exists()).toBe(false)
  })

  it('单元格里的 Pod 名能变成链接（与正文同一套能力）', () => {
    const w = render('| Pod |\n|---|\n| webapp-1 |', ['default/webapp-1'])
    expect(w.find('tbody a').exists()).toBe(true)
  })
})
