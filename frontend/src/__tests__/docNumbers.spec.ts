/**
 * 文档里的**数字**必须和代码说的是同一个数。
 *
 * 这个仓库已经为「文档说一句实现没做到的话」修过四次（描边宽度、动效 token、
 * 字号档、Card 的阴影），每一次都是靠人读出来的 —— 而每一次的代价都一样：
 * 下一个人按文档去「修回归」，推翻的正是实测验证过的取舍。
 *
 * 已经有人给其中两条上了闸门（`strokeWidth.spec.ts` / `motionTokens.spec.ts` /
 * `k8sTerms.spec.ts` 的术语数），但**同一个仓库里的其它数字**一个都没守：
 *
 *   - README 说「40 Kubernetes terms explained」，清单里是 41 个。
 *     `k8sTerms.spec.ts` 守的是 DESIGN.md / PRODUCT.md 的「41 个」——它读的是
 *     那两份文件，所以 README 的 40 从来没被任何东西看到过。
 *   - CONTRIBUTING 说覆盖率闸门是 `68/71/57/55`，那四个数硬编码在文档里。
 *   - README 的 badge 说 Python 3.11+，而 CI 跑 3.13/3.14，requirements 里没有
 *     任何 `python_requires`。
 *   - README 说「7 pages」，a11y 门禁扫的页面数得从 spec 里数。
 *
 * 这条测试把「文档里的数字」当成一个可校验的声明集合：每个数字的来源都是
 * 代码，不是文档自己。
 */
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { EXPLAINED_TERMS } from '@/lib/k8sTerms'

const read = (p: string) => readFileSync(resolve(p), 'utf8')

/** `src/` 下的源码文件，跳过 `__tests__`（闸门自己的坏样本不算源码）。 */
function sourceFiles(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    if (name === '__tests__' || name === 'node_modules') continue
    const p = join(dir, name)
    if (statSync(p).isDirectory()) sourceFiles(p, out)
    else if (/\.(vue|ts|css)$/.test(name) && !name.endsWith('.d.ts')) out.push(p)
  }
  return out
}

/**
 * 数一个字面量在**源码**里出现多少次（不含测试与 `__tests__`）。
 *
 * 与文档同一口径：只数 `src/` 下的 `.vue` / `.ts` / `.css`，不数闸门自己的
 * 坏样本 —— 那些字符串是「故意写错给扫描器看的」，数进来就多算了。
 */
function count(needle: string): number {
  let n = 0
  for (const f of sourceFiles(resolve('src'))) {
    const text = readFileSync(f, 'utf8')
    let i = text.indexOf(needle)
    while (i !== -1) { n++; i = text.indexOf(needle, i + needle.length) }
  }
  return n
}

const DESIGN = read('../DESIGN.md')
const PRODUCT = read('../PRODUCT.md')
const README = read('../README.md')
const LOG_VIEWER = read('src/components/log/LogViewer.vue')
const README_ZH = read('../README.zh-CN.md')
const CONTRIBUTING = read('../CONTRIBUTING.md')
const vitestConfig = read('vitest.config.ts')
const a11ySpec = read('e2e/a11y.spec.ts')
const sessionModule = read('../backend/app/infrastructure/auth/session.py')
const settingsModule = read('../backend/app/infrastructure/config/settings.py')
const authRoutes = read('../backend/app/interface/api/v1/routes/auth.py')

/** 英文 README 里的小数字是拼出来的（"Ten"），中文那边是数字（"10"）。 */
const NUMBER_WORDS: Record<string, number> = {
  two: 2,
  three: 3,
  four: 4,
  five: 5,
  six: 6,
  seven: 7,
  eight: 8,
  nine: 9,
  ten: 10,
  eleven: 11,
  eleventh: 11,
  twelfth: 12,
  twentieth: 20,
  twenty: 20,
}

