<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { Settings, Search } from '@lucide/vue'
import { LayoutGroup, motion } from 'motion-v'
import { cn } from '@/lib/utils'
import { eventsApi } from '@/api/endpoints'
import ThemeToggle from '@/components/common/ThemeToggle.vue'
import LocaleSwitcher from '@/i18n/LocaleSwitcher.vue'
import { useClusterStore } from '@/stores/cluster'
import { useCachedFetch } from '@/composables/useCachedFetch'
import { useRefreshOnVisible } from '@/composables/useRefreshOnVisible'
import { NAV_ENTRIES } from './navigation'
import { STORAGE_KEYS } from '@/storage-keys'
import dayjs from '@/utils/dayjs'

const props = withDefaults(defineProps<{
  /** 轨态（桌面侧栏）：只有图标，标签靠 hover 浮出的面板。抽屉里是 false。 */
  collapsed?: boolean
}>(), { collapsed: false })

const emit = defineEmits<{
  navigate: []
  /** 打开命令面板。App 拥有那个 ref（CommandPalette 在 App.vue 里），这里只是请求。 */
  'open-palette': []
}>()

const { t } = useI18n()
const route = useRoute()
const cluster = useClusterStore()
const eventBadge = ref<number>(0)
let badgeTimer: ReturnType<typeof setInterval> | null = null

/**
 * 打开命令面板 —— 和「问 AI」同一种形状：先收起抽屉，再开。
 *
 * 两个 sheet 叠在一起是真正的问题（遮罩叠两层，Esc 要按两次），而抽屉
 * 收起本身是个 transition，nextTick 让它先开始。
 */
function openPalette() {
  emit('navigate')
  void nextTick(() => emit('open-palette'))
}

// ponytail: badge namespace 跟随顶部 combobox，与 Events 页面对齐。
// 否则用户在 default namespace 看到 badge 24 但页面 0 条，怀疑事件丢了。
// (Audit §2.3 + 用户实测反馈)
const badgeData = ref<number | null>(null)
/** 徽标当前说的是哪个范围 —— 用来区分「刷新失败」与「换了一个范围」。 */
let badgeScope = ''
const badgeFetch = useCachedFetch<number>({
  key: '',
  fetcher: async () => {
    const events = await eventsApi.list({
      cluster: cluster.activeCluster,
      namespace: cluster.activeNamespace || '_all',
      limit: 500,
    })
    // ponytail: 徽标数的是「最近 5 分钟里的告警」，和仪表盘那张卡的
    // 口径一样（后端 dashboard 的 warning_events 也是 5 分钟窗口）。
    //
    // 之前这里数的是「最近 500 条事件里有几条 Warning」—— 没有时间窗口。
    // 于是徽标可能显示 1，而仪表盘显示 0（或者反过来），两个数字在同一
    // 屏上打架，读者只能猜哪个是真的。
    //
    // 5 分钟这个窗口也是「需要处理」的时间尺度：一个 20 分钟前烧完就
    // 停了的问题，不该在侧边栏继续闪。
    const cutoff = dayjs().subtract(5, 'minute')
    return events.filter(
      (e) => e.type === 'Warning' && !!e.last_seen && dayjs(e.last_seen).isAfter(cutoff),
    ).length
  },
  data: badgeData as unknown as import('vue').Ref<number | null>,
  loading: ref(false) as unknown as import('vue').Ref<boolean>,
  error: ref<string | null>(null) as unknown as import('vue').Ref<string | null>,
  ttlMs: 30_000,
})
// ponytail: hydrate from cache on mount and watch keys — useCachedFetch handles
// the localStorage TTL check, so this stays the only path that actually hits
// the network every 5 min (vs. 1 min before). 5 min is fine for a sidebar
// badge — the user clicks /events to see the live list anyway.
/**
 * 刷徽标。
 *
 * `force` 跳过 30s 的缓存 —— 切回标签页时必须走网络，否则读回来的正是那份
 * 已经陈旧的缓存，而那次刷新的全部意义就是「我离开过」。定时轮询不需要它：
 * 缓存的 TTL 比轮询周期短，所以每轮都会自然穿透。
 *
 * **调用方必须显式传参。** `watch(src, fn)` 会把 (newVal, oldVal, onCleanup)
 * 传给 fn，所以把本函数直接当回调会把集群名当成 `force` —— 每次切集群都
 * 变成一次强制网络请求。同理 `setInterval(fn, ms)`（浏览器里不传参，但写
 * 成箭头函数才不依赖这一点）。
 *
 * ## 换范围失败必须归零
 *
 * 实测：切到一个连不上的集群，顶栏已经写着新集群的名字，而徽标仍然显示
 * 旧集群的 12。`loadOrHydrate()` 失败时返回 null 而不抛错（它不把上一次的值
 * 报成新鲜的），而这里的 `catch` 只捕抛出的异常 —— 所以那个数字一直留着。
 *
 * 同一个文件里已经有一条同形状的规则：徽标数的是「最近 5 分钟里的告警」，
 * 而换一个 namespace 后那个数就属于另一个范围了。**保留上一个数**只在
 * 「范围没变、只是刷新失败」时是对的（防止闪烁）；范围变了就是另一回事 ——
 * 那是在把旧范围的事实挂在新范围的名字下面，而 PRODUCT.md 把这类错误叫
 * 「关于集群的假事实」。
 *
 * 所以判据是范围变没变，而不是失败与否。
 */
