<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useMediaQuery } from '@vueuse/core'
import { useI18n } from 'vue-i18n'
import AppHeader from './AppHeader.vue'
import AppSidebar from './AppSidebar.vue'
import MobileDrawer from './MobileDrawer.vue'
import GlassAmbient from '@/components/common/GlassAmbient.vue'
import ShellPointerAmbient from '@/components/common/ShellPointerAmbient.vue'
import { useKeyboardShortcuts } from '@/composables/useKeyboardShortcuts'
import { useAiStore } from '@/stores/ai'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const ai = useAiStore()

// 抽屉里的「搜索 / 跳转」→ 往上一级交给 App：命令面板的 ref 在 App 手里
// （CommandPalette 渲染在 AppLayout 之外），这里只是转发。
const emit = defineEmits<{
  'open-palette': []
}>()
// ponytail: key on path (not fullPath) — query changes (e.g. ?search=foo → ?search=bar)
// would force a full RouterView remount, destroying Pinia-less state and
// re-fetching everything. Path-only key preserves child state across
// query-only nav (filter changes, pagination).
const key = computed(() => route.path)
/** Pod 详情页不套 container：日志要宽度和高度，不要 1400px 上限和 32px 留白。 */
const bleed = computed(() => route.name === 'pod-detail')

// 导航是一条 52px 的轨，恒定如此。日志是这个产品的舞台，导航是「去哪里」，
// 而值班时你几乎不换页 —— 184px 的常驻标签栏是在跟日志抢屏幕。标签靠 hover
// 浮出（见模板），触屏走抽屉。
const mobileOpen = ref(false)
const isMobile = useMediaQuery('(max-width: 767px)')
const mainEl = ref<HTMLElement | null>(null)

/**
 * 悬停意图：鼠标掠过轨不该把侧栏闪开。
 *
 * CSS 里那 120ms 的 `transition-delay` 只是**推迟展开的起点**，不是取消：
 * 鼠标横穿屏幕时在轨上停了 120ms 以上（横穿 52px 只要几十毫秒，但停顿、
 * 减速、或者从左缘出发都会超过），侧栏照样展开一次。所以需要一个真正的
 * 「取消未完成的展开」：指针进来时起一个定时器，到点才加 `.rail-open`；
 * 指针在到点之前离开就把它清掉 —— 掠过完全不展开。
 *
 * 指针**已经在**轨上时移出去再移回来（读者在轨里上下移动）不算掠过，所以
 * 只在「从外部进入」时计时。
 *
 * 键盘用户不受影响：Tab 进侧栏时 `focusin` 直接展开（没有指针，就没有
 * “掠过”这回事）。`.rail-open` 与 `.rail:hover` 的样式等价（见 main.css）。
 *
 * **120ms 只拦「掠过」，不拦「误入」。** 实测：指针 3 步横穿轨，60ms 时未展开、
 * 360ms 时已展开 —— 意图判断在跑。但值班时鼠标停在左缘附近是常态，一次 150ms
 * 的停顿就把 184px 的面板推到日志舞台上方。所以这里要区分「**掠过**」与
 * 「**停靠**」：横穿的指针一次都不该把面板闪开，而停下来的读者一定要能把它
 * 唤出来。判据是「**指针停下来了没有**」（见下面）。
 *
 * ── 位移判据原来会把轨**卡死**（实测）──────────────────────────────────
 *
 * 原来那套是「一次判定」：窗口里累计位移超了 40px 就 `clearTimeout` 取消，
 * 然后**再也不管了**。指针此时仍然停在轨上，而 `pointerenter` 不会再来一次
 * （它只在从外部进入时发）—— 于是没有任何东西会重新起那个定时器，轨就
 * **永远收着**，直到读者把指针移出去再移进来。
 *
 * 实测（Chromium，1440×900）：指针进轨后向下走 60px 再停住 → 轨**不开**，
 * 停留 400ms 也不开；同样的操作只要位移 ≤40px 就正常展开。读者视角就是
 * 「有时候鼠标移到左侧菜单唤不出来」—— 而触发条件是「进来以后往目标挪
 * 一点」，那正是使用侧栏的**正常动作**（从轨的上沿挪到某一项）。
 *
 * ── 判据改成「静默」而不是「位移」──────────────────────────────────────
 *
 * 位移判据的**意图**是对的：横穿的指针不该把面板闪开。但「超过阈值就取
 * 消」这个**动作**是错的 —— 取消之后没有恢复路径。
 *
 * 真正要回答的问题是「指针**停下来**了吗」，而不是「指针走了多远」。
 * 于是判据换成一条**去抖**：每次指针移动就把窗口重起，窗口到期（= 指针
 * 连续 120ms 没动）就展开。
 *
 * 这条判据比位移判据更严：横穿的指针**每一刻都在动**，所以窗口一直被重
 * 起，面板一次都不会闪；停下来的读者则在一个窗口的静默后展开。而位移判
 * 据要靠「阈值」去猜横穿，猜错了就是卡死。
 *
 * **位移阈值仍然留着，但只用来分辨「抖动」和「真在动」。** 手停在按钮上
 * 时浏览器仍会派发几像素的 `pointermove`，那些事件不该把窗口一直推后。
 * 3px 是分界：真在移动的指针一步就超过它，而静止时的抖动不会。
 */
