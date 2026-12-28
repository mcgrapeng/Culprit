<script setup lang="ts">
/**
 * 跨 Pod 的历史日志检索。
 *
 * ## 为什么它是「可选」的
 *
 * 后端没配历史日志后端时，这个面板仍然存在、仍然能用 —— 它会说
 * 「历史检索不可用：没有配置历史日志后端」，而**不是**给一个空列表。
 *
 * 那个区别是本组件存在的全部理由：空列表会被读成「这个命名空间从来没
 * 出过事」，而真相是「我们没有那条通路」。值班的人会据此认定「没问题」。
 *
 * ## 能力是能力，结果是结果
 *
 * `available` 与 `total` 分开报。后端挂了 → `available: false` 且带一句
 * 人话原因；查过了确实没有 → `available: true, total: 0`。
 */
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { Search, Loader2, History, AlertTriangle, Bot, ChevronLeft, ChevronRight } from '@lucide/vue'

import { logsApi } from '@/api/endpoints'
import type { HistorySearchOut, LogLineOut } from '@/api/types'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { isFetchNetworkError, readApiError } from '@/lib/apiError'
import { getAnsiSegmentsFor } from '@/utils/ansiToHtml'
import { severityAcuityClass } from '@/lib/severityAcuity'
import { isUnknownSeverity } from '@/composables/useLogSeverityCounts'
import { useAiStore } from '@/stores/ai'
import { attributedEvidenceLine } from '@/domain/services/aiCitations'

const props = withDefaults(defineProps<{
  namespace: string
  /** 预填的 Pod 名（从 Pod 详情页进来时）。空 = 整个命名空间。 */
  pod?: string | null
  /** 预填的容器名。空 = 所有容器。 */
  container?: string | null
}>(), {
  pod: null,
  container: null,
})

const { t } = useI18n()
const ai = useAiStore()

const podInput = ref(props.pod ?? '')
const containerInput = ref(props.container ?? '')
const keywordInput = ref('')
const queryInput = ref('')
// 默认给一个有界窗口（最近 24h）：不带下界的检索等于扫全表，而历史后端的
// 时间窗上限是 30 天；读者要更早的范围自己改。
const sinceInput = ref('24h')
const untilInput = ref('')
// 值班时最想看的是「最近那段」—— 默认倒序（最新在前）。
const sortInput = ref<'asc' | 'desc'>('desc')

const PAGE_SIZE = 500
const offset = ref(0)

const loading = ref(false)
const error = ref('')
const result = ref<HistorySearchOut | null>(null)

const rows = computed<LogLineOut[]>(() => result.value?.items ?? [])

/** 后端此刻通不通。null = 还没查过。 */
const available = computed<boolean | null>(() => result.value?.available ?? null)

/**
 * 这一页后面还有没有 —— 读后端 `has_more`（适配器多要一行换来的事实），
 * 不再用「满页 = 可能还有」去猜：满页而恰好没有更多时下一页按钮会点出一个
 * 空页，而最后一页不满 500 行却可能还有下一页。
 */
const hasMore = computed(() => result.value?.has_more === true)

// PodDetailView is reused across /pods/ns/a -> /pods/ns/b navigation, so the
// props change without remounting. Initializing once left the search pinned
// to the previous pod while the page named the new one.
watch(() => [props.pod, props.container], ([pod, container]) => {
  podInput.value = pod ?? ''
  containerInput.value = container ?? ''
  result.value = null
  offset.value = 0
  error.value = ''
  loading.value = false
  ++searchSeq
})

async function fetchPage(nextOffset: number): Promise<void> {
  const mine = ++searchSeq
  loading.value = true
  error.value = ''
  try {
    const out = await logsApi.history(props.namespace, {
      pod: podInput.value.trim() || null,
      container: containerInput.value.trim() || null,
      keyword: keywordInput.value.trim() || null,
      query: queryInput.value.trim() || null,
      since: sinceInput.value.trim() || null,
      until: untilInput.value.trim() || null,
      sort: sortInput.value,
      limit: PAGE_SIZE,
      offset: nextOffset,
    })
    if (mine !== searchSeq) return
    result.value = out
    offset.value = nextOffset
  } catch (e) {
    if (mine !== searchSeq) return
    // 网络层失败给一句人话 —— 「Failed to fetch」在中文界面里既不像
    // 错误也不告诉读者查哪一层。
    const { message, status, network } = readApiError(e)
    error.value = message
      ?? (status ? `HTTP ${status}` : (network || isFetchNetworkError(e))
        ? t('state.networkError')
        : t('history.searchFailed'))
    result.value = null
  } finally {
    if (mine === searchSeq) loading.value = false
  }
}

let searchSeq = 0

async function search(): Promise<void> {
  await fetchPage(0)
}

async function nextPage(): Promise<void> {
  await fetchPage(offset.value + PAGE_SIZE)
}

async function prevPage(): Promise<void> {
  await fetchPage(Math.max(0, offset.value - PAGE_SIZE))
}

