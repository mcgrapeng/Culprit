<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { TooltipProvider } from 'reka-ui'
import { Clock, History, Search, X, Bot } from '@lucide/vue'
import { Input } from '@/components/ui/input'
import { Button } from '@/components/ui/button'
import { Popover, PopoverTrigger, PopoverContent } from '@/components/ui/popover'
import { Tooltip } from '@/components/ui/tooltip'
import { SEVERITY_FILTER_CHIPS } from '@/composables/useLogSeverityCounts'
import type { AggregatedFilter } from '@/composables/useAggregatedLogFilter'
import { TIME_RANGES, timeRangeLabelKey } from '@/lib/timeRanges'
import { cn, formatNumber } from '@/lib/utils'
import { useLogQueryAutocomplete } from '@/composables/useLogQueryAutocomplete'
import LogQuerySuggestions from '@/components/log/LogQuerySuggestions.vue'
import { parseJsonLine, collectJsonFieldValues } from '@/lib/logJson'

/**
 * 聚合日志页的筛选栏 —— 搜索（同一套查询语法）/ 级别芯片 / Pod 与容器芯片。
 *
 * 收的是 `useAggregatedLogFilter` 的整份返回：它全是 ref，传对象下去不破坏
 * 响应性，而把这一百多行留在视图里会把那一页撑成两个主题。
 *
 * 芯片与日志面板同一副样子（筛选器用药丸）：同一类控件在同一页里不该长得像
 * 两个东西。
 */
const props = defineProps<{
  filter: AggregatedFilter
  /**
   * 时间窗（`null` = 不限）。
   *
   * 它**不**在 `useAggregatedLogFilter` 里：那份 composable 管的是「轴上
   * 这些行里显示哪几行」，而窗口管的是「服务器回来的是哪条轴」。两件事放进
   * 同一个状态里，就会出现一个持久化的窗口 —— 下次进页就看不见全部日志。
   */
  since: string | null
  /**
   * 时间窗的**上界**（ISO 时间戳；`null` = 读到最新）。
   *
   * 与 `since` 同一层证据边界，同样不进持久化筛选。kubelet 只认 `sinceSeconds`，
   * 上界由后端按行的时间戳裁掉 —— 这里只负责把读者选的那个时刻发出去。
   */
  until: string | null
  /**
   * 读的是**上一个实例**（崩溃前那一轮）——`kubectl logs --previous`。
   *
   * 与 `since`/`until` 同一层：证据的边界，不进持久化筛选。它是个**状态**
   * 不是一个动作：开着的时候面板里是上一轮的行，读者必须一眼看得出。
   */
  previousInstance?: boolean
  /**
   * trace 过滤生效时那枚「分析这条 trace」能不能点。
   *
   * 与 Pod 详情页同一枚按钮（`LogViewer` 工具栏）：只筛出 0 行时不渲染 ——
   * 点下去发不出任何证据，摆在那里是句空话。
   */
  traceAiAvailable?: boolean
}>()
const emit = defineEmits<{
  'update:since': [value: string | null]
  'update:until': [value: string | null]
  'update:previous-instance': [value: boolean]
  nextHit: []
  prevHit: []
  /** 把当前 trace 过滤下的行交给 AI —— 「某个 trace 内的日志」的专属入口。 */
  analyzeTrace: []
}>()
const { t } = useI18n()

/**
 * 查询框自动补全 —— 与 Pod 日志面板同一套（同一个算法、同一个下拉）。
 *
 * 候选来自这条轴：Pod / 容器芯片的清单是现成的；trace id 与 JSON 字段从
 * 可见行里取（`traceIdOf` 是这条轴的口径）。
 */
const ac = useLogQueryAutocomplete({
  query: props.filter.search,
  sources: computed(() => {
    const rows = props.filter.visibleLines.value
    const traces = new Set<string>()
    const fields = new Set<string>()
    for (const l of rows) {
      const id = props.filter.traceIdOf(l)
      if (id) traces.add(id)
      const parsed = parseJsonLine(l.content)
      if (parsed) for (const k of Object.keys(parsed)) fields.add(k)
    }
    return {
      fields: [...fields],
      valuesOfField: (key: string) => collectJsonFieldValues(rows.map((l) => l.content), key),
      containers: [...props.filter.containerOptions.value],
      pods: [...props.filter.podOptions.value],
      traces: [...traces],
    }
  }),
})

