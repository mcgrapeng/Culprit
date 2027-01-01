<script setup lang="ts">
/**
 * 聚合日志舞台底部的行详情抽屉条 —— 承载展开态，不撑高虚拟窗口里的行。
 *
 * ## 字段级加/减条件
 *
 * 读者点开一行，看到的是一整条 JSON。想「只看这一个 result」或「去掉这个
 * result」时，以前只能回到搜索框手打 `result=success` —— 而那一行里就写着
 * 字段名和值，复制出来再拼 token 是纯粹的重复劳动（Grafana / Kibana 的
 * Log details 都有这两个动作）。
 *
 * 所以抽屉里列出这一行的字段，每个值带两枚按钮：`+` = 只看这个值，`−` =
 * 排除这个值。它们发出的事件由上层翻译成查询 token（`key=value` / `-key=value`）
 * —— 这里不拼查询串，因为「怎么拼」是查询语法那一层的事。
 */
import { computed, ref, onUnmounted } from 'vue'
import { useI18n } from 'vue-i18n'
import { Copy, Check, X, Plus, Minus } from '@lucide/vue'
import { parseJsonLine, fieldValueToString } from '@/lib/logJson'

export interface ContextLine {
  timestamp: string
  pod: string
  container: string
  severity: string
  content: string
}

const props = defineProps<{
  timestamp: string
  pod: string
  container: string
  severity: string
  /** 已去 ANSI 的完整日志正文。 */
  content: string
  /**
   * 这一行前后的相邻行（轴上可见行的邻居）。
   *
   * 报错行本身信息量极低：`connection refused` 不说明谁在连谁、它前后那两行
   * 做了什么准备。上下文就是「grep -C」的那件事 —— 而在几千行的轴上，靠滚动
   * 数行找邻居既慢又容易数错。
   *
   * 空的（第一行 / 没有邻居）就不渲染上下文区：不编一个「无上下文」的框。
   */
  before?: readonly ContextLine[]
  after?: readonly ContextLine[]
}>()
const emit = defineEmits<{
  close: []
  filterAttribution: [pod: string, container: string]
  /** 按字段值加条件 / 排除条件。`exclude` 为真时是「去掉这个值」。 */
  filterField: [key: string, value: string, exclude: boolean]
}>()
const { t } = useI18n()

const copied = ref(false)
let copyTimer: ReturnType<typeof setTimeout> | null = null
onUnmounted(() => { if (copyTimer) clearTimeout(copyTimer) })

async function copyDetail(): Promise<void> {
  try {
    await navigator.clipboard.writeText(`[${props.pod}/${props.container}] ${props.content}`)
    copied.value = true
    if (copyTimer) clearTimeout(copyTimer)
    copyTimer = setTimeout(() => { copied.value = false }, 1600)
  } catch { /* 剪贴板被拒时不伪造已复制 */ }
}

/**
 * 这一行的结构化字段（非 JSON 行为空）。
 *
 * 用 `parseJsonLine` 而不是摘要：摘要会跳过把 timestamp/level 这些「已经在
 * 别处说过」的字段，而筛选用的是字段本身 —— 一行里写着 `level=error`，读者
 * 就该能按它筛。唯一跳过的是值是对象/数组的（没法写成 `key=value`）。
 */
/**
 * 可以变成 `key=value` 条件的字段。
 *
 * **值里带空白或引号的字段不给按钮** —— 查询语法的 `key=value` token 按空白
 * 切分，也没有给值加引号的转义（`key="a b"` 里的引号会变成值的一部分）。
 * 给了按钮就会写进一个筛出 0 行的条件 —— 那是「看起来能用其实是坏的」。
 * 这些字段照旧可以在搜索框里用 `"短语"` 去找。
 */