const railOpen = ref(false)
let railTimer: ReturnType<typeof setTimeout> | null = null
/** The pointer is inside the rail right now. */
let railHovering = false

const RAIL_INTENT_MS = 120
/**
 * 一个「真在动」的位移阈值（像素）。
 *
 * 3px：静止时的抖动是 1–2px，而真正在移动的指针一步就超过 3px。这个阈值
 * 只用来区分「抖动」与「真在动」，**不参与**「该不该展开」的判断。
 */
const RAIL_MOVE_EPS = 3
/** 上一次 pointermove 的位置，以及自那次以来累计的位移。 */
let railLastX = 0
let railLastY = 0
let railMoveAcc = 0

function onRailEnter(e: PointerEvent) {
  railHovering = true
  // 已经在展开中就什么都不做：指针在轨里从一项移到另一项时 `pointerenter`
  // 会再触发一次，而重起定时器会把一个**已经在进行中**的展开推迟到又
  // 120ms 之后 —— 读者看到的是面板“卡了一下才出来”。
  if (railOpen.value || railTimer) return
  railLastX = e.clientX
  railLastY = e.clientY
  railMoveAcc = 0
  armRailIntent()
}

/**
 * 起一个静默窗口：到期（= 指针已经连续 120ms 没动）就展开。
 *
 * 每次「真在动」都会重起它（见 `onRailMove`），所以它到期的那一刻，
 * 指针就是**停住**的。
 */
function armRailIntent() {
  if (railTimer) clearTimeout(railTimer)
  railTimer = setTimeout(() => {
    railTimer = null
    railOpen.value = true
  }, RAIL_INTENT_MS)
}

/**
 * 指针在轨里移动。
 *
 * **只有「真在动」才重起窗口**（累计位移超过 3px）。抖动不重起 —— 否则
 * 静止的指针会因为浏览器偶发的亚像素 `pointermove` 而永远开不出来。
 *
 * 已经展开时什么都不做：指针在展开的面板里移动不是「离开」，不能把它收起。
 */
function onRailMove(e: PointerEvent) {
  if (railOpen.value) return
  railMoveAcc += Math.hypot(e.clientX - railLastX, e.clientY - railLastY)
  railLastX = e.clientX
  railLastY = e.clientY
  if (railMoveAcc < RAIL_MOVE_EPS) return
  railMoveAcc = 0
  // 指针还在动 → 它不是停靠，把窗口推后。
  armRailIntent()
}

function onRailLeave() {
  railHovering = false
  if (railTimer) {
    clearTimeout(railTimer)
    railTimer = null
  }
  railOpen.value = false
}

function onRailFocusIn() {
  railOpen.value = true
}

function onRailFocusOut(e: FocusEvent) {
  // 焦点在轨内部移动（Tab 在几个导航项之间）不算离开。
  const next = e.relatedTarget as Node | null
  const el = e.currentTarget as HTMLElement
  if (next && el.contains(next)) return
  if (!railHovering) railOpen.value = false
}

onUnmounted(() => {
  if (railTimer) clearTimeout(railTimer)
})

// ponytail: 换页之后把焦点交给主内容 —— 但**只有读者自己发起的换页**。
//
// <main> 有 tabindex="-1"（skip link 需要它），但之前没有任何代码在换页
// 之后把焦点移过去。读屏用户点完侧边栏，页面内容换了，焦点还留在那条
// 链接上 —— 新内容不会被朗读；纯键盘用户的下一次 Tab 又从侧边栏开始，
// 得再 Tab 一遍才到得了正文。WCAG 2.4.3 的焦点顺序问题。
//
// **首次加载不动。** 实测：页面一加载完 `document.activeElement` 就是
// `<main id="main-content">`，第一次 Tab 落在「刷新」按钮上 —— 两个 skip link
// 永远拿不到焦点，键盘用户从第一下起就跳过了「跳到主内容」。
//
// 根因：这个 watch 不是 immediate，但首次导航（`/` → redirect `/dashboard`）
// 让 `route.path` 变化了一次，于是它照常把焦点挪到了 main 上。硬刷新任何一个
// 路径都会经过这个 redirect，所以这条路径是**每次**加载都走，不是偶发。
//
// `navigated` 把「读者按了链接」和「应用刚启动」分开：启动时焦点必须留在
// 文档开头，浏览器自己的 Tab 序才会从 skip link 开始（它在 DOM 里是第一个
// 可聚焦元素，实测 `firstIsSkipLink: true`）。
const navigated = ref(false)
watch(
  () => route.path,
  () => {
    if (!navigated.value) {
      // 第一次 path 变化是启动时的 redirect，不是读者按的。
      navigated.value = true
      return
    }
    void nextTick(() => mainEl.value?.focus())
  },
)

