/**
 * 真实点击：新能力的端到端验证。
 *
 * 与单测（LogViewer.spec.ts 等）互补：单测验证组件行为，这里验证
 * **真实浏览器里的点击路径** —— 真实键盘事件、真实滚动、真实网络拦截。
 */
import { test, expect } from '@playwright/test'
import { installApiMocks } from './_fixtures'

const TID = '7943b18c-03b1-4d5e-9a4c-2f1e8c7d6b05'

async function openLogs(page: import('@playwright/test').Page) {
  await installApiMocks(page)
  await page.goto('/pods/default/webapp-001')
  await expect(page.getByText('service ready')).toBeVisible({ timeout: 10_000 })
}

test.describe('查询语法与命中跳转', () => {
  test('level:err 查询只留 error 行（字段条件不参与命中计数）', async ({ page }) => {
    await openLogs(page)
    await page.getByLabel('过滤日志').fill('level:err')
    // 三行 error 留下，其余走。
    await expect(page.getByText('connection refused')).toBeVisible()
    await expect(page.getByText('retry failed')).toBeVisible()
    await expect(page.getByText('giving up')).toBeVisible()
    await expect(page.getByText('service ready')).not.toBeVisible()
    // level: 是字段条件，没有文本可高亮 —— 命中计数不该出现（状态栏的行数
    // 不是命中计数，用 aria-label 区分）。
    await expect(page.getByRole('status', { name: /命中 \d+\/\d+/ })).not.toBeVisible()
  })

  test('多条件 AND：container + 排除', async ({ page }) => {
    await openLogs(page)
    await page.getByLabel('过滤日志').fill('web -cache')
    await expect(page.getByText('service ready')).toBeVisible()
    await expect(page.getByText('cache miss')).not.toBeVisible()
  })

  test('命中 n/N 按钮真的跳转并更新计数', async ({ page }) => {
    await openLogs(page)
    await page.getByLabel('过滤日志').fill('refused')
    await expect(page.getByRole('status', { name: '命中 0/1' })).toBeVisible()
    await page.getByRole('button', { name: '下一处命中' }).click()
    await expect(page.getByRole('status', { name: '命中 1/1' })).toBeVisible()
  })

  test('正则开关：模式筛行', async ({ page }) => {
    await openLogs(page)
    await page.getByRole('button', { name: '正则', exact: true }).click()
    await page.getByLabel('过滤日志').fill('ref.*')
    await expect(page.getByText('connection refused')).toBeVisible()
    await expect(page.getByText('service ready')).not.toBeVisible()
  })

  test('非法正则：提示并按字面匹配，不白屏', async ({ page }) => {
    await openLogs(page)
    await page.getByRole('button', { name: '正则', exact: true }).click()
    await page.getByLabel('过滤日志').fill('ref(')
    await expect(page.getByText('正则不合法')).toBeVisible()
  })
})

test.describe('时间窗口与 trace 面板', () => {
  test('选时间档真的重新拉取（since 参数进请求）', async ({ page }) => {
    await openLogs(page)
    const sinceReq = page.waitForRequest(
      (req) => req.url().includes('/logs') && req.url().includes('since=1h'),
      { timeout: 10_000 },
    )
    await page.getByRole('button', { name: '时间范围' }).click()
    await page.getByRole('button', { name: '最近 1 小时', exact: true }).click()
    await sinceReq
    // 按钮名跟着变。
    await expect(page.getByRole('button', { name: '时间范围' })).toContainText('最近 1 小时')
  })

  test('trace 面板列出请求并点选过滤', async ({ page }) => {
    await openLogs(page)
    await page.getByRole('button', { name: '更多', exact: true }).click()
    await page.getByRole('button', { name: 'Trace 列表' }).click()
    await expect(page.getByRole('dialog')).toBeVisible()
    await page.getByRole('dialog').getByRole('button', { name: new RegExp(TID.slice(0, 8)) }).click()
    await expect(page.getByLabel('过滤日志')).toHaveValue(`trace:${TID}`)
  })
})

