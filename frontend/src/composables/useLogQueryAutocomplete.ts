/**
 * 查询框的**自动补全**状态机 —— 两处输入框共用（Pod 日志面板 + 聚合筛选栏）。
 *
 * ## 状态只有三件
 *
 * - `open`：候选面板开着吗；
 * - `items`：当前光标片段算出来的候选（`lib/logAutocomplete`）；
 * - `activeIndex`：键盘在候选里走到第几个。
 *
 * ## 键盘契约（与浏览器原生下拉一致）
 *
 * - 方向键 ↓ / ↑ 在候选里走（**不走光标** —— 面板开着时那是选择）；
 * - Tab / Enter 接受当前候选（**不提交查询** —— 读者选的是候选，不是「筛吧」）；
 * - Esc 关掉面板（**不清空输入** —— 清空是另一件事）；
 * - 继续打字则重算候选，没有候选自动关。
 *
 * 面板关着时这些键全部放行，读者照旧按 Enter 跳命中。
 */
import { computed, ref, type Ref } from 'vue'
import {
  applySuggestion,
  suggestionsFor,
  type Suggestion,
  type SuggestionSources,
} from '@/lib/logAutocomplete'

export interface UseLogQueryAutocompleteOptions {
  /** 输入框里的当前值（`search`）。 */
  query: Ref<string>
  /** 候选来源（字段名、值、容器、副本、trace）。 */
  sources: Ref<SuggestionSources>
}

export function useLogQueryAutocomplete(opts: UseLogQueryAutocompleteOptions) {
  const open = ref(false)
  const activeIndex = ref(0)
  /** 输入框元素 —— 接受候选之后要把光标放回去。 */
  const inputEl = ref<HTMLInputElement | null>(null)

  const items = ref<Suggestion[]>([])
  let lastQuery = ''
  let lastCaret = 0

  const hasItems = computed(() => open.value && items.value.length > 0)

  /** 重算候选（输入或光标移动之后调）。 */
  function refresh(caret: number): void {
    lastQuery = opts.query.value
    lastCaret = caret
    const next = suggestionsFor(lastQuery, caret, opts.sources.value)
    items.value = next
    if (next.length === 0) {
      open.value = false
      activeIndex.value = 0
      return
    }
    // 读者还在同一个词上继续打字时不重置选择；换了词才回到第一项。
    if (!open.value) activeIndex.value = 0
    open.value = true
    if (activeIndex.value >= next.length) activeIndex.value = next.length - 1
  }

  function close(): void {
    open.value = false
    activeIndex.value = 0
  }

  function accept(index: number = activeIndex.value): void {
    const s = items.value[index]
    if (!s) return
    const { query, caret } = applySuggestion(lastQuery, lastCaret, s)
    opts.query.value = query
    close()
    // 把光标放回替换之后的那个位置（`nextTick` 之后 DOM 的 value 才更新）。
    void Promise.resolve().then(() => {
      const el = inputEl.value
      if (!el || typeof el.setSelectionRange !== 'function') return
      el.focus()
      el.setSelectionRange(caret, caret)
    })
  }

  /**
   * 输入框的 keydown 处理。返回 true = 这一键被面板吃掉了。
   *
   * 面板关着时一律返回 false —— 读者照旧按 Enter 跳命中、按 Esc 失焦。
   */
  function onKeydown(e: KeyboardEvent): boolean {
    if (!hasItems.value) {
      if (e.key === 'Escape' && open.value) { close(); return true }
      return false
    }
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      activeIndex.value = (activeIndex.value + 1) % items.value.length
      return true
    }
    if (e.key === 'ArrowUp') {
      e.preventDefault()
      activeIndex.value = (activeIndex.value - 1 + items.value.length) % items.value.length
      return true
    }
    if (e.key === 'Tab' || e.key === 'Enter') {
      e.preventDefault()
      accept()
      return true
    }
    if (e.key === 'Escape') {
      e.preventDefault()
      close()
      return true
    }
    return false
  }

  return {
    open,
    items,
    activeIndex,
    hasItems,
    inputEl,
    refresh,
    close,
    accept,
    onKeydown,
  }
}