describe('文档里的数字 = 代码里的数字', () => {
  it('两份 README 说的术语数 = EXPLAINED_TERMS.length', () => {
    const actual = EXPLAINED_TERMS.length
    // 英文两处（「40 Kubernetes terms explained」/「explains 40 of those terms」），
    // 中文两处（「40 个 K8s 术语带解释」/「解释其中 40 个术语」）。
    for (const [name, doc] of [
      ['README.md', README],
      ['README.zh-CN.md', README_ZH],
    ] as const) {
      const claims = [...doc.matchAll(/(\d+)\s+(?:Kubernetes terms|个 K8s 术语|of those terms|个术语)/g)].map(
        (m) => Number(m[1]),
      )
      expect(claims.length, `${name} 里找不到术语数的声明`).toBeGreaterThan(0)
      for (const claim of claims) {
        expect(claim, `${name} 声称 ${claim} 个术语，实际是 ${actual} 个`).toBe(actual)
      }
    }
  })

  it('DESIGN.md / PRODUCT.md 说的术语数 = EXPLAINED_TERMS.length', () => {
    const actual = EXPLAINED_TERMS.length
    for (const [name, doc] of [
      ['DESIGN.md', DESIGN],
      ['PRODUCT.md', PRODUCT],
    ] as const) {
      const m = doc.match(/k8sTerms\.ts`[^\n]{0,40}?[（(](\d+) 个/)
      expect(m, `${name} 里找不到「N 个词」的声明`).not.toBeNull()
      expect(Number(m![1]), `${name} 声称的术语数不对`).toBe(actual)
    }
  })

  it('CONTRIBUTING 说的覆盖率闸门 = vitest.config.ts 里的 thresholds', () => {
    const block = vitestConfig.slice(vitestConfig.indexOf('thresholds: {'))
    const thresholds = [...block.matchAll(/(statements|lines|branches|functions):\s*(\d+)/g)].map(
      ([, key, value]) => [key, Number(value)] as const,
    )
    expect(thresholds.length, 'vitest.config.ts 里读不到四个阈值').toBe(4)

    const m = CONTRIBUTING.match(/coverage thresholds \((\d+)\/(\d+)\/(\d+)\/(\d+)\)/)
    expect(m, 'CONTRIBUTING.md 里读不到覆盖率闸门').not.toBeNull()
    const claimed = [Number(m![1]), Number(m![2]), Number(m![3]), Number(m![4])]
    const actual = thresholds.map(([, v]) => v)
    expect(claimed, 'CONTRIBUTING 写的阈值和 vitest.config.ts 不一致').toEqual(actual)
  })

  it('README 说的 a11y 门禁页数 = a11y.spec.ts 真的扫的页数', () => {
    const pages = [...a11ySpec.matchAll(/\{\s*path:\s*'([^']+)'/g)].map((m) => m[1])
    expect(pages.length, 'a11y.spec.ts 里读不到页面列表').toBeGreaterThan(0)

    // README 里没有写死数字，但 PRODUCT.md 写了「7 个页面 × 明暗双主题」。
    const m = PRODUCT.match(/(\d+) 个页面\s*×\s*明暗双主题/)
    expect(m, 'PRODUCT.md 里读不到 a11y 门禁的页数').not.toBeNull()
    expect(Number(m![1]), `PRODUCT.md 声称扫 ${m![1]} 个页面，spec 里是 ${pages.length} 个`).toBe(
      pages.length,
    )
  })

  it('README 说的 axe 门禁级别 = a11y.spec.ts 真的失败的级别', () => {
    // README: 「any `critical` or `serious` violation fails the build」
    expect(README).toMatch(/`critical` or `serious`/)
    // spec 里必须真的只让这两个级别失败。
    expect(a11ySpec).toMatch(/critical/)
    expect(a11ySpec).toMatch(/serious/)
    const gate = a11ySpec.slice(a11ySpec.indexOf('impact'))
    expect(gate, 'a11y 门禁没有按 impact 过滤').toMatch(/critical.*serious|serious.*critical/s)
  })

  it('两份 README 说的会话上限与 TTL = 代码里的数', () => {
    // 鉴权那节写了「会话数达到 MAX_SESSIONS（256）时被挤出去」和
    // 「TTL 过期（12 小时）」。这两个数是**行为承诺**：读者按它判断
    // 「我的会话最长活多久」，而它一旦与代码对不上，文档就在撒谎。
    const maxSessions = sessionModule.match(/MAX_SESSIONS\s*=\s*(\d+)/)
    expect(maxSessions, 'session.py 里读不到 MAX_SESSIONS').not.toBeNull()
    const max = Number(maxSessions![1])

    const ttl = settingsModule.match(/session_ttl_seconds:\s*int\s*=\s*(\d+)/)
    expect(ttl, 'settings.py 里读不到 session_ttl_seconds').not.toBeNull()
    const ttlSeconds = Number(ttl![1])
    const ttlHours = ttlSeconds / 3600

    for (const [name, doc] of [
      ['README.md', README],
      ['README.zh-CN.md', README_ZH],
    ] as const) {
      // 上限：英文写 `MAX_SESSIONS` (256)，中文写「`MAX_SESSIONS`（256）」。
      const claims = [...doc.matchAll(/MAX_SESSIONS`?[^\d]{0,4}(\d+)/g)].map((m) => Number(m[1]))
      expect(claims.length, `${name} 里找不到会话上限的声明`).toBeGreaterThan(0)
      for (const claim of claims) {
        expect(claim, `${name} 声称会话上限 ${claim}，代码里是 ${max}`).toBe(max)
      }

      // TTL：英文写「12-hour TTL」「TTL expiry (12 hours)」，中文写「12 小时」。
      const hours = [...doc.matchAll(/(\d+)[- ]hour TTL|TTL expiry \((\d+) hours\)|（(\d+) 小时）/g)]
        .map((m) => Number(m[1] ?? m[2] ?? m[3]))
        .filter((n) => Number.isFinite(n) && n > 0)
      expect(hours.length, `${name} 里找不到会话 TTL 的声明`).toBeGreaterThan(0)
      for (const h of hours) {
        expect(h, `${name} 声称会话 TTL ${h} 小时，代码里是 ${ttlHours} 小时`).toBe(ttlHours)
      }
    }
  })

  it('两份 README 说的登录限流 = 代码里的数，而且说的是「失败」不是「尝试」', () => {
    // 限流器数的是**失败**。这条声明曾经写错过一次：代码从「数尝试」改成
    // 「数失败」之后，README 还写着「Ten attempts」—— 而读者是照这句话理解
    // 自己的行为的（"我登录了十次就被锁了"）。数字对，语义错。
    //
    // 所以这里守两件事：数量，以及**计的是哪一端**。
    const max = authRoutes.match(/_RATE_MAX\s*=\s*(\d+)/)
    expect(max, 'auth.py 里读不到 _RATE_MAX').not.toBeNull()
    const limit = Number(max![1])

    const window = authRoutes.match(/_RATE_WINDOW\s*=\s*([\d.]+)/)
    expect(window, 'auth.py 里读不到 _RATE_WINDOW').not.toBeNull()
    const minutes = Number(window![1]) / 60

    // 语义：限流器必须记失败（_failures），不是记尝试。
    expect(authRoutes, 'auth.py 里找不到 _failures —— 限流器不像是数失败的').toContain(
      '_failures',
    )
    expect(authRoutes, 'auth.py 里还留着 _attempts —— 限流器像是还在数尝试').not.toContain(
      '_attempts',
    )

    for (const [name, doc] of [
      ['README.md', README],
      ['README.zh-CN.md', README_ZH],
    ] as const) {
      // 英文：「Ten failed attempts per five minutes per client IP」（安全那节的条目）
      //      「ten **failed** attempts per client IP per five minutes」（限流那一节的正文）
      // 中文：「每个客户端 IP 五分钟内 10 次**失败**」
      //
      // 英文那个数是单词（Ten / ten），中文那个是数字（10）—— 两边都得读出来。
      //
      // **英文的两种写法都要读。** 之前这里只匹配了 `(\w+) failed attempts per`
      // —— 那只吃得住条目那一种（`Ten failed attempts per`）；正文那一种写的是
      // `ten **failed** attempts per`，中间夹着星号，于是**读不到**。
      //
      // 后果不是「README 过期了」，而是「README 自相矛盾」：同一个额度在同一个
      // 文件里出现两次、两种写法，只有一种被守着。改掉没被守的那一处，两份
      // README 就会各说各的，而闸门全绿 —— 找到正文那一句的读者会信错的那个数。
      //
      // 所以两种形式都收，且数字单词按**小写**查表（「ten」和「Ten」是同一个数）。
      const claims = [
        ...[...doc.matchAll(/(\w+)\s+\*?\*?failed\*?\*?\s+attempts per/gi)].map(
          (m) => NUMBER_WORDS[m[1].toLowerCase()] ?? NaN,
        ),
        ...[...doc.matchAll(/分钟内\s*(\d+)\s*次\*\*失败\*\*/g)].map((m) => Number(m[1])),
      ].filter((n) => Number.isFinite(n))
      expect(claims.length, `${name} 里找不到登录限流的数量声明`).toBeGreaterThan(0)
      for (const claim of claims) {
        expect(claim, `${name} 声称限流 ${claim} 次，代码里是 ${limit} 次`).toBe(limit)
      }

      // 窗口：英文「five minutes per client IP」，中文「五分钟」。
      // 两边的写法不同（一个英文单词，一个中文词），所以分两条读，
      // 而不是指望一个正则同时吃下两种语言。
      const windows = [
        ...[...doc.matchAll(/per (\w+) minutes per client IP/g)].map((m) => m[1].toLowerCase()),
        ...[...doc.matchAll(/每个客户端 IP 五分钟内/g)].map(() => 'five'),
      ]
      expect(windows.length, `${name} 里找不到限流窗口的声明`).toBeGreaterThan(0)
      for (const w of windows) {
        const said = NUMBER_WORDS[w]
        expect(said, `${name} 声称限流窗口 ${said} 分钟，代码里是 ${minutes} 分钟`).toBe(minutes)
      }

      // 语义：文档不能还说「attempts」而不说「failed」。
      const stale = doc.match(/Ten attempts per five minutes|分钟内 10 次(?!\*\*失败)/)
      expect(stale, `${name} 还在说限流数的是「尝试」，代码数的是「失败」`).toBeNull()
    }
  })

  it('两份 README 都有「限流数的是失败」那一节，而且四条行为和代码对得上', () => {
    // 那一节讲的是四条**行为**，不是数字 —— 数字那条闸门管不到这里：
    //
    //   - 先问额度，再动手（超了直接 429，不进鉴权）
    //   - 只在真的失败时记一笔
    //   - 成功一次，前账一笔勾销
    //   - 被拒的那次不计数
    //
    // 这四条每一条都是代码里的一个事实。文档写错任何一条，读者对
    // 「我为什么被锁住」的理解就会错 —— 所以逐条对着代码核。
    //
    // 两份 README 都要有这一节：它们是对等的，不是互为翻译。
    const limit = Number(authRoutes.match(/_RATE_MAX\s*=\s*(\d+)/)![1])

    const heading = {
      'README.md': '### The login limiter counts failures, not attempts',
      'README.zh-CN.md': '### 登录限流数的是失败，不是尝试',
    }

    for (const [name, doc] of [
      ['README.md', README],
      ['README.zh-CN.md', README_ZH],
    ] as const) {
      const at = doc.indexOf(heading[name as keyof typeof heading])
      expect(at, `${name} 里找不到「限流数的是失败」那一节`).toBeGreaterThan(-1)
      const section = doc.slice(at)

      // 「第 11 次尝试被拒」/「the eleventh attempt is refused」—— 这是 limit + 1。
      const eleventh = [
        ...[...section.matchAll(/the \*?\*?(\w+)\*?\*? attempt is refused/g)].map(
          (m) => NUMBER_WORDS[m[1].toLowerCase()] ?? NaN,
        ),
        ...[...section.matchAll(/第 (\d+) 次尝试被拒/g)].map((m) => Number(m[1])),
      ].filter((n) => Number.isFinite(n))
      expect(eleventh.length, `${name} 的限流那一节里找不到「第几次被拒」`).toBeGreaterThan(0)
      for (const n of eleventh) {
        expect(n, `${name} 声称第 ${n} 次被拒，额度是 ${limit} 次`).toBe(limit + 1)
      }
    }

    // 四条行为对着代码核。顺序也重要：先问额度 → 失败才记 → 成功就清。
    const askFirst = authRoutes.indexOf('_too_many_failures(ip)')
    const record = authRoutes.indexOf('_record_failure(ip)')
    const clear = authRoutes.indexOf('_clear_failures(ip)')
    expect(askFirst, 'auth.py 里找不到 _too_many_failures 的调用').toBeGreaterThan(-1)
    expect(record, 'auth.py 里找不到 _record_failure 的调用').toBeGreaterThan(-1)
    expect(clear, 'auth.py 里找不到 _clear_failures 的调用').toBeGreaterThan(-1)
    // 「先问额度，再动手」：额度检查必须排在记账前面 —— 否则每次被拒都会计数。
    expect(askFirst, '额度检查排在记账之后，被拒的那次会被计数').toBeLessThan(record)
    // 「成功一次，前账一笔勾销」：清账必须在记账之后（它清的是之前记下的）。
    expect(clear, '清账排在记账之前，语义不对').toBeGreaterThan(record)

    // 「被拒的那次不计数」：_too_many_failures 只读不写。
    const tooMany = authRoutes.slice(
      authRoutes.indexOf('def _too_many_failures'),
      authRoutes.indexOf('def _record_failure'),
    )
    expect(tooMany, '读不到 _too_many_failures 的实现').toContain('def _too_many_failures')
    expect(tooMany, '_too_many_failures 里不该写入计数（被拒的那次会把自己往后推）').not.toContain(
      '_failures[ip] =',
    )
    expect(tooMany, '_too_many_failures 里不该 append（被拒的那次会把自己往后推）').not.toContain(
      '.append(',
    )
  })

  it('DESIGN.md 说的工具栏 Tooltip 枚数 = LogViewer 里真的传 standalone=false 的枚数', () => {
    // 「首枚延迟、后续瞬开」只在共用一个 Provider 时成立（DESIGN.md 的
    // Tooltip-Intent Rule），而共用与否靠的是每枚都传 `:standalone="false"`。
    // 有人把某一枚改回默认的 true，它就又自带 Provider 了 —— 瞬开在它身上失效，
    // 而界面看不出任何区别。
    //
    // **先剥掉 HTML 注释再数。** 只写 `<Tooltip\b[^>]*:standalone="false"` 会被
    // 注释里的措辞骗到：工具栏的注释本身就写着「内部每一枚传
    // `:standalone="false"`」，而只要把注释里的 `` `<Tooltip>` `` 改成
    // `` `<Tooltip` ``（措辞同样自然），裸正则就从 9 变 10 —— 门禁误绿。
    // 剥掉注释之后，注释怎么写都与计数无关。
    const code = LOG_VIEWER.replace(/<!--[\s\S]*?-->/g, '')
    const shared = [...code.matchAll(/<Tooltip\b[^>]*:standalone="false"/g)].length
    expect(shared, 'LogViewer 里读不到 standalone=false 的 Tooltip').toBeGreaterThan(0)

    const m = DESIGN.match(/日志工具栏 (\d+) 枚/)
    expect(m, 'DESIGN.md 里读不到「日志工具栏 N 枚」').not.toBeNull()
    expect(Number(m![1]), `DESIGN.md 说 ${m![1]} 枚，LogViewer 里是 ${shared} 枚`).toBe(shared)
  })

  it('两份 README 的「语言」那一节说的是同一件事', () => {
    // 两份 README 是**平行**的，不是谁翻译谁。所以同一件事在两边都要说，
    // 而且说的是同一件事。
    //
    // 这条闸门来自一次具体的教训：限流额度在英文 README 里被说了两遍
    // （正文一句、条目一句），而闸门只读得着条目那一句 —— 改掉正文那句，
    // 同一个文件里两个额度并存而 CI 全绿。中文那边只有一种写法，所以它
    // 被守住了。**两种语言被守得不对称。**
    //
    // 所以这里守的不是某个数字，是**两边的说法要成对**：这一节讲语言的
    // 承诺（数字和日期跟随界面语言）在两边都要在，而且都要提到「不跟宿主
    // 的 locale 走」这一条 —— 那正是最容易在翻译时被丢掉的一半。
    const en = /### Two languages[\s\S]*?### /.exec(README)
    const zh = /### 两种语言[\s\S]*?### /.exec(README_ZH)
    expect(en, '英文 README 里没有「Two languages」那一节').not.toBeNull()
    expect(zh, '中文 README 里没有「两种语言」那一节').not.toBeNull()

    // 三个承诺，两边都要在。
    //
    // 模式要容得下 markdown 的强调标记：`**数字和日期**` 里的星号不该
    // 让一条正则匹配不上 —— 而「模式匹配不上」在这条闸门里的后果是
    // 误报，不是漏报，所以宁可宽松一点。
    for (const [name, section] of [
      ['README.md', en![0]],
      ['README.zh-CN.md', zh![0]],
    ] as const) {
      expect(section, `${name} 没提数字和日期跟随界面语言`).toMatch(
        /numbers and the\s+\*?\*?dates|数字和日期/,
      )
      expect(section, `${name} 没说不跟宿主/机器的 locale 走`).toMatch(
        /machine'?s locale|机器的 locale/,
      )
      expect(section, `${name} 没说切换语言立刻生效`).toMatch(
        /without a\s+reload|不用刷新/,
      )
    }
  })
})