/** 搜索框引用：`/` / `f` 聚焦，Esc 失焦；Enter / Shift+Enter 跳命中。 */
const searchInput = ref<{
  focus: () => void
  blur: () => void
  getElement?: () => HTMLInputElement | null
} | null>(null)
function focusSearch(): void {
  searchInput.value?.focus()
}
function blurSearch(): void {
  searchInput.value?.blur()
}
function searchEl(): HTMLInputElement | null {
  return searchInput.value?.getElement?.() ?? null
}

function onSearchInput(): void {
  const el = searchEl()
  ac.inputEl.value = el
  const caret = el && typeof el.selectionStart === 'number' ? el.selectionStart : props.filter.search.value.length
  ac.refresh(caret)
}

function onSearchKeydown(e: KeyboardEvent): void {
  // 候选面板开着时：方向键 / Tab / Enter / Esc 归它管。
  if (ac.onKeydown(e)) return
  if (e.key !== 'Enter' || e.isComposing) return
  e.preventDefault()
  if (e.shiftKey) emit('prevHit')
  else emit('nextHit')
}
defineExpose({ focusSearch, blurSearch })

/** 当前窗口在按钮上的名字（同日志面板）。未知值原样显示，不编一个档位名。 */
const timeRangeLabel = computed(() => {
  const key = timeRangeLabelKey(props.since)
  return key ? t(key) : props.since
})

const timeOpen = ref(false)
function setTimeRange(v: string | null): void {
  timeOpen.value = false
  emit('update:since', v)
}

/**
 * 上界用本地时间输入框（`datetime-local`）：读者看的是自己所在时区的钟点，
 * 发给后端的是 UTC ISO（一个无歧义的瞬间）。展示用同一个本地格式，避免按钮上
 * 写 Z 而输入框是本地钟点这两种口径。
 *
 * 只有 ISO 能被这里重新读回输入框；短格式（5m）是「从现在往前」的相对上界，
 * 没法还原成一个本地钟点，于是输入框留空、按钮原样显示那个 token（不编一个
 * 看似精确的时刻）。
 */
function pad2(n: number): string {
  return String(n).padStart(2, '0')
}

function toLocalInput(iso: string | null): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}T${pad2(d.getHours())}:${pad2(d.getMinutes())}`
}

function formatLocal(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`
}

const untilLabel = computed(() => (props.until ? formatLocal(props.until) : ''))
const untilOpen = ref(false)
const untilDraft = ref('')
const untilInvalid = computed(() => untilDraft.value !== '' && Number.isNaN(new Date(untilDraft.value).getTime()))

// 每次打开按当前值重填：上次没点「应用」的草稿不该留到下一次。
watch(untilOpen, (open) => { if (open) untilDraft.value = toLocalInput(props.until) })

function applyUntil(): void {
  if (!untilDraft.value) return
  const d = new Date(untilDraft.value)
  if (Number.isNaN(d.getTime())) return
  untilOpen.value = false
  emit('update:until', d.toISOString())
}

function clearUntil(): void {
  untilOpen.value = false
  untilDraft.value = ''
  emit('update:until', null)
}

/**
 * 截止时间弹层里的 `datetime-local` 会弹出浏览器原生的日期时间选择器。
 * 原生的选择器不在页面 DOM 里：在它上面点日期 / 钟点时，DismissableLayer
 * 仍会收到「外部 pointerdown / focusin」，于是弹层在选定之前就被关掉，
 * 输入框（连同已选的值）一起卸载 —— 表现就是「时间选不了、确认不了」。
 * 这里只拦掉本层的外部交互关闭；Esc、点触发器、「应用」「至今」照常能关。
 */
function onUntilInteractOutside(e: Event): void {
  e.preventDefault()
}

const CHIP_ACTIVE = 'border-foreground dark:border-accent bg-foreground text-background dark:bg-accent dark:text-accent-foreground'
const CHIP_IDLE = 'border-transparent text-muted-foreground hover:bg-accent hover:text-foreground'
const CHIP_BASE = 'inline-flex items-center gap-1 px-2 py-0.5 min-h-6 rounded-md border transition-colors ease-app dur-fast active:bg-state-press text-xs touch-target'

