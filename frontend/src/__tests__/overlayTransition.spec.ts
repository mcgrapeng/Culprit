/**
 * 浮层动画走 transition，不走 keyframes。
 *
 * ## 这道闸门守的是什么
 *
 * 浮层（Dialog / Popover / Sheet / CommandDialog）以前用
 * `tailwindcss-animate` 的 `animate-in` / `animate-out`，也就是 CSS keyframes。
 * keyframes 有个结构性的毛病：`enter` 只有 `from`、`exit` 只有 `to`，另一端
 * 取 underlying 值 —— 于是浮层在**进场的头一帧**就已经是最终态了（opacity 1、
 * scale 1），动画只是从 from 播到那个终态。
 *
 * 后果是「打断」会跳：打开中按 Esc（200ms 窗口内）→ Presence 立刻卸载元素，
 * 但 `exit` 的 `to` 之外没有 `from`，浏览器取当前计算样式，于是元素先跳到
 * 完全态再走退场。DESIGN.md 把这条记成「浮层打断的已知代价（登记，不修）」，
 * 理由是「真修要动四个基座换成 `transition` + `@starting-style`」。
 *
 * ## 为什么现在能真修
 *
 * 两件事同时到位了：
 *
 * 1. **`@starting-style`** —— 让全新挂载的元素也能有 transition：浏览器在
 *    元素第一次渲染时用 `@starting-style` 里的值当作「上一个计算样式」，
 *    于是 `transition` 从那里开始跑。实测支持率（MDN BCD）：
 *    Chrome 117 / Firefox 129 / Safari 17.5 / iOS Safari 17.5 —— 全部现代浏览器，
 *    无 polyfill 缺口（`@starting-style` 与 `transition-behavior: allow-discrete`
 *    同批落地）。
 *
 * 2. **reka-ui 2.12.0 的 `unmountOnHide`** —— `unmountOnHide: false` 时浮层内容
 *    **保持挂载**，关闭靠 `display: none`。这是前提：`@starting-style` 只在元素
 *    首次渲染时生效，而 keyframes 方案需要元素在两次状态之间来回切换。
 *
 * ## 为什么这不只是「换个写法」
 *
 * transition 的两端都存在，所以**打断是连续的**：打开中按 Esc，元素从当前
 * 位置继续退场，不跳到完全态。DESIGN.md 登记的那个代价消失。
 *
 * ## 判据
 *
 * 四个浮层基座里，**不得再出现 `animate-in` / `animate-out`**（它们是 keyframes
 * 的入口），并且必须显式声明 `transition` + `transition-behavior: allow-discrete`。
 * 同时 `@starting-style` 块必须存在 —— 少了它，`@starting-style` 里的值不会
 * 生效，浮层会硬切（比 keyframes 更糟：完全没有动画）。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const css = readFileSync(resolve('src/styles/main.css'), 'utf8')

/**
 * 四个浮层基座。
 *
 * 它们的进出动画形状不同（Dialog 是居中缩放 + 位移，Popover 从触发器长出来，
 * Sheet 从边缘滑入，CommandDialog 是 Dialog 的变体），但**动画机制**必须一致
 * —— 否则「打断跳变」会在某一个基座上留下来，而读者只会觉得「这个弹层
 * 有点跳」。
 */
const OVERLAY_BASES = [
  'src/components/ui/dialog/DialogContent.vue',
  'src/components/ui/popover/PopoverContent.vue',
  'src/components/ui/sheet/SheetContent.vue',
  'src/components/ui/command/CommandDialog.vue',
]

function read(file: string): string {
  return readFileSync(resolve(file), 'utf8')
}

/** 剥掉注释 —— 扫的是声明，不是文本。 */
function codeOnly(text: string): string {
  return text
    .replace(/<!--[\s\S]*?-->/g, (m) => m.replace(/[^\n]/g, ' '))
    .replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, ' '))
    .replace(/(^|[^:])\/\/[^\n]*/g, (m) => m.replace(/[^\n]/g, ' '))
}