const SAFE_VALUE = /^[^\s"]+$/
const SAFE_KEY = /^[A-Za-z_][A-Za-z0-9_.-]*$/

const fields = computed<Array<{ key: string; value: string }>>(() => {
  const parsed = parseJsonLine(props.content)
  if (!parsed) return []
  const out: Array<{ key: string; value: string }> = []
  for (const [k, v] of Object.entries(parsed)) {
    if (v === null || typeof v === 'object') continue
    if (!SAFE_KEY.test(k)) continue
    const s = fieldValueToString(v)
    if (!s || !SAFE_VALUE.test(s)) continue
    out.push({ key: k, value: s })
  }
  return out
})
</script>

<template>
  <div
    class="border-t border-border bg-card px-3 py-2.5 space-y-2 text-xs"
    role="region"
    :aria-label="t('aggregatedLogs.detailTitle')"
  >
    <div class="flex flex-wrap items-center gap-2">
      <span class="font-medium text-foreground">{{ t('aggregatedLogs.detailTitle') }}</span>
      <span class="font-mono text-muted-foreground">{{ timestamp }} · {{ pod }}/{{ container }} · {{ severity }}</span>
      <div class="ml-auto flex items-center gap-1.5">
        <button
          type="button"
          class="inline-flex items-center gap-1 min-h-7 px-2 rounded-md border border-border text-muted-foreground hover:text-foreground hover:bg-state-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          @click="emit('filterAttribution', pod, container)"
        >{{ t('aggregatedLogs.filterByThisPod') }}</button>
        <button
          type="button"
          class="inline-flex items-center gap-1 min-h-7 px-2 rounded-md border border-border text-muted-foreground hover:text-foreground hover:bg-state-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          @click="copyDetail"
        >
          <Check v-if="copied" :size="14" :stroke-width="2" class="text-success" aria-hidden="true" />
          <Copy v-else :size="14" :stroke-width="1.75" aria-hidden="true" />
          <span>{{ copied ? t('aggregatedLogs.copiedOk') : t('aggregatedLogs.copyLine') }}</span>
        </button>
        <button
          type="button"
          class="inline-flex items-center justify-center size-7 rounded-md text-muted-foreground hover:text-foreground hover:bg-state-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          :aria-label="t('aggregatedLogs.detailClose')"
          @click="emit('close')"
        >
          <X :size="14" :stroke-width="2" aria-hidden="true" />
        </button>
      </div>
    </div>

    <!-- 字段值：一键加 / 减条件。只在这一行是 JSON 且有可筛字段时出现。 -->
    <div v-if="fields.length" class="flex flex-wrap items-center gap-1.5">
      <span class="text-muted-foreground shrink-0">{{ t('aggregatedLogs.detailFields') }}</span>
      <span
        v-for="f in fields"
        :key="f.key"
        class="inline-flex items-center gap-1 rounded-md border border-border bg-background pr-1"
      >
        <span class="font-mono pl-1.5 pr-0.5 text-muted-foreground">{{ f.key }}</span>
        <span class="font-mono text-foreground max-w-[220px] truncate">{{ f.value }}</span>
        <button
          type="button"
          class="inline-flex items-center justify-center size-5 rounded-sm text-muted-foreground hover:text-foreground hover:bg-state-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          :title="t('aggregatedLogs.detailFilterInclude', { key: f.key, value: f.value })"
          :aria-label="t('aggregatedLogs.detailFilterInclude', { key: f.key, value: f.value })"
          @click="emit('filterField', f.key, f.value, false)"
        >
          <Plus :size="12" :stroke-width="2" aria-hidden="true" />
        </button>
        <button
          type="button"
          class="inline-flex items-center justify-center size-5 rounded-sm text-muted-foreground hover:text-foreground hover:bg-state-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          :title="t('aggregatedLogs.detailFilterExclude', { key: f.key, value: f.value })"
          :aria-label="t('aggregatedLogs.detailFilterExclude', { key: f.key, value: f.value })"
          @click="emit('filterField', f.key, f.value, true)"
        >
          <Minus :size="12" :stroke-width="2" aria-hidden="true" />
        </button>
      </span>
    </div>

    <!-- 上下文：这一行的相邻行（同一条轴上的前后几行）。 -->
    <div
      v-if="(before && before.length) || (after && after.length)"
      class="space-y-1"
      data-context-block
    >
      <span class="text-muted-foreground">{{ t('aggregatedLogs.detailContext') }}</span>
      <ol class="font-mono text-xs rounded-md border border-border bg-background p-1.5 space-y-0.5 max-h-40 overflow-auto">
        <li
          v-for="(l, i) in before ?? []"
          :key="'b' + i"
          class="flex items-baseline gap-2 text-muted-foreground"
        >
          <span class="tabular-nums shrink-0">{{ l.timestamp }}</span>
          <span class="shrink-0">{{ l.pod }}/{{ l.container }}</span>
          <span class="whitespace-pre-wrap break-all">{{ l.content }}</span>
        </li>
        <li class="flex items-baseline gap-2 text-foreground font-medium">
          <span class="tabular-nums shrink-0">{{ timestamp }}</span>
          <span class="shrink-0">{{ pod }}/{{ container }}</span>
          <span class="whitespace-pre-wrap break-all">{{ content }}</span>
        </li>
        <li
          v-for="(l, i) in after ?? []"
          :key="'a' + i"
          class="flex items-baseline gap-2 text-muted-foreground"
        >
          <span class="tabular-nums shrink-0">{{ l.timestamp }}</span>
          <span class="shrink-0">{{ l.pod }}/{{ l.container }}</span>
          <span class="whitespace-pre-wrap break-all">{{ l.content }}</span>
        </li>
      </ol>
    </div>

    <pre class="whitespace-pre-wrap break-all font-mono text-xs text-foreground bg-background rounded-md border border-border p-2 max-h-48 overflow-auto select-text">[{{ pod }}/{{ container }}] {{ content }}</pre>
  </div>
</template>