/**
 * 两个不进查询语法的维度，同一种芯片行渲染两次。
 *
 * 它们只在「轴上真的有多于一个取值」时出现：只有一个 Pod 的轴没有可筛的东西，
 * 一枚写着与「全部」同数的芯片是个点了不动的坏控件。
 */
const axisRows = computed(() => [
  {
    key: 'pod' as const,
    // K8s 术语保留原文；与容器那一行（`t('log.container')`）一样走 i18n ——
    // 同一类控件在同一个面板里都过一道 t()。
    label: t('aggregatedLogs.podLabel'),
    allLabel: t('aggregatedLogs.podAll'),
    groupLabel: t('aggregatedLogs.filterByPod'),
    options: props.filter.podOptions.value,
    selected: props.filter.selectedPod.value,
    counts: props.filter.podChipCounts.value,
  },
  {
    key: 'container' as const,
    label: t('log.container'),
    allLabel: t('log.containerAll'),
    groupLabel: t('log.containerFilterLabel'),
    options: props.filter.containerOptions.value,
    selected: props.filter.selectedContainer.value,
    counts: props.filter.containerChipCounts.value,
  },
].filter((r) => r.options.length > 1))

function selectAxis(key: 'pod' | 'container', value: string | null): void {
  if (key === 'pod') props.filter.selectedPod.value = value
  else props.filter.selectedContainer.value = value
}

/**
 * 级别芯片只在「点了会看到不一样的行」时出现 —— 与日志面板同一条规则
 * （DESIGN.md：计数为 0 的筛选项不渲染；与「全部」同数 = 点了列表不动）。
 * **选中的那枚始终保留** —— 哪怕它计数为 0：选中态从面板上消失的话，
 * 屏幕被筛成「显示 0 / N 行」却没有任何一枚芯片说得出是什么在过滤。
 */
const severityChips = computed(() => {
  const counts = props.filter.severityChipCounts.value
  const all = props.filter.levelAllCount.value
  const active = props.filter.minSeverity.value
  return SEVERITY_FILTER_CHIPS
    .map((chip) => ({ ...chip, count: counts[chip.bucket] }))
    .filter((chip) => active === chip.rank || (chip.count > 0 && chip.count !== all))
})

/**
 * 「未识别」是单独一个筛选（不是第四个档位）：只有真有未识别行、且它不是
 * 「全部」时才出现（全轴都未识别时两枚芯片同数，点了列表不动）。
 * 选中时保留，哪怕刷新后轴上没有未识别行了。
 */
const showUnknownChip = computed(() => {
  const unknown = props.filter.counts.value.unknown
  return props.filter.unknownOnly.value
    || (unknown > 0 && unknown !== props.filter.levelAllCount.value)
})
</script>