/**
 * 换页之后播报新页面的标题。
 *
 * 焦点移到 `<main>` 只解决了「下一次 Tab 从正文开始」，而读屏用户听到的是
 * 焦点落在哪：**「主区域」**（landmark 名），不是「我到了 Pod 列表」。他按完
 * 侧边栏的一条链接，页面换了，却没有任何东西说换到了哪里 —— 而 `document.title`
 * 是有值的（router/index.ts 的 `applyTitle`），只是没人读它。
 *
 * 所以这里把标题放进一个 polite live region。`polite` 而不是 `assertive`：换页
 * 播报不应该抢断读者正在听的内容。
 *
 * **清空再写。** 连续两次导航到同名页面（Pod A → Pod B，`path` 变了但标题都是
 * 「Pod 详情」）时，live region 的文本没变 → 不播报。所以先置空一个 tick 再写
 * 新值，让它当成一次变化。`route.fullPath` 作为 key：query 变化（筛选、深链）
 * 也会换标题。
 */
const announcement = ref('')
watch(
  () => route.fullPath,
  () => {
    announcement.value = ''
    void nextTick(() => {
      const key = route.meta.titleKey as string | undefined
      announcement.value = key ? t(key) : document.title
    })
  },
)

useKeyboardShortcuts(() => [
  // ponytail: ⌘J「问 Culprit」去掉了。
  //
  // 集群级提问已下线 —— 那个面板问的是仪表盘快照，而仪表盘自己就把
  // 「谁坏了、坏在哪、下一步做什么」说清楚了。现在 AI 只在**有证据**的
  // 地方有意义（Pod 的日志、Pod 的事件、某个节点），而那些地方本来就有
  // 自己的入口。一个在任何页面都能唤起、却什么证据都没有的面板，只能
  // 让模型凭问题里的字编答案 —— 那正是这个产品要避免的。
  { combo: 'g d', handler: () => router.push({ name: 'dashboard' }) },
  { combo: 'g p', handler: () => router.push({ name: 'pods' }) },
  { combo: 'g l', handler: () => router.push({ name: 'aggregate-logs' }) },
  { combo: 'g n', handler: () => router.push({ name: 'nodes' }) },
  { combo: 'g e', handler: () => router.push({ name: 'events' }) },
  { combo: 'g f', handler: () => router.push({ name: 'favorites' }) },
  // ponytail: 原来的 `g a` → /ai 去掉了 —— AI 模型是配置页，住在设置里，
  // 不再是导航目的地。/ai 路径没动，老书签照样能打开。
])
</script>