async function refreshEventBadge(force = false) {
  if (!cluster.activeCluster) {
    eventBadge.value = 0
    return
  }
  const scope = `${cluster.activeCluster}\u0000${cluster.activeNamespace || '_all'}`
  const scopeChanged = scope !== badgeScope
  badgeScope = scope
  // Rekey before reading: the watchers below fire on cluster/namespace change,
  // and a handle pinned to the setup-time key would keep replaying the count
  // captured for whatever was selected on mount.
  badgeFetch.rekey(STORAGE_KEYS.cacheEventsBadgeFor(
    cluster.activeCluster, cluster.activeNamespace || '_all',
  ))
  try {
    if (force) {
      // load() 写 data ref；成功与否都回落到“保留上一个数”—— 但仅当范围
      // 没变时（见上面）。
      const ok = await badgeFetch.load(true)
      const v = ok ? badgeData.value : null
      if (typeof v === 'number') eventBadge.value = v
      else if (scopeChanged) eventBadge.value = 0
    } else {
      const v = await badgeFetch.loadOrHydrate()
      if (typeof v === 'number') eventBadge.value = v
      else if (scopeChanged) eventBadge.value = 0
    }
  } catch {
    // 范围变了而读取失败：不能说「那个旧范围的数仍然成立」。
    if (scopeChanged) eventBadge.value = 0
  }
}

onMounted(() => {
  refreshEventBadge()
  // 60s — the same cadence as the dashboard's own poll, so the badge and
  // the dashboard never disagree about how many warnings there are. The
  // page-level events view is still the source of truth; the badge is a
  // "there's something to look at" hint.
  badgeTimer = setInterval(() => { void refreshEventBadge() }, 60_000)
})
onUnmounted(() => {
  if (badgeTimer) clearInterval(badgeTimer)
})

// 切回标签页时补刷，且必须穿透缓存（见 refreshEventBadge 的 force）。
useRefreshOnVisible({ refresh: () => refreshEventBadge(true) })
watch(() => cluster.activeCluster, () => { void refreshEventBadge() })
watch(() => cluster.activeNamespace, () => { void refreshEventBadge() })

// ponytail: 导航项的唯一清单在 `./navigation` —— 命令面板（⌘K）读的是同一份。
// 之前两边各自硬编码，侧栏加了 services / workloads / access / checks /
// timeline，命令面板还停在六项，那些页面在 ⌘K 里搜不到。
//
// AI 模型是配置页，住在设置里（`/ai` 路径不动，书签不失效），不跟总览 /
// Pods 这类每天干活的面并排。
//
// 徽标那个筛选是写在这里、不放在 navigation.ts 里的：清单是静态的，
// 而徽标数是每个渲染周期都在变的运行时值。
//
// **徽标点进去就该是告警。**徽标写着「1」，读者点它的心理预期是「带我去
// 看那 1 条」。之前跳转到 /events，而那一页默认列 500 条事件（真实集群：
// 498 条 Normal、2 条 Warning），告警排在很后面。于是徽标说的是「有 1 条
// 告警」，点进去看到的却是一屏调度完成的流水账。没有徽标（没有告警）的
// 时候还是普通的一页 —— 那时候读者要的就是全部事件。
const navItems = computed(() => NAV_ENTRIES.filter(e => e.inSidebar).map(e => ({
  path: e.path,
  label: t(e.labelKey),
  icon: e.icon,
  badge: e.path === '/events' ? eventBadge.value : 0,
  query: e.path === '/events' && eventBadge.value > 0 ? { type: 'Warning' } : undefined,
})))

const isActive = (path: string) =>
  route.path === path || route.path.startsWith(path + '/')

// One shared layout id lets the active pill slide between entries instead of
// cross-fading in place. Rail and drawer are independent mounted trees.
const activePillId = computed(() => `sidebar-active-${props.collapsed ? 'rail' : 'drawer'}`)
const activePillTransition = { type: 'spring', stiffness: 520, damping: 38, mass: 0.7 } as const
</script>

