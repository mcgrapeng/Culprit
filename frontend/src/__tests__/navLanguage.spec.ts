/**
 * 一列导航标签，一种语言，一副脸。
 *
 * ## 为什么需要这道闸门
 *
 * 一张截图引发的三件事，其中两件是文案层面的：
 *
 * 1. **中文界面里不夹拉丁词。** 原来 `nav.pods` = 「Pod」、`nav.services` =
 *    「Service」，其余是中文。规则当时定成「Kubernetes 资源名保留原样」——
 *    一个折中。但那个折中的代价是**排版**上的：菜单的字体是一副只含拉丁
 *    字形的 didone，中文落到宋体回落。于是同一列里，「容器组」是宋体、
 *    「Pod」是 didone —— 两副脸。而 didone 的拉丁字形和宋体的中文差得
 *    最远，所以夹在中间的那两个英文反而最扎眼。
 *
 *    现在中文界面全译（容器组 / 服务），而 `main.css` 里那条
 *    `:lang(zh) .font-menu` 保证即使有拉丁字漏进来也不会凑出第二副脸。
 *
 * 2. **英文界面里的命名法统一。** 原来是 Overview / Pods / Nodes /
 *    Services / Workloads / Ingress & Storage / Checks / What changed ——
 *    一列里三种命名法（复数资源名 / 两个资源的复合词 / 一句口语描述），
 *    没有哪两个标签是同一种关系。现在统一成「它指向的那个资源」。
 *
 * 3. **两种语言都要有。** 少一种语言，读者就得在两种语言之间跳。这条由
 *    `i18n/__tests__/messages.test.ts` 守着键对等，这里守的是**内容**。
 *
 * ## 这道闸门守什么
 *
 * - 侧栏用到的每一个 `nav.*` 键，两种语言下都必须有**非空**的值。
 * - 中文值里不许出现拉丁字母（例外：`AI 模型` 里的 AI —— 那是品牌词，
 *   而且它是缩写不是单词）。
 * - 英文值里不许出现中文。
 * - 中文值不许以空格结尾或以空格开头（那通常是半翻译的痕迹）。
 *
 * 不守「中文值必须是什么」—— 那是文案的判断，不是机器能替人做的决定。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import zhCN from '@/i18n/locales/zh-CN'
import en from '@/i18n/locales/en'
import { NAV_ENTRIES } from '@/components/layout/navigation'

/**
 * 侧栏（和命令面板）用到的 nav 键。
 *
 * `NAV_ENTRIES[].labelKey` 已经是完整的 i18n 键（`nav.dashboard`），
 * 所以取值要**按完整键**去 `messages` 里找，而不是在 `messages.nav` 里
 * 用完整键找 —— 后者会找成 `nav.nav.dashboard`。
 */
const NAV_KEYS = [...new Set(NAV_ENTRIES.map((e) => e.labelKey))]

const zhMessages = zhCN as unknown as Record<string, unknown>
const enMessages = en as unknown as Record<string, unknown>

function navOf(messages: Record<string, unknown>): Record<string, string> {
  return messages.nav as Record<string, string>
}

const zhNav = navOf(zhMessages)
const enNav = navOf(enMessages)

/**
 * 从完整键（`nav.dashboard`）取中文 / 英文的值。
 *
 * 消息对象是**嵌套**的：`messages.nav.dashboard`。而 `labelKey` 给的是
 * 带前缀的完整键，所以这里按点号拆开，一层一层走下去。
 */
function valueAt(messages: Record<string, unknown>, key: string): string {
  const parts = key.split('.')
  let node: unknown = messages
  for (const part of parts) {
    if (node === null || typeof node !== 'object') return ''
    node = (node as Record<string, unknown>)[part]
  }
  return typeof node === 'string' ? node : ''
}

const zhValue = (key: string) => valueAt(zhMessages, key)
const enValue = (key: string) => valueAt(enMessages, key)

describe('导航标签：一种语言，一副脸', () => {
  it('侧栏用到的每个 nav 键，两种语言下都有值', () => {
    for (const key of NAV_KEYS) {
      expect(zhValue(key), `zh-CN 缺 ${key}`).toBeTruthy()
      expect(enValue(key), `en-US 缺 ${key}`).toBeTruthy()
    }
  })

  it('中文界面里不夹拉丁词', () => {
    // 例外只有 `AI`（`nav.ai` = 「AI 模型」）—— 那是品牌词的缩写，不是
    // 一个该被翻译的普通名词。除此之外，中文标签里出现拉丁字母就说明
    // 翻译漏了一半。
    //
    // 放行的是**那个词**（AI），不是整个标签：标签里若还有别的拉丁词，
    // 照样是混排。
    const ALLOWED_LATIN = new Set(['AI'])
    for (const key of NAV_KEYS) {
      const value = zhValue(key)
      const latin = value.match(/[A-Za-z]+/g) ?? []
      const unexpected = latin.filter((w) => !ALLOWED_LATIN.has(w))
      expect(
        unexpected,
        `zh-CN 的 ${key} = 「${value}」里夹了拉丁词${unexpected.length ? `（${unexpected.join(', ')}）` : ''} —— ` +
          '中文界面一列标签要同一种文字，副 didone 的拉丁字形和宋体的中文差得最远，混排最扎眼',
      ).toEqual([])
    }
  })

  it('英文界面里不夹中文', () => {
    for (const key of NAV_KEYS) {
      const value = enValue(key)
      expect(
        value.match(/[一-鿿]/),
        `en-US 的 ${key} = 「${value}」里夹了中文`,
      ).toBeNull()
    }
  })

  it('标签没有半翻译的痕迹（首尾空格）', () => {
    for (const [name, valueOf] of [
      ['zh-CN', zhValue],
      ['en-US', enValue],
    ] as const) {
      for (const key of NAV_KEYS) {
        const value = valueOf(key)
        expect(value, `${name} 的 ${key} 首尾有空格`).toBe(value.trim())
      }
    }
  })

  it('英文界面的命名法统一 —— 都是「它指向的那个资源」', () => {
    // 具体是哪些词可以变，但**规则**要成立：菜单里的标签是名词（资源的
    // 名字），不是动词短语、不是描述。
    //
    // 「What changed」是描述（什么时候变的），「Ingress & Storage」是复合
    // （两个资源）—— 一列里三种关系，读的人得先猜每个标签是「一个东西」
    // 还是「一件事」。现在统一成资源名。
    const NOT_A_NOUN = /^(What|How|Why|When|Current|Latest|Recent)\b/
    for (const key of NAV_KEYS) {
      const value = enValue(key)
      expect(
        NOT_A_NOUN.test(value),
        `en-US 的 ${key} = 「${value}」是一句描述，不是资源名 —— ` +
          '一列标签要用同一种命名法，否则读者得先猜每个标签是「一个东西」还是「一件事」',
      ).toBe(false)
    }
    // 复合词也不该有：一个标签指向**一个**目的地。
    for (const key of NAV_KEYS) {
      const value = enValue(key)
      expect(
        value.includes('&'),
        `en-US 的 ${key} = 「${value}」是复合词 —— 一个标签指向一个目的地`,
      ).toBe(false)
    }
  })
})

