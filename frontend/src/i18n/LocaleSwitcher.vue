<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { Languages } from '@lucide/vue'
import { setLocale, LOCALES, type Locale } from '@/i18n'
import { cn } from '@/lib/utils'

const { t, locale } = useI18n()

// ponytail: 调用方（AppHeader / AppSidebar）需要把它放到 grid 的指定单元格里。
const props = defineProps<{
  class?: string
  /**
   * 轨态：只留一枚语言图标，点它切换到**另一种**语言。
   *
   * 桌面侧栏恒为轨态（52px），而两枚分段按钮（中文 / EN）加起来比轨还宽
   * —— 所以轨态用图标。图标上的 aria-label 说明「点了会切到哪一门」，
   * 而不是「这是一个语言选择器」：轨里只有一枚按钮，它是**动作**，不是
   * 一组选项。
   */
  collapsed?: boolean
}>()

// Deliberately untranslated: `中文` and `EN` read the same in both locales, so
// the control never relabels itself and there is no chicken-and-egg problem.
const LABELS: Record<Locale, string> = {
  'zh-CN': '中文',
  'en-US': 'EN',
}

/** 轨态图标上写当前语言 —— 图标本身是「现在这一门」。 */
const CURRENT: Record<Locale, string> = {
  'zh-CN': '中',
  'en-US': 'EN',
}

/**
 * 当前这一门语言的短标签。
 *
 * `locale` 从 `useI18n()` 出来是 `string`（vue-i18n 的通用类型），而
 * `CURRENT` 的键是 `Locale` —— 直接索引会报错。这个 computed 是那个转换
 * 唯一的落点，模板里只读它。
 */
const currentLabel = computed(() => CURRENT[(locale.value as Locale)])

/** 点了会切到哪一门。跟着 locale 变 —— 切完之后图标要指向新的一门。 */
const OTHER = computed<Locale>(() => (locale.value === 'zh-CN' ? 'en-US' : 'zh-CN'))

async function pick(l: Locale) {
  // Must await: `setLocale` hands off to dayjs after a microtask, so an
  // un-awaited call would paint one frame of stale-language timestamps.
  //
  // The `.catch()` mirrors the boot-time call in `main.ts` and is
  // belt-and-braces — both locales are statically registered, so nothing here can
  // reject today. It stays so that a future async loader surfaces as a no-op
  // instead of an unhandled rejection through Vue's async error handling.
  await setLocale(l).catch(() => {})
}
</script>

<template>
  <!--
    轨态：一枚图标按钮，点了直接切到另一门语言。

    为什么它该在侧栏里：改语言不用离开导航。原先语言切换器只在抽屉和设置页
    里，而桌面侧栏恒为轨态 —— 于是**桌面用户要换语言，得先点「设置」再往下
    翻**。设置页是配置页，语言不是配置项，它是一条「我在读哪种语言」的
    日常动作。

    尺寸完全照着轨里其他项走（`size-10` 居中 → 展开时 `w-full` 靠左），
    免得展开后这一行和上面几行不是同一个宽度。
  -->
  <button
    v-if="props.collapsed"
    type="button"
    :aria-label="`${t('nav.language')} — ${LABELS[OTHER]}`"
    :title="`${t('nav.language')} — ${LABELS[OTHER]}`"
    :class="cn(
      'relative flex items-center gap-2.5 rounded-md text-base transition-colors ease-app dur-fast',
      'hover:bg-sidebar-accent/60',
      'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background',
      'text-muted-foreground',
      props.class,
    )"
    @click="pick(OTHER)"
  >
    <Languages :size="18" :stroke-width="1.75" class="shrink-0" aria-hidden="true" />
    <!--
      当前这一门语言。轨态藏起来（40px 里一枚图标 + 一个字太挤，而且
      旁边每一项都只有图标）；展开时出现 —— 那时它才是「我现在读的是
      中文 / EN」这个信息该待的地方。
    -->
    <span class="hidden rail-hover:inline">{{ currentLabel }}</span>
  </button>

  <div
    v-else
    role="group"
    :aria-label="'Language / 语言'"
    :class="cn('inline-flex items-center rounded-md border border-border p-0.5 shrink-0', props.class)"
  >
    <button
      v-for="l in LOCALES"
      :key="l"
      type="button"
      :aria-pressed="locale === l"
      :class="cn(
        // ponytail: h-6 → h-7，和侧边栏里另两个分段控件一致。
        // 这个切换也在侧边栏（主导航区），24px 高的按钮点不准。
        'px-2 h-7 text-xs font-medium rounded-md whitespace-nowrap shrink-0 transition-colors ease-app dur-fast touch-target',
        locale === l
          ? 'bg-foreground text-background dark:bg-accent dark:text-accent-foreground'
          : 'text-muted-foreground hover:text-foreground',
      )"
      @click="pick(l)"
    >
      {{ LABELS[l] }}
    </button>
  </div>
</template>