<template>
  <div class="rounded-md border border-border bg-card px-3 py-2 space-y-2">
    <div class="flex flex-wrap items-center gap-2">
      <div class="relative min-w-0 w-full sm:w-auto sm:flex-1">
        <Search
          :size="14"
          class="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground pointer-events-none"
          :stroke-width="1.75"
        />
        <Input
          ref="searchInput"
          v-model="filter.search.value"
          :placeholder="t('aggregatedLogs.filterSearchPlaceholder')"
          :aria-label="t('aggregatedLogs.filterSearchLabel')"
          class="pl-8 pr-8 h-7 text-xs coarse:h-9"
          role="combobox"
          aria-autocomplete="list"
          :aria-expanded="ac.hasItems.value"
          aria-controls="agg-log-query-suggestions"
          @input="onSearchInput"
          @keydown="onSearchKeydown"
          @blur="ac.close()"
        />
        <LogQuerySuggestions
          :items="ac.hasItems.value ? ac.items.value : []"
          :active-index="ac.activeIndex.value"
          list-id="agg-log-query-suggestions"
          @pick="(s) => ac.accept(ac.items.value.indexOf(s))"
          @hover="(i) => { ac.activeIndex.value = i }"
        />
        <button
          v-if="filter.search.value"
          type="button"
          class="absolute right-0.5 top-1/2 -translate-y-1/2 inline-flex size-6 items-center justify-center rounded-sm text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring touch-target"
          :aria-label="t('log.clearFilterLabel')"
          @click="filter.clearSearch()"
        >
          <X :size="14" :stroke-width="1.75" />
        </button>
      </div>
      <!--
        正则 / 大小写只作用于裸词与短语（`level:` / `container:` 的语义不变）。
        非法正则按字面量匹配并在旁边说一句 —— 读者打到一半的半个括号不该让
        整页变成「没有匹配」。

        窄屏上只有 `.*` / `Aa` 两个缩写字形，宽屏才显示文字（`hidden sm:inline`），
        所以每枚都带 Tooltip：原生 `title` 触屏上不出现，缩写就没了唯一的解释。
        共用一个 Provider，让「首枚延迟、后续瞬开」成立（同日志面板的工具栏）。
      -->
      <div class="inline-flex items-center rounded-md border border-input shrink-0">
        <TooltipProvider :delay-duration="400" :skip-delay-duration="300">
          <Tooltip :content="t('log.regexToggle')" :standalone="false">
            <template #trigger>
              <button
                type="button"
                :aria-pressed="filter.regexMode.value"
                :aria-label="t('log.regexToggle')"
                :class="cn(
                  'inline-flex items-center justify-center gap-1 min-h-7 min-w-11 px-1.5 rounded-l-md rounded-r-none border-r border-input/60 text-xs font-mono touch-target-y',
                  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                  'transition-colors ease-app dur-fast',
                  filter.regexMode.value ? 'bg-foreground text-background dark:bg-accent dark:text-accent-foreground' : 'text-muted-foreground hover:text-foreground',
                )"
                @click="filter.regexMode.value = !filter.regexMode.value"
              >
                <span aria-hidden="true">.*</span>
                <span class="hidden sm:inline">{{ t('log.regexToggle') }}</span>
              </button>
            </template>
          </Tooltip>
          <Tooltip :content="t('log.caseToggle')" :standalone="false">
            <template #trigger>
              <button
                type="button"
                :aria-pressed="filter.caseSensitive.value"
                :aria-label="t('log.caseToggle')"
                :class="cn(
                  'inline-flex items-center justify-center gap-1 min-h-7 min-w-11 px-1.5 rounded-r-md rounded-l-none text-xs font-mono touch-target-y',
                  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                  'transition-colors ease-app dur-fast',
                  filter.caseSensitive.value ? 'bg-foreground text-background dark:bg-accent dark:text-accent-foreground' : 'text-muted-foreground hover:text-foreground',
                )"
                @click="filter.caseSensitive.value = !filter.caseSensitive.value"
              >
                <span aria-hidden="true">Aa</span>
                <span class="hidden sm:inline">{{ t('log.caseToggle') }}</span>
              </button>
            </template>
          </Tooltip>
        </TooltipProvider>
      </div>
      <span
        v-if="filter.regexInvalid.value"
        class="text-xs text-warning shrink-0 whitespace-nowrap"
        role="status"
      >{{ t('log.invalidRegex') }}</span>
      <!-- 搜索框里那串 `trace:<uuid>` 对读者不是自解释的：它存在 = 这个筛选在生效，点它清除。 -->
      <button
        v-if="filter.traceFilterActive.value"
        type="button"
        :class="cn(CHIP_BASE, CHIP_ACTIVE, 'shrink-0')"
        :title="t('log.traceFilterTitle')"
        :aria-label="`${t('log.traceFilterActive')} · ${t('log.traceFilterTitle')}`"
        @click="filter.clearSearch()"
      >
        <span>{{ t('log.traceFilterActive') }}</span>
        <X :size="12" :stroke-width="2" aria-hidden="true" />
      </button>
      <!--
        「某个 trace 内的日志」的专属入口 —— 与 Pod 详情页工具栏那枚同一形状
        （`log.traceAi`）。聚合页此前只有「AI 分析」一枚总入口：读者得先知道
        「筛完再点顶部按钮」等于「分析这条 trace」，而多数人不会那么想。
      -->
      <button
        v-if="filter.traceFilterActive.value && traceAiAvailable"
        type="button"
        :class="cn(CHIP_BASE, CHIP_IDLE, 'shrink-0')"
        :title="t('log.traceAiTitle')"
        @click="emit('analyzeTrace')"
      >
        <Bot :size="12" :stroke-width="1.75" aria-hidden="true" />
        {{ t('log.traceAi') }}
      </button>
      <!--
        时间窗口：决定服务端回填的是哪一段证据（不是把已经回来的行再筛一遍）。

        放在搜索这一行的右端（`ml-auto`）：窄屏上搜索框已经占满一行，窗口会
        换到下一行并靠右 —— 不会把 `.*` / `Aa` 那组挤成半个控件。文案与日志
        面板同一套 `log.timeRange*`（一份清单，@/lib/timeRanges）。
      -->
      <!--
        上一轮（崩溃前那一轮）。与单 Pod 日志面板同一个控件形态：aria-pressed
        的**状态**（不是动作），开着的时候面板里是死掉那个进程的输出。

        这里不按「重启过没」隐藏：聚合页只知道一批 Pod，有的重启过有的没有，
        事先判断不了。有没有上一轮由响应里的 `no_previous_instance_pods` 说
        （读成功、答案是「从未重启过」—— 不是读失败）。
      -->
      <Button
        variant="ghost"
        size="xs"
        class="shrink-0 gap-1 touch-target-x"
        :class="cn('min-h-6', previousInstance && 'bg-accent text-accent-foreground')"
        :aria-pressed="previousInstance"
        :aria-label="previousInstance ? t('log.previousInstanceOn') : t('log.previousInstanceOff')"
        :title="previousInstance ? t('log.previousInstanceOn') : t('log.previousInstanceOff')"
        @click="emit('update:previous-instance', !previousInstance)"
      >
        <History :size="12" :stroke-width="1.75" />
        <span class="text-xs">{{ t('log.previousInstanceLabel') }}</span>
      </Button>
      <Popover v-model:open="timeOpen">
        <PopoverTrigger as-child>
          <Button
            variant="ghost"
            size="xs"
            class="shrink-0 gap-1 touch-target-x ml-auto"
            :aria-label="t('log.timeRangeLabel')"
            :title="t('log.timeRangeLabel')"
          >
            <Clock :size="12" :stroke-width="1.75" />
            <span class="text-xs">{{ timeRangeLabel }}</span>
          </Button>
        </PopoverTrigger>
        <PopoverContent class="w-[180px] p-1" align="end">
          <button
            v-for="r in TIME_RANGES"
            :key="r.value ?? 'all'"
            type="button"
            class="flex w-full items-center gap-2 px-3 py-1.5 text-left text-xs rounded-sm hover:bg-state-hover focus-visible:bg-state-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            :aria-pressed="since === r.value"
            @click="setTimeRange(r.value)"
          >
            <span class="flex-1">{{ t(r.labelKey) }}</span>
          </button>
        </PopoverContent>
      </Popover>
      <!--
        时间窗的上界（「读到哪个时刻为止」）。与下方的窗口是两件事：`since`
        切的是起点，`until` 切的是终点，两者一起构成一个明确的时间段。
        按钮上没设时写「至今」—— 与「不限」区分：下限不限、上限到此为止。
      -->
      <Popover v-model:open="untilOpen">
        <PopoverTrigger as-child>
          <Button
            variant="ghost"
            size="xs"
            class="shrink-0 gap-1 touch-target-x"
            :aria-label="t('aggregatedLogs.untilLabel')"
            :title="until ? `${t('aggregatedLogs.untilLabel')} · ${until}` : t('aggregatedLogs.untilTitle')"
          >
            <Clock :size="12" :stroke-width="1.75" />
            <span class="text-xs">{{ until ? untilLabel : t('aggregatedLogs.untilLatest') }}</span>
          </Button>
        </PopoverTrigger>
        <PopoverContent class="w-[240px] p-2 space-y-2" align="end" @interact-outside="onUntilInteractOutside">
          <p class="text-xs text-muted-foreground">{{ t('aggregatedLogs.untilTitle') }}</p>
          <input
            v-model="untilDraft"
            type="datetime-local"
            class="w-full rounded-sm border border-input bg-background px-2 py-1 text-xs text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            :aria-label="t('aggregatedLogs.untilInputLabel')"
            :aria-invalid="untilInvalid ? 'true' : undefined"
          >
          <p v-if="untilInvalid" class="text-xs text-warning" role="status">{{ t('aggregatedLogs.untilInvalid') }}</p>
          <div class="flex items-center gap-1">
            <Button variant="outline" size="xs" class="flex-1 text-xs" @click="clearUntil">
              {{ t('aggregatedLogs.untilLatest') }}
            </Button>
            <Button size="xs" class="flex-1 text-xs" :disabled="!untilDraft || untilInvalid" @click="applyUntil">
              {{ t('aggregatedLogs.untilApply') }}
            </Button>
          </div>
        </PopoverContent>
      </Popover>
    </div>

    <!-- 级别芯片：数字是「点了之后会看到几行」（≥ 某档的累积数）。 -->
    <div class="flex flex-wrap items-center gap-1" data-filter="severity">
      <button
        type="button"
        :aria-pressed="filter.minSeverity.value === 0 && !filter.unknownOnly.value"
        :class="cn(CHIP_BASE, filter.minSeverity.value === 0 && !filter.unknownOnly.value ? CHIP_ACTIVE : CHIP_IDLE)"
        @click="filter.setSeverity(0)"
      >
        {{ t('log.filterAll') }}
        <span class="tabular-nums font-normal">{{ formatNumber(filter.levelAllCount.value) }}</span>
      </button>
      <button
        v-for="chip in severityChips"
        :key="chip.bucket"
        type="button"
        :aria-pressed="filter.minSeverity.value === chip.rank"
        :class="cn(CHIP_BASE, filter.minSeverity.value === chip.rank ? CHIP_ACTIVE : CHIP_IDLE)"
        :title="t('log.severityLines', { bucket: chip.bucket, count: formatNumber(chip.count) })"
        @click="filter.setSeverity(chip.rank)"
      >
        <span class="uppercase tracking-wider">{{ chip.bucket }}+</span>
        <span class="tabular-nums font-normal">{{ formatNumber(chip.count) }}</span>
      </button>
      <!--
        未识别的行没有 severity 可比（rank 0），所以它是单独一个筛选而不是第四个
        档位。只在真有未识别行时出现 —— 一枚写着 0 的芯片只是噪声。
      -->
      <button
        v-if="showUnknownChip"
        type="button"
        :aria-pressed="filter.unknownOnly.value"
        :class="cn(CHIP_BASE, filter.unknownOnly.value ? CHIP_ACTIVE : CHIP_IDLE)"
        :title="t('log.severityUnknownLines', { count: formatNumber(filter.counts.value.unknown) })"
        @click="filter.toggleUnknownOnly()"
      >
        <span>{{ t('log.severityUnknown') }}</span>
        <span class="tabular-nums font-normal">{{ formatNumber(filter.counts.value.unknown) }}</span>
      </button>
    </div>

    <!-- Pod / 容器芯片行：都是单选切换，每枚的数字是「点了会看到几行」。 -->
    <div
      v-for="row in axisRows"
      :key="row.key"
      class="flex items-center gap-1.5 overflow-x-auto whitespace-nowrap"
      role="group"
      :aria-label="row.groupLabel"
    >
      <span class="text-xs text-muted-foreground label-caps shrink-0 mr-1">{{ row.label }}</span>
      <button
        type="button"
        :aria-pressed="row.selected === null"
        :class="cn(CHIP_BASE, row.selected === null ? CHIP_ACTIVE : CHIP_IDLE)"
        @click="selectAxis(row.key, null)"
      >
        {{ row.allLabel }}
        <span class="tabular-nums font-normal">{{ formatNumber(row.counts.all) }}</span>
      </button>
      <button
        v-for="opt in row.options"
        :key="opt"
        type="button"
        :aria-pressed="row.selected === opt"
        :title="opt"
        :class="cn(CHIP_BASE, 'max-w-[180px] truncate', row.selected === opt ? CHIP_ACTIVE : CHIP_IDLE)"
        @click="selectAxis(row.key, row.selected === opt ? null : opt)"
      >
        {{ opt }}
        <span class="tabular-nums font-normal shrink-0">{{ formatNumber(row.counts.byValue[opt] ?? 0) }}</span>
      </button>
    </div>
  </div>
</template>