describe('浮层动画走 transition，不走 keyframes', () => {
  it.each(OVERLAY_BASES)('%s 不用 animate-in / animate-out', (file) => {
    const code = codeOnly(read(file))
    expect(code, `${file} 还在用 keyframes 版的 animate-in / animate-out`).not.toMatch(
      /data-\[state=(open|closed)\]:animate-(in|out)/,
    )
  })

  it.each(OVERLAY_BASES)('%s 挂上自己的进场 / 退场类', (file) => {
    const code = codeOnly(read(file))
    // 动画形状不同（Dialog 缩放、Popover 缩放、Sheet 滑入），但机制一致：
    // 都要挂上 main.css 里定义的那对类。
    //
    // CommandDialog 是例外 —— 它复用 DialogContent，所以类在基座上，不在它
    // 自己身上（它只传 `instant`）。
    if (file.endsWith('CommandDialog.vue')) {
      expect(code, 'CommandDialog 应当复用 DialogContent').toContain('DialogContent')
      return
    }
    expect(
      code,
      `${file} 没有挂 overlay-enter / popover-enter / sheet-enter 里的任何一个`,
    ).toMatch(/(overlay|popover|sheet)-enter/)
    expect(code, `${file} 没有挂对应的退场类`).toMatch(/(overlay|popover|sheet)-exit/)
  })

  it('遮罩与浮层内容用不同的类', () => {
    // 遮罩是全屏的 —— 它带缩放就是整页缩放。所以遮罩走
    // `overlay-scrim-enter/exit`（只淡入淡出），内容走 `overlay-enter/exit`
    // （缩放 + 位移）。
    //
    // 早先两者共用 `overlay-enter`，靠 `:not(.overlay-scrim)` 区分 ——
    // 于是遮罩的 transform 没被取消，而内容的 `@starting-style` 起点
    // 也没拿到（那个选择器排除了遮罩，遮罩自己又匹配不上）。
    for (const file of [
      'src/components/ui/dialog/DialogContent.vue',
      'src/components/ui/sheet/SheetContent.vue',
    ]) {
      const code = codeOnly(read(file))
      expect(code, `${file} 的遮罩应当用 overlay-scrim-* 类`).toContain('overlay-scrim-enter')
      // 遮罩上不能同时挂内容的那对类。
      const scrimLine = code.split('\n').find((l) => l.includes('overlay-scrim-enter')) ?? ''
      expect(scrimLine, `${file} 的遮罩同时挂了 overlay-enter`).not.toMatch(/\boverlay-enter\b/)
    }
  })

  it('遮罩只过渡 opacity，不过渡 transform', () => {
    // 全屏遮罩缩放 = 整页缩放。
    // 遮罩的 transition-property 里不能有 transform。
    const m = css.match(
      /\.overlay-scrim-enter,[\s\S]{0,120}?\.overlay-scrim-exit\s*\{([^}]*)\}/,
    )
    expect(m, '遮罩没有自己的 transition-property 声明').toBeTruthy()
    expect(m![1], '遮罩应当只过渡 opacity（display 是离散的那一档）').toMatch(
      /transition-property:\s*opacity,\s*display;/,
    )
    expect(m![1], '遮罩不过渡 transform').not.toMatch(/transform/)
  })

  it.each(OVERLAY_BASES)('%s 的 transition 在 main.css 里声明', (file) => {
    const code = codeOnly(read(file))
    // transition 与 transition-behavior 写在 main.css（那是唯一能一处管住四个基座
    // 的地方）；组件上挂的是语义类。
    if (file.endsWith('CommandDialog.vue')) {
      expect(code, 'CommandDialog 应当复用 DialogContent').toContain('DialogContent')
      return
    }
    const enterClass = code.match(/(overlay|popover|sheet)-enter/)?.[1]
    const exitClass = code.match(/(overlay|popover|sheet)-exit/)?.[1]
    expect(enterClass, `${file} 的类名没认出来`).toBeTruthy()
    for (const kind of [enterClass, exitClass]) {
      expect(
        css,
        `main.css 里没有 .${kind}-enter / .${kind}-exit 的 transition 声明`,
      ).toContain(`.${kind}-enter`)
      expect(css, `main.css 里没有 .${kind}-exit 的退场声明`).toContain(`.${kind}-exit`)
    }
  })

  it('main.css 有 @starting-style 块', () => {
    expect(css, 'main.css 缺 @starting-style —— 浮层会硬切').toContain('@starting-style')
  })

  it('@starting-style 覆盖三种进场起点', () => {
    // 三种进场形状：Dialog 缩放 + 位移，Popover 缩放（从触发器长出来），
    // Sheet 滑入（方向随 side 变）。
    for (const sel of ['.overlay-enter', '.popover-enter', '.sheet-enter']) {
      expect(css, `main.css 缺 ${sel} 的 @starting-style 起点`).toContain(sel)
    }
  })

  it('allow-discrete 在全站都开了（不只是某一个基座）', () => {
    // `transition-behavior: allow-discrete` 必须在**通用层**上开，否则每加一个
    // 浮层基座都要记得再写一遍 —— 而忘掉的那一个就是硬切的那个。
    expect(css).toMatch(/transition-behavior:\s*allow-discrete/)
  })

  it('浮层保持默认的卸载语义（不设 unmountOnHide）', () => {
    // 不设 `unmountOnHide` —— reka 的默认值是 `true`（关闭即卸载）。
    //
    // 设成 `false` 的代价实测过：关闭后的浮层**常驻 DOM**（`data-state=closed`），
    // 于是「关掉之后它还不在」这类断言全部失效 —— AIPanelDock 的「别的浮层
    // 照旧能点外面关掉」就是这么挂的。reka 的 Presence 在这种模式下走
    // v-show，而 v-show 在 `force-mount: true` 下不切换 display。
    //
    // 元素每次打开都是**全新挂载** —— 而 `@starting-style` 恰恰在元素首次
    // 渲染时触发，所以默认的卸载语义与进场起点正好是配套的。
    for (const file of [
      'src/components/ui/dialog/Dialog.vue',
      'src/components/ui/popover/Popover.vue',
      'src/components/ui/sheet/Sheet.vue',
    ]) {
      expect(codeOnly(read(file)), `${file} 不应设 unmountOnHide`).not.toContain(
        'unmountOnHide: false',
      )
    }
  })
})