describe('界面语言跟着界面走', () => {
  it('两种语言的 nav 键完全一样', () => {
    // 键对等由 messages.test.ts 守；这里守的是**侧栏用到的那些** ——
    // 全量键对等不代表侧栏用到的键有值（一个键可以在两种语言里都在，
    // 但值是空的）。
    expect(Object.keys(zhNav).sort()).toEqual(Object.keys(enNav).sort())
  })

  it('页面标题跟侧栏同一套叫法 —— 一个资源只有一个名字', () => {
    // 这一条是 CI 教会的：改了侧栏的叫法，页面标题还留着旧的（Pod /
    // Service），于是 e2e 里「标题应当是 Pod」直接红。
    //
    // 一个词在一个产品里只能有一个名字 —— 侧栏说「容器组」，标题说「Pod」，
    // 读者就得在两个名字之间做一次翻译。
    const zhRoute = (zhMessages.route ?? {}) as Record<string, string>
    const enRoute = (enMessages.route ?? {}) as Record<string, string>

    for (const key of Object.keys(zhRoute)) {
      if (key === 'login' || key === 'podDetail') continue
      expect(
        zhRoute[key],
        `zh-CN 的 route.${key} = 「${zhRoute[key]}」跟侧栏的叫法不一样 —— ` +
          '页面标题和导航说的是同一个东西，读者不该在两个名字之间翻译一次',
      ).toBe(zhValue(`nav.${key}`))
    }

    // 英文那边同理：标题也得是资源名，不能一半 Ingress 一半 What changed。
    const NOT_A_NOUN = /^(What|How|Why|When|Current|Latest|Recent)\b/
    for (const key of Object.keys(enRoute)) {
      if (key === 'login' || key === 'podDetail') continue
      expect(
        NOT_A_NOUN.test(enRoute[key]),
        `en-US 的 route.${key} = 「${enRoute[key]}」是一句描述，不是资源名`,
      ).toBe(false)
      expect(
        enRoute[key].includes('&'),
        `en-US 的 route.${key} = 「${enRoute[key]}」是复合词 —— 一个标签指向一个目的地`,
      ).toBe(false)
    }
  })

  it('main.css 的语言分支规则存在，且跟的是 html lang', () => {
    // `<html lang>` 由 router/index.ts 跟着界面语言写，而菜单字体规则跟的
    // 是同一个开关 —— 两处用同一个开关，语言切换时字体才跟着切。
    const css = readFileSync(resolve('src/styles/main.css'), 'utf8')
    expect(css, 'main.css 里没有按语言分支的菜单字体规则').toMatch(
      /:lang\(zh\)\s+\.font-menu\s*\{[^}]*font-family:[^}]*Songti SC/,
    )
    const router = readFileSync(resolve('src/router/index.ts'), 'utf8')
    expect(router, 'router 里没有跟着 locale 写 html lang').toMatch(
      /documentElement\.lang\s*=\s*String\(i18n\.global\.locale\.value\)/,
    )
  })

  it('轨态侧栏里有一枚语言按钮 —— 换语言不用先点「设置」', () => {
    // 桌面侧栏恒为轨态（52px），而语言切换器原先只在抽屉和设置页里 ——
    // 于是桌面用户要换语言，得先点「设置」再往下翻。设置页是配置页，
    // 语言不是配置项，它是一条「我在读哪种语言」的日常动作。
    //
    // 守的是**轨态**（`collapsed`）那一处：抽屉和设置页里本来就有。
    const sidebar = readFileSync(resolve('src/components/layout/AppSidebar.vue'), 'utf8')
    const railUse = sidebar.match(
      /<LocaleSwitcher(?:(?!<\/?(?:LocaleSwitcher|template))[\s\S])*?v-if="props\.collapsed"[\s\S]*?\/>/,
    )
    expect(
      railUse,
      'AppSidebar 里没有「collapsed 时渲染 LocaleSwitcher」那一处 —— 桌面轨态里换不到语言',
    ).not.toBeNull()
    // 轨态要传 collapsed，否则组件会渲染两枚分段按钮（比轨还宽）。
    expect(railUse![0], '轨态那枚语言按钮没有传 collapsed').toMatch(/:collapsed="true"/)
  })
})