/** 把这一页结果交给 AI 分析 —— 「分析任意日志片段」的其中一种来源。 */
function analyzeWithAi(): void {
  if (!rows.value.length) return
  // 与另外两个入口同一份契约（`attributedEvidenceLine`）：
  // `<ISO 时间戳> [<LEVEL>] [<container>] <原始内容>`。以前这里发的是
  // `timestamp [LEVEL] [container] content`，LEVEL 大写、括号位置也与后端
  // prompt 描述的形状不一致。
  const lines = rows.value.map(attributedEvidenceLine)
  ai.openSnippet({
    logContent: lines.join('\n'),
    scope: [
      `source=history namespace=${props.namespace}`,
      podInput.value.trim() ? `pod=${podInput.value.trim()}` : '',
      queryInput.value.trim() ? `search=${queryInput.value.trim()}` : '',
      sinceInput.value.trim() ? `since=${sinceInput.value.trim()}` : '',
      untilInput.value.trim() ? `until=${untilInput.value.trim()}` : '',
      `offset=${offset.value}`,
      `page=${rows.value.length}`,
      `sort=${sortInput.value}`,
    ].filter(Boolean).join(' '),
  })
}
</script>

<template>
  <div class="flex flex-col gap-3 p-3">
    <!--
      查询条件。

      命名空间是**锁死**的：一次检索扫的是整个命名空间，而「整个集群」不是
      一个人该随手做的事（那是几十万个 Pod 的日志）。
    -->
    <div class="flex flex-wrap items-end gap-2">
      <div class="flex flex-col gap-1">
        <label for="history-ns" class="text-xs text-muted-foreground">
          {{ t('history.namespace') }}
        </label>
        <Input
          id="history-ns"
          :model-value="namespace"
          disabled
          class="w-40 font-mono"
        />
      </div>
      <div class="flex flex-col gap-1">
        <label for="history-pod" class="text-xs text-muted-foreground">
          {{ t('history.pod') }}
        </label>
        <Input
          id="history-pod"
          v-model="podInput"
          :placeholder="t('history.podPlaceholder')"
          class="w-40 font-mono"
        />
      </div>
      <div class="flex flex-col gap-1">
        <label for="history-container" class="text-xs text-muted-foreground">
          {{ t('history.container') }}
        </label>
        <Input
          id="history-container"
          v-model="containerInput"
          :placeholder="t('history.containerPlaceholder')"
          class="w-32 font-mono"
        />
      </div>
      <div class="flex flex-col gap-1">
        <label for="history-keyword" class="text-xs text-muted-foreground">
          {{ t('history.keyword') }}
        </label>
        <Input
          id="history-keyword"
          v-model="keywordInput"
          :placeholder="t('history.keywordPlaceholder')"
          class="w-44"
        />
      </div>
      <div class="flex flex-col gap-1">
        <label for="history-since" class="text-xs text-muted-foreground">
          {{ t('history.since') }}
        </label>
        <Input
          id="history-since"
          v-model="sinceInput"
          :placeholder="t('history.sincePlaceholder')"
          class="w-28 font-mono"
        />
      </div>
      <div class="flex flex-col gap-1">
        <label for="history-until" class="text-xs text-muted-foreground">
          {{ t('history.until') }}
        </label>
        <Input
          id="history-until"
          v-model="untilInput"
          :placeholder="t('history.untilPlaceholder')"
          class="w-28 font-mono"
        />
      </div>
      <div class="flex flex-col gap-1">
        <label for="history-sort" class="text-xs text-muted-foreground">
          {{ t('history.sort') }}
        </label>
        <select
          id="history-sort"
          v-model="sortInput"
          class="h-9 rounded-md border border-input bg-background px-2 text-base text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <option value="desc">{{ t('history.sortDesc') }}</option>
          <option value="asc">{{ t('history.sortAsc') }}</option>
        </select>
      </div>
      <Button :disabled="loading" @click="search">
        <Loader2 v-if="loading" :size="14" class="animate-spin" aria-hidden="true" />
        <Search v-else :size="14" aria-hidden="true" />
        {{ t('history.search') }}
      </Button>
    </div>

    <!--
      `trace:` 查询走了正文子串回落而不是独立字段的精确匹配 —— 说清这件事，
      否则读者会把「正文里碰巧带这段」当成「所有链路匹配」。
    -->
    <p
      v-if="available === true && result?.trace_match === 'message'"
      class="flex items-start gap-2 rounded-md border border-border bg-muted px-3 py-2 text-xs text-muted-foreground"
      role="status"
    >
      <AlertTriangle :size="14" :stroke-width="1.75" class="mt-px shrink-0" aria-hidden="true" />
      <span>{{ t('history.traceMessageFallback') }}</span>
    </p>

    <!-- 查询语法：与实时日志面板同一门语言 -->
    <div class="flex flex-col gap-1">
      <label for="history-query" class="text-xs text-muted-foreground">
        {{ t('history.query') }}
      </label>
      <Input
        id="history-query"
        v-model="queryInput"
        :placeholder="t('history.queryPlaceholder')"
        class="font-mono"
        @keydown.enter="search"
      />
    </div>

    <!-- 失败：说清楚是「没查成」，不是「没有」。 -->
    <div
      v-if="error"
      class="flex items-start gap-2 rounded-md border border-warning-border bg-warning-bg px-3 py-2 text-xs text-warning"
      role="alert"
    >
      <AlertTriangle :size="14" :stroke-width="1.75" class="mt-px shrink-0" aria-hidden="true" />
      <span>{{ error }}</span>
    </div>

    <!--
      没配后端 / 后端连不上。

      这里说「不可用」并给出原因，**不是**一个空表格。空表格会被读成
      「这个命名空间从来没有出过事」。
    -->
    <div
      v-else-if="available === false"
      class="flex items-start gap-2 rounded-md border border-border bg-muted px-3 py-2 text-xs text-muted-foreground"
      role="status"
    >
      <AlertTriangle :size="14" :stroke-width="1.75" class="mt-px shrink-0" aria-hidden="true" />
      <span>
        {{ t('history.unavailable') }}
        <span v-if="result?.unavailable_reason"> — {{ result.unavailable_reason }}</span>
      </span>
    </div>

    <!-- 时间窗被收窄：不播报，读者会以为「这个范围里没有」。 -->
    <p
      v-if="available === true && result?.narrowed_from"
      class="flex items-start gap-2 rounded-md border border-warning-border bg-warning-bg px-3 py-2 text-xs text-warning"
      role="status"
    >
      <AlertTriangle :size="14" :stroke-width="1.75" class="mt-px shrink-0" aria-hidden="true" />
      <span>{{ t('history.narrowed', { from: result.narrowed_from }) }}</span>
    </p>

    <!-- 查过了，确实没有。 -->
    <div
      v-if="available === true && rows.length === 0 && offset === 0"
      class="flex items-start gap-2 px-1 py-6 text-base text-muted-foreground"
      role="status"
    >
      <History :size="16" :stroke-width="1.75" class="mt-px shrink-0" aria-hidden="true" />
      <span>{{ t('history.empty') }}</span>
    </div>

    <!-- 结果。offset > 0 的空页也要保留翻页器，否则翻过最后一页就回不来了。 -->
    <div v-else-if="rows.length || offset > 0" class="min-h-0 overflow-auto">
      <div class="mb-2 flex flex-wrap items-center gap-2">
        <p class="text-xs text-muted-foreground">
          {{ t('history.resultCount', { count: rows.length, backend: result?.backend }) }}
          <span v-if="offset > 0"> · {{ t('history.pageOffset', { offset }) }}</span>
        </p>
        <div class="ml-auto flex items-center gap-1">
          <Button
            variant="outline"
            size="xs"
            :disabled="loading || offset === 0"
            @click="prevPage"
          >
            <template #icon><ChevronLeft :size="13" :stroke-width="1.75" /></template>
            {{ t('history.prevPage') }}
          </Button>
          <Button
            variant="outline"
            size="xs"
            :disabled="loading || !hasMore"
            @click="nextPage"
          >
            {{ t('history.nextPage') }}
            <template #icon><ChevronRight :size="13" :stroke-width="1.75" /></template>
          </Button>
          <Button variant="outline" size="xs" @click="analyzeWithAi">
            <template #icon><Bot :size="13" :stroke-width="1.75" /></template>
            {{ t('history.analyzeWithAi') }}
          </Button>
        </div>
      </div>
      <div class="font-mono text-xs leading-relaxed">
        <div
          v-for="(row, i) in rows"
          :key="i"
          class="flex gap-2 border-b border-border/40 py-0.5"
        >
          <span class="shrink-0 text-muted-foreground">{{ row.timestamp }}</span>
          <span
            v-if="row.pod"
            class="shrink-0 text-info"
          >{{ row.pod }}</span>
          <span class="shrink-0 text-muted-foreground/70">{{ row.container }}</span>
          <span class="inline-flex shrink-0 items-center gap-1">
            <span class="acuity-cell" :class="severityAcuityClass(row.severity)" aria-hidden="true" />
            <span
              v-if="!isUnknownSeverity(row.severity)"
              class="text-xs font-medium"
              :class="severityAcuityClass(row.severity) === 'bg-error' ? 'text-error'
                : severityAcuityClass(row.severity) === 'bg-warning' ? 'text-warning'
                  : 'text-muted-foreground'"
            >{{ row.severity.toUpperCase() }}</span>
          </span>
          <span class="min-w-0 break-all whitespace-pre-wrap"><span
            v-for="(seg, si) in getAnsiSegmentsFor(row)"
            :key="si"
            :class="seg.cls"
          >{{ seg.text }}</span></span>
        </div>
      </div>
    </div>
  </div>
</template>