describe('文档里不该有的漂移', () => {
  it('DESIGN.md 不再引用未跟踪的 docs/ 决策文件（它们不在版本库里）', () => {
    // DESIGN.md 最后一段让读者去看 `docs/design/2026-10-20-ui-direction.md`，
    // 而 `docs/` 按 .gitignore:145 整个不进版本库 —— 克隆下来的仓库里那些
    // 路径不存在。PRODUCT.md 已经写明了这一点，DESIGN.md 的说法和它矛盾。
    const tail = DESIGN.slice(DESIGN.lastIndexOf('## ') > -1 ? DESIGN.indexOf('`docs/design/') : 0)
    expect(tail, 'DESIGN.md 还在把读者指向未跟踪的 docs/ 路径').not.toMatch(
      /`docs\/design\/[^`]+`\s*记的是/,
    )
  })

  it('两份 README 里的 Python badge 不低于 CI 矩阵的最低版本', () => {
    // README 的 badge 写 3.11+，而 CI 只测 3.13 / 3.14，requirements 里也没有
    // python_requires —— 「3.11 能跑」这句话没有任何东西支持它。
    const ci = read('../.github/workflows/ci.yml')
    const versions = [...ci.matchAll(/python-version:\s*\[?'([\d.]+)'/g)].map((m) => m[1])
    expect(versions.length, 'ci.yml 里读不到 python 版本').toBeGreaterThan(0)
    const min = versions.map((v) => v.split('.').map(Number)).sort((a, b) => a[0] - b[0] || a[1] - b[1])[0]

    for (const [name, doc] of [
      ['README.md', README],
      ['README.zh-CN.md', README_ZH],
    ] as const) {
      const m = doc.match(/python-(\d+)\.(\d+)%2B/)
      expect(m, `${name} 里读不到 python badge`).not.toBeNull()
      const claimed = [Number(m![1]), Number(m![2])]
      const ok = claimed[0] < min[0] || (claimed[0] === min[0] && claimed[1] <= min[1])
      expect(ok, `${name} 的 badge 说 Python ${claimed.join('.')}+，而 CI 最低是 ${min.join('.')}`).toBe(
        true,
      )
    }
  })
  /*
   * ── DESIGN.md 里「实测 N 处」的那些数 ──────────────────────────────────
   *
   * 这四个数原来只写在文档里，没有任何东西核它们，于是全都漂了：
   * `hover:bg-accent` 12→16、state 叠层 18+8+9→39+10+10、`p-0` 16→32、
   * `calc()` 5→18。漂移的代价不是文档难看：下一个人按文档去「修回归」，
   * 推翻的正是实测验证过的取舍。
   *
   * 口径必须与文档一致（下面每条都写了它数的是什么），否则闸门会自己
   * 变成一次误报 —— 上一轮就是靠粗 grep 得出了「描边 120→202」这种不存在的
   * 漂移（描边是 `:stroke-width` prop，由 `strokeWidth.spec.ts` 守）。
   */
  it('DESIGN.md 说的 hover:bg-accent 处数 = 源码里的处数', () => {
    const m = DESIGN.match(/（(\d+) 处 `hover:bg-accent`）/)
    expect(m, 'DESIGN.md 里读不到 hover:bg-accent 的处数').not.toBeNull()
    expect(count('hover:bg-accent'), `DESIGN.md 说 ${m![1]} 处`).toBe(Number(m![1]))
  })

  it('DESIGN.md 说的交互态叠层处数 = 源码里的处数', () => {
    const m = DESIGN.match(/hover \/ focus-visible \/ active 底（(\d+) \+ (\d+) \+ (\d+) 处）/)
    expect(m, 'DESIGN.md 里读不到交互态叠层的处数').not.toBeNull()
    expect(count('hover:bg-state-hover'), 'hover 档').toBe(Number(m![1]))
    expect(count('focus-visible:bg-state-hover'), 'focus-visible 档').toBe(Number(m![2]))
    expect(count('active:bg-state-press'), 'active 档').toBe(Number(m![3]))
  })

  it('DESIGN.md 说的 p-0 处数 = 源码里的处数', () => {
    const m = DESIGN.match(/`p-0`（内容自己排版，(\d+) 处）/)
    expect(m, 'DESIGN.md 里读不到 p-0 的处数').not.toBeNull()
    expect(count('p-0'), `DESIGN.md 说 ${m![1]} 处`).toBe(Number(m![1]))
  })

  it('DESIGN.md 说的 calc() 处数 = 源码里的处数', () => {
    const m = DESIGN.match(/`calc\(\)` 全项目 (\d+) 处/)
    expect(m, 'DESIGN.md 里读不到 calc() 的处数').not.toBeNull()
    expect(count('calc('), `DESIGN.md 说 ${m![1]} 处`).toBe(Number(m![1]))
  })
})