<template>
  <!-- ponytail: skip-link 在 AppLayout 唯一渲染一次，App.vue 旧副本删除
       (Audit §2.1)。两个目的地：#main-content 给主内容，#sidebar-nav 给导航。 -->
  <a class="skip-link" href="#main-content">{{ t('nav.skipToContent') }}</a>
  <!-- sidebar-nav 只在桌面侧栏渲染（移动端是抽屉），别留死锚点 -->
  <a v-if="!isMobile" class="skip-link" href="#sidebar-nav">{{ t('nav.skipToNav') }}</a>

  <!--
    ponytail: 外壳**占满视口且不滚动**，滚动的是 main。

    原来是 `min-h-dvh`：壳至少一屏，但页面内容更长时它跟着长，于是整个
    文档滚动 —— 侧栏也跟着长。而侧栏是 `absolute inset-y-0`，它的高度等于
    那个跟着内容长的壳，于是侧栏底部的项（设置、语言）被推到**视口之外**：
    实测 900px 视口下轨高 1214px，「设置」落在 y=1211，读者看不见也点不到，
    除非先滚动页面。

    改成 `h-dvh` + `overflow-hidden`：壳锁在一屏，滚动交给 `main`
    （它已经是 `overflow-x-auto`，加 `overflow-y-auto` 就是两个方向都自己滚）。
    于是侧栏恒等于视口高，底部的项永远在视口内。

    这不是为了塞下语言按钮才改的 —— 那是症状。**底部的项本来就在视口外**：
    轨高 1214px、视口 900px，「设置」在 y=1211。语言按钮只是让这件事
    变得明显（它必须天天点，而设置偶尔才点）。
  -->
  <div class="shell-root relative h-dvh overflow-hidden bg-background flex flex-col">
    <!-- The glass chrome refracts this layer; opaque data surfaces sit above it. -->
    <GlassAmbient variant="shell" />
    <!--
      品牌层的指针环境光：一团贴着指针走的低饱和冷光（只在精细指针 + 未要求
      reduced-motion 时挂载）。它 z-0、在所有不透明数据表面之下，所以不会
      透到表格/日志背后 —— DESIGN.md 的「品牌层规则」第 1 条。
    -->
    <ShellPointerAmbient />

    <!-- ponytail: 边框从 <header> 挪进 AppHeader 自己的 sticky 根节点 ——
         否则两层 border-b 叠出 2px 分隔线，而且外层那条会随页面滚走，
         顶栏固定后底部就没有线了。 -->
    <header class="relative z-20 shrink-0">
      <AppHeader
          @open-mobile-menu="mobileOpen = true"
      />
    </header>

    <div class="relative z-10 flex-1 flex min-h-0">
      <aside
        v-if="!isMobile"
        class="relative shrink-0 w-[52px]"
        :aria-label="t('nav.main')"
      >
        <!--
          导航是浮在内容之上的一块面板，hover 时展开成 184px。

          展开不推挤内容 —— 否则 hover 一下整个页面重排，而 hover 恰恰发生在
          鼠标横穿屏幕的时候。absolute + 自己的底色/边线/阴影让它读成「盖在
          上面」，收回去时宽度动画回到 52px。

          没有「钉住」：hover 已经给了标签，第二种机制做同一件事只是在轨里
          多一个没人点的按钮。触屏走抽屉（带文字）。
        -->
        <nav
          id="sidebar-nav"
          tabindex="-1"
          class="group rail shell-glass-sidebar absolute inset-y-0 left-0 z-30 w-[52px] overflow-hidden transition-[width] ease-app dur-base"
          :class="railOpen && 'rail-open'"
          :aria-label="t('nav.main')"
          @pointerenter="onRailEnter"
          @pointermove="onRailMove"
          @pointerleave="onRailLeave"
          @focusin="onRailFocusIn"
          @focusout="onRailFocusOut"
        >
          <AppSidebar :collapsed="true" />
        </nav>
      </aside>

      <!--
        ponytail: main 自己滚（两个方向都是），壳不滚。

        壳锁在一屏（`h-dvh overflow-hidden`）之后，滚动必须落在 main 身上 ——
        否则内容超出视口时会被壳的 `overflow-hidden` 裁掉，读者看到的是
        「下面还有内容，但滚不到」。

        `overflow-x-auto` 是原有的：日志行很长，要能横向看。它和
        `overflow-y-auto` 是两个独立的轴，Tailwind 的两个工具类各管一个，
        不冲突。
      -->
      <main
        id="main-content"
        ref="mainEl"
        class="shell-main flex-1 min-w-0 overflow-x-auto overflow-y-auto focus:outline-none"
        tabindex="-1"
      >
        <!--
          ponytail: Pod 详情页全出血。

          其余页面是「读一屏信息」，需要 container 的 1400px 上限和 32px 呼吸
          空间。详情页是「看日志」—— 日志要的是宽度（长行不折）和高度（多看
          几行），所以这一页不套 container：宽度吃满到视口右缘，高度由页面自己
          用 100dvh 减顶栏算。日志舞台因此多拿 32px 宽 + 64px 高。
        -->
        <div :class="bleed ? '' : 'container py-6 md:py-8'">
          <slot v-if="$slots.default" />
          <RouterView v-else v-slot="{ Component }">
            <Transition name="page" mode="out-in">
              <div :key="key" class="page-stage">
                <component :is="Component" />
              </div>
            </Transition>
          </RouterView>
        </div>
      </main>
    </div>
  </div>

  <MobileDrawer
    :open="mobileOpen"
    @close="mobileOpen = false"
    @open-palette="emit('open-palette')"
  />

  <!--
    换页播报。见上面 `announcement` 的注释：焦点移到 main 之后，读屏只念
    landmark 名，不说到了哪一页。
  -->
  <div class="sr-only" aria-live="polite" aria-atomic="true">{{ announcement }}</div>
</template>