test.describe('行多选与 AI', () => {
  test('⌘/Ctrl+点击选中行，AI 按钮变成「分析选中 N 行」', async ({ page }) => {
    await openLogs(page)
    const rows = page.locator('.severity-row')
    await rows.first().click({ modifiers: ['ControlOrMeta'] })
    await expect(page.getByText('已选 1 行')).toBeVisible()
    await expect(page.getByRole('button', { name: '分析选中 1 行' })).toBeVisible()
    // 点它真的打开 AI 面板。
    await page.getByRole('button', { name: '分析选中 1 行' }).click()
    await expect(page.getByRole('dialog')).toBeVisible()
    await expect(page.getByText(/AI 日志分析/)).toBeVisible()
  })

  test('Shift+点击选区', async ({ page }) => {
    await openLogs(page)
    const rows = page.locator('.severity-row')
    await rows.first().click({ modifiers: ['ControlOrMeta'] })
    await rows.nth(2).click({ modifiers: ['Shift'] })
    await expect(page.getByText(/已选 \d+ 行/)).toBeVisible()
  })

  test('历史页签：没配后端时说「不可用」，不给一个空表格', async ({ page }) => {
    await openLogs(page)
    await page.getByRole('tab', { name: '历史' }).click()
    await page.getByRole('button', { name: '检索' }).click()

    // **不可用 ≠ 零条。**
    //
    // 默认安装没有历史日志后端。界面上如果显示一个空表格，读者会读成
    // 「这个命名空间从来没出过事」—— 而值班的人会据此认定「没问题」。
    await expect(page.getByText(/历史检索不可用/)).toBeVisible({ timeout: 10_000 })
    await expect(page.getByText(/没有配置历史日志后端/)).toBeVisible()
    await expect(page.getByText('查过了，这个范围内没有匹配的日志')).toHaveCount(0)
  })

  test('事件页签有 AI 入口，点击真的问 AI', async ({ page }) => {
    await openLogs(page)
    await page.getByRole('tab', { name: '事件' }).click()
    await page.getByRole('button', { name: '问 AI：这些事件' }).click()
    const dialog = page.getByRole('dialog')
    await expect(dialog).toBeVisible()
    // 预填问题在 Textarea 的 value 里（不是 textContent）——用 inputValue 断言。
    await expect(page.locator('textarea').first()).toHaveValue(/这些事件说明了什么/)

    // 事件提问现在走 **Pod 事实**那条路（`POST /ai/pods/{ns}/{name}/stream`）：
    // 证据由后端读集群组装（判定、容器状态、conditions、事件原文），浏览器不再
    // 拼事件原文、也不再把它标成「读者粘贴的文本」—— 那个标法会让 prompt 把
    // 集群事实当成读者的陈述。面板的标题与证据栏跟着换了。
    await expect(dialog.getByRole('heading', { name: 'AI Pod 状态诊断' })).toBeVisible()
    await expect(dialog.getByText('Pod 事实（提交时由后端实时读取）')).toBeVisible()
    // 证据不是日志行，也不是浏览器拼的快照：面板必须如实说「这里没有可预览的
    // 快照」，而不是凭空显示一个「日志片段（最近 1 行 / 0 字符）」的空日志框。
    await expect(dialog.getByText(/没有可预览的快照/)).toBeVisible()
    await expect(dialog.getByText(/日志片段/)).toHaveCount(0)

    // **面板能打开 ≠ 证据来自后端。** 真正提交一次，盯请求打到哪个端点、body 里
    // 有没有浏览器拼的证据 —— 这是这次改动的全部意义，不能只测到「面板开了」。
    await page.route(/\/api\/v1\/ai\/pods\/.*\/stream/, (route) =>
      route.fulfill({
        status: 200,
        contentType: 'text/event-stream',
        body: 'event: delta\ndata: {"text":"ok"}\n\nevent: done\ndata: [DONE]\n\n',
      }),
    )
    // 等待器必须在点击**之前**注册 —— 请求在点击那一刻就发出去了。
    const sent = page.waitForRequest(
      (r) => r.url().includes('/api/v1/ai/pods/') && r.url().includes('/stream'),
      { timeout: 10_000 },
    )
    await dialog.getByRole('button', { name: '分析', exact: true }).click()
    const body = JSON.parse((await sent).postData() ?? '{}')
    // 后端只用 provider_id / question / scope / history；log_lines 与 context 一个
    // 字节都不进提示词。body 里有它们 = 浏览器又在拼证据了。
    expect(body, 'body 不该带浏览器拼的日志行').not.toHaveProperty('log_lines')
    expect(body, 'body 不该带浏览器拼的上下文').not.toHaveProperty('context')
    expect(body, 'body 不该把证据标成读者粘贴的').not.toHaveProperty('context_is_user_supplied')
  })

  test('答案的排版结构真的渲染出来了：章节是标题，子项连成一个列表', async ({ page }) => {
    await openLogs(page)

    // **这条测的是「读者看到的」，不是「面板能打开」。**
    //
    // 单测只覆盖到解析与组件，而真实浏览器里还有一个变量：模型写的
    // Markdown 会不会被正确渲染。一个读者打开面板就能看到的排版缺陷
    // （截图里四个章节没有层级、子项都从 1 重新开始）当时没被拦住 ——
    // 因为测的层都停在了面板外。
    //
    // 用真实模型当天的答案形状喂给面板，然后看 DOM。
    const ANSWER = [
      '1. Root Cause', '',
      'The provided logs show a successful startup sequence.', '',
      '2. Suspicious Log Lines', '',
      'No suspicious lines exist in the provided logs.', '',
      '3. Severity', '',
      'info', '',
      '4. Next-Step Actions', '',
      '1. Check pod events', '',
      '1. Verify probe configuration', '',
      '1. Review resource limits',
    ].join('\n')
    const frames =
      `event: delta\ndata: ${JSON.stringify({ text: ANSWER })}\n\n` +
      'event: done\ndata: [DONE]\n\n'

    await page.route(/\/api\/v1\/ai\/analyze\/.*/, (route) =>
      route.fulfill({ status: 200, contentType: 'text/event-stream', body: frames }),
    )
    await page.getByRole('button', { name: /AI 分析|AI Analyze/ }).click()
    await expect(page.locator('#ai-analyze-question')).toBeVisible()
    await page.getByRole('button', { name: '分析', exact: true }).click()

    // 四个章节各自成一个标题（不是一个大列表）。
    //
    // **h5，不是 h4。** 标题层级跟着面板的嵌套走：页面 h1 → 面板标题 h2（reka
    // DialogTitle）→ 面板小节 h3 → 答案正文 h4 / h5。答案在「答案」那个小节
    // **里面**，所以它必须比 h3 深（`MarkdownAnswer.vue` 映射 `level <= 2 ? 'h4' : 'h5'`）。
    //
    // 这份 ANSWER 的章节是 `1. Root Cause` 这种有序编号行，markdown.ts 把它们
    // 解析成 `level: 3` 的 heading（不是 `#` 形式）→ 落在 h5。与单测
    // `MarkdownAnswer.spec.ts` 断言的 `findAll('h5')` 是同一份输入。
    const panel = page.getByRole('dialog').filter({ hasText: 'Root Cause' })
    await expect(panel.locator('h5').filter({ hasText: 'Root Cause' })).toBeVisible({ timeout: 10_000 })
    await expect(panel.locator('h5').filter({ hasText: 'Next-Step Actions' })).toBeVisible()

    // 三个子项连成**一个**列表，而不是三个各自从 1 开始的列表。
    // 截图里最刺眼的那条：读者看到的是 1、1、1。
    const lists = panel.locator('ol')
    await expect(lists).toHaveCount(1, { timeout: 10_000 })
    await expect(lists.locator(':scope > li')).toHaveCount(3)
  })

  test('长答案可以滚到底：最后一段读者能看到', async ({ page }) => {
    await openLogs(page)

    // **这条测的是「答案的最后一句话读者能不能读到」。**
    //
    // 前面那条只看排版对不对。但一条真正的答案（五个章节、若干列表、代码
    // 片段）在 390px 的面板里远超一屏 —— 排版全对而读者滑不到末尾，等于
    // 没写。这个缺陷的活体：`SheetContent` 的 base class 缺 `flex flex-col`，
    // 于是内容区 `flex-1 overflow-auto` 在一个非 flex 父容器里不撑开，
    // `scrollHeight` 与 `clientHeight` 相等，**滑不动**。
    //
    // 这条断言盯的就是那两件事：内容确实溢出了（答案够长），且溢出之后
    // 真能滑到末尾。只测「面板能开」「答案出现」都拦不住它。
    const longAnswer = Array.from({ length: 30 }, (_, i) =>
      `${i + 1}. Section ${i + 1}\n\nThis section explains step ${i + 1} in detail.\n\n- item A\n- item B\n\n`,
    ).join('') + '\n\nTHE FINAL LINE OF THE ANSWER.'
    const frames =
      `event: delta\ndata: ${JSON.stringify({ text: longAnswer })}\n\n` +
      'event: done\ndata: [DONE]\n\n'

    await page.route(/\/api\/v1\/ai\/analyze\/.*/, (route) =>
      route.fulfill({ status: 200, contentType: 'text/event-stream', body: frames }),
    )
    await page.getByRole('button', { name: /AI 分析|AI Analyze/ }).click()
    await expect(page.locator('#ai-analyze-question')).toBeVisible()
    await page.getByRole('button', { name: '分析', exact: true }).click()
    await expect(page.getByRole('dialog').filter({ hasText: 'Section 1' })).toBeVisible({ timeout: 15_000 })

    // 内容区：面板里那个 flex-1 overflow-auto 的 div。
    const scroller = page.locator('[role="dialog"] .flex-1.overflow-auto')
    await expect(scroller).toBeVisible()

    // 前提：答案确实超出一屏（否则「能滑到底」这句话是空的）。
    await expect
      .poll(async () => scroller.evaluate((el) => el.scrollHeight > el.clientHeight * 2), { timeout: 10_000 })
      .toBe(true)

    // 滚到底，看最后一行在不在。
    await scroller.evaluate((el) => { el.scrollTop = el.scrollHeight })
    await expect
      .poll(async () => scroller.evaluate((el) => el.scrollTop + el.clientHeight >= el.scrollHeight - 5), { timeout: 10_000 })
      .toBe(true)
    await expect(scroller.getByText('THE FINAL LINE OF THE ANSWER.')).toBeInViewport()
  })

  test('换页就关面板：设置页不能被上一个 Pod 的面板盖住', async ({ page }) => {
    await openLogs(page)

    // **这条测的是「面板不属于任何页面，所以不能跨页活着」。**
    //
    // 面板渲染在 App.vue（不是某个页面的子组件），所以它不会跟着 router-view
    // 卸载 —— `ai.open` 是全局 store。而 `isDockedAi` 只在 pod-detail 为真，
    // 于是离开详情页时面板从**停靠**变成**模态**：多出一层遮罩把新页面整块
    // 盖暗，而面板里展示的证据还是上一个 Pod 的日志片段。
    //
    // 实测（缺陷活体）：Pod 详情打开面板 → 点侧栏「设置」→ 设置页被盖住，
    // 问的却是另一个页面的事。读者既看不到设置页，也无从知道那个证据是哪来的。
    //
    // 必须走**应用内路由**（点链接）而不是 `page.goto`：后者整页刷新，
    // store 被重置，缺陷就不出现 —— 这正是它一直没被拦住的原因。
    await page.getByRole('button', { name: /AI 分析|AI Analyze/ }).click()
    await expect(page.locator('#ai-analyze-question')).toBeVisible()
    await expect(page.getByRole('dialog')).toBeVisible()

    await page.locator('a[href="/settings"]').first().click()
    await expect(page).toHaveURL(/\/settings/)

    // 面板没了，遮罩也没了。
    await expect(page.locator('#ai-analyze-question')).toHaveCount(0)
    await expect(page.getByRole('dialog')).toHaveCount(0)
    await expect(page.locator('.overlay-scrim')).toHaveCount(0)

    // 设置页自己的内容真的能看。
    await expect(page.getByRole('heading', { name: /设置|Settings/ })).toBeVisible()
  })
})