<template>
  <LayoutGroup :id="activePillId">
  <nav class="flex flex-col h-full py-3" :aria-label="t('nav.main')">
    <div class="flex-1 flex flex-col gap-1 px-1.5" :class="!props.collapsed && 'gap-0.5'">
      <!--
        问 Culprit：单独一行，放在导航项之前。

        它不是导航目的地（点了不会换路由，是打开一个覆盖面板），所以
        样式刻意和导航项区分开：带边框、底色更实。混在导航项里会被
        读成「另一个页面」，而它是「问一句话」。

        放在最上面是因为它是这个产品最该被看见的能力，而总览页恰恰
        是「还不知道该问哪个 Pod」的时候 —— 那正是该问的时刻。
      -->

      <!--
        搜索 / 跳转 —— 只在抽屉里（触屏）。

        ⌘K 是键盘和弦，触屏上没有这个键，而资源搜索（打 Pod 名直接跳详情）
        是这个产品最快的导航路径。之前抽屉 13 项里没有任何搜索入口，那个
        能力在手机上是结构性不可达的。

        不在轨态渲染：桌面上 ⌘K 够用，轨里多一个 40px 的图标只是占位，而轨
        里「该省位置」是它存在的理由。
      -->
      <button
        v-if="!props.collapsed"
        type="button"
        class="mb-2 flex items-center gap-2.5 rounded-md px-2.5 h-8 text-base transition-colors ease-app dur-fast hover:bg-sidebar-accent/60 text-muted-foreground hover:text-sidebar-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
        :aria-label="t('nav.search')"
        @click="openPalette"
      >
        <Search :size="16" :stroke-width="1.75" class="shrink-0" aria-hidden="true" />
        <span class="flex-1 truncate font-menu text-left">{{ t('nav.search') }}</span>
      </button>

      <router-link
        v-for="item in navItems"
        :key="item.path"
        :to="{ path: item.path, query: item.query }"
        :class="cn(
          'relative flex items-center gap-2.5 rounded-md text-base transition-colors ease-app dur-fast',
          'hover:bg-sidebar-accent/50',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background',
          // ponytail: 当前项是一枚填充药丸 + 左缘一道灯。
          //
          // 竖线在 16px 图标的行里几乎看不见 —— 截图里「总览」和旁边几项
          // 几乎一样。药丸改用共享 layout id 的玻璃药丸：换页时从上一项滑到
          // 当前项，读者能看见「我去了哪」而不是一处亮起、另一处瞬间熄灭。
          // 灯（.lamp-edge）是轨态的判定：52px 里只有图标，一枚药丸读不出
          // 「我在哪」，一道贴边的暖光读得出，而且和日志舞台的「下一个」光标
          // 是同一种语言。
          isActive(item.path)
            ? 'text-sidebar-foreground font-medium'
            : 'text-muted-foreground',
          props.collapsed
            ? 'justify-center size-10 mx-auto rail-hover:w-full rail-hover:justify-start rail-hover:px-2.5 rail-hover:mx-0 touch-target'
            : 'px-2.5 h-8',
        )"
        :aria-current="isActive(item.path) ? 'page' : undefined"
        :aria-label="item.label"
        @click="$emit('navigate')"
      >
        <motion.span
          v-if="isActive(item.path)"
          :layout-id="activePillId"
          :transition="activePillTransition"
          class="sidebar-active-pill pointer-events-none absolute inset-0 rounded-md"
          aria-hidden="true"
        />
        <span v-if="isActive(item.path)" class="lamp-edge z-10" aria-hidden="true" />
        <component
          :is="item.icon"
          :size="props.collapsed ? 18 : 16"
          :stroke-width="1.75"
          class="relative z-10 shrink-0"
          aria-hidden="true"
        />
        <!-- 轨态：标签在 hover 浮出的面板里才出现（group 在 AppLayout 的 nav 上）。 -->
        <span
          :class="cn('relative z-10 flex-1 truncate font-menu', props.collapsed && 'hidden rail-hover:inline')"
        >{{ item.label }}</span>
        <span
          v-if="item.badge"
          :class="cn(
            'relative z-10 ml-auto inline-flex items-center justify-center h-4 min-w-[16px] px-1 rounded-sm bg-warning/15 text-warning text-xs font-mono tabular-nums',
            props.collapsed && 'hidden rail-hover:inline-flex',
          )"
          :title="t('nav.warningBadgeHint')"
          :aria-label="t('nav.warningBadgeHint', { count: item.badge })"
        >
          {{ item.badge }}
        </span>
        <!-- 轨态没有数字的位置（40px 里塞不下计数），改成图标角上一颗灯点。 -->
        <span
          v-if="props.collapsed && item.badge"
          class="absolute top-1.5 right-1.5 z-10 size-1.5 rounded-full bg-warning rail-hover:hidden"
          aria-hidden="true"
        />
      </router-link>
    </div>

    <div class="pt-2 border-t border-sidebar-border flex flex-col gap-0.5 px-1.5">
      <!--
        偏好（主题 + 语言）只在抽屉里渲染：轨态 52px 塞不下（主题切换本身
        78px），而设置页里有同一组控件 —— 轨态去设置页改主题。
      -->
      <!--
        轨态的语言按钮 —— 唯一在轨里渲染的偏好控件。

        主题没进轨是因为换主题是**偶尔**的事，而语言是**每天**的事：中文
        工程师读英文界面，或者反过来，一列标签一半看得懂一半看不懂，
        每翻一次页面都要在脑子里翻译一遍。把这个开关放进设置页（要退出
        导航、往下翻、找到它）等于把它藏起来。

        一枚图标就够（轨态 40px 命中区），图标上写当前这一门（中文 / EN）
        —— 按钮本身就是状态，不需要展开就知道现在读的是哪种语言。点它
        切到另一门。
      -->
      <LocaleSwitcher
        v-if="props.collapsed"
        :collapsed="true"
        class="justify-center size-10 mx-auto rail-hover:w-full rail-hover:justify-start rail-hover:px-2.5 rail-hover:mx-0 rail-hover:h-8 touch-target"
      />
      <router-link
        to="/settings"
        :class="cn(
          'relative flex items-center gap-2.5 rounded-md text-base transition-colors ease-app dur-fast',
          'hover:bg-sidebar-accent/50',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background',
          isActive('/settings')
            ? 'text-sidebar-foreground font-medium'
            : 'text-muted-foreground',
          props.collapsed
            ? 'justify-center size-10 mx-auto rail-hover:w-full rail-hover:justify-start rail-hover:px-2.5 rail-hover:mx-0 touch-target'
            : 'px-2.5 h-8',
        )"
        :aria-current="isActive('/settings') ? 'page' : undefined"
        :aria-label="t('nav.settings')"
        @click="$emit('navigate')"
      >
        <motion.span
          v-if="isActive('/settings')"
          :layout-id="activePillId"
          :transition="activePillTransition"
          class="sidebar-active-pill pointer-events-none absolute inset-0 rounded-md"
          aria-hidden="true"
        />
        <span v-if="isActive('/settings')" class="lamp-edge z-10" aria-hidden="true" />
        <Settings :size="props.collapsed ? 18 : 16" :stroke-width="1.75" class="relative z-10 shrink-0" aria-hidden="true" />
        <span :class="cn('relative z-10 flex-1 truncate font-menu', props.collapsed && 'hidden rail-hover:inline')">{{ t('nav.settings') }}</span>
      </router-link>
      <!--
        偏好：主题 / 语言。

        ## 为什么是「标签在左、控件在右」的两行

        原来两组控件并排挤在一个 `h-8` 的行里。抽屉 280px、两侧 `px-1.5`
        之后剩 256px，而主题三枚（84px）+ 语言两枚（56px）+ 间隙 —— 纸面
        上放得下，**实际放不下**：语言分段按钮的标签（「中文」/「EN」）加
        内边距是 56px+，加上主题组的边框与内边距，280px 的抽屉里两组控件
        互相挤压 —— 截图里那一行读成「一枚图标 + 一个孤零零的『中』字」，
        语言切换器自己的两个选项被压掉了一个。

        所以拆成**两行，每行一个控件**：一行主题，一行语言。行高给到 28px
        的控件 + 上下各 6px，两行一共 40px —— 比原来那一行只多 8px，而
        每一个控件都拿到了它自己的全部宽度。

        「标签在左、控件在右」是成熟侧栏的标准分层（Linear / Vercel /
        shadcn 的 Footer 都是这个形状）：读先知道这一行是干什么的，再
        看到当前值。不写标签的话，三枚主题图标要靠图标猜（太阳/月亮/
        显示器），而一个「中」字孤零零地立在那里，读者不知道那是**当前
        语言**还是**一个待选项**。

        标签用 `label-caps`：它本来就是一枚小标题（不是正文），而中文
        界面下 `label-caps` 会自动关掉 uppercase 与字距（见 main.css）——
        中文标签不需要字母间距。
      -->
      <div v-if="!props.collapsed" class="flex flex-col gap-1 pt-1.5">
        <div class="flex items-center justify-between gap-2 h-7 px-2.5">
          <span class="text-xs font-medium text-muted-foreground label-caps shrink-0">
            {{ t('theme.label') }}
          </span>
          <ThemeToggle />
        </div>
        <div class="flex items-center justify-between gap-2 h-7 px-2.5">
          <span class="text-xs font-medium text-muted-foreground label-caps shrink-0">
            {{ t('nav.language') }}
          </span>
          <LocaleSwitcher />
        </div>
      </div>
    </div>
  </nav>
  </LayoutGroup>
</template>