test.describe('节点级 AI', () => {
  async function openNodes(page: import('@playwright/test').Page) {
    await installApiMocks(page)
    await page.goto('/nodes')
    await expect(page.getByText('node-b')).toBeVisible({ timeout: 10_000 })
  }

  test('节点卡上显示没就绪的原因', async ({ page }) => {
    await openNodes(page)
    // 判定只看 Ready condition 时这一句是没有的 —— 而它恰恰是读者最想
    // 知道的。
    await expect(page.getByText('KubeletNotReady')).toBeVisible()
    await expect(page.getByText(/container runtime network not ready/)).toBeVisible()
  })

  test('读不到的维度说「读不到」，不说「正常」', async ({ page }) => {
    await openNodes(page)
    // memory_pressure 读不到（None）。界面上不能把它读成「没有压力」。
    //
    // 用 `.first()` —— 两个节点都各有 3 项读不到，页面上有两处这句话。
    await expect(page.getByText(/3 项读不到/).first()).toBeVisible()
  })

  test('点「问 AI」打开的是节点面板，披露的是节点事实', async ({ page }) => {
    await openNodes(page)
    await page.getByRole('button', { name: /问 AI：node-b 怎么了/ }).click()
    await expect(page.getByRole('dialog')).toBeVisible()
    await expect(page.getByText(/AI 节点分析/)).toBeVisible()
    // 披露说的是**节点事实**，不是日志 —— 节点这条路没有日志发出去。
    //
    // 断言的是**数据流向那一行**（`这会把这个节点的事实清单…`），不是
    // 标题里的那句 —— 两者都含「节点的事实清单」，用 `getByText` 会命中
    // 两个。
    await expect(page.getByText(/这会把这个节点的事实清单/)).toBeVisible()
    await expect(page.getByText(/这会把 Pod 的日志片段发给/)).toHaveCount(0)
  })

  test('提交节点提问真的走到节点那条路', async ({ page }) => {
    await openNodes(page)
    const nodeReq = page.waitForRequest(
      (req) => req.url().includes('/api/v1/ai/nodes/') && !req.url().includes('/context'),
      { timeout: 10_000 },
    )
    await page.getByRole('button', { name: /问 AI：node-b 怎么了/ }).click()
    await expect(page.getByRole('dialog')).toBeVisible()
    await page.getByRole('button', { name: '分析' }).click()
    await nodeReq
    await expect(page.getByText(/node-b 的 kubelet 网络没就绪/)).toBeVisible({ timeout: 10_000 })
  })
})
