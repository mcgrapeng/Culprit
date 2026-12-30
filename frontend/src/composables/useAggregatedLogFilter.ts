/**
 * 聚合日志页的筛选接线 —— 共用引擎 + 这一页独有的那两个维度。
 *
 * 文字查询与级别档位照旧走 `useLogFilters`（一份语法，一处实现）；这一层只做
 * 引擎不认的部分：防抖、Pod / 容器这两个不进语法的维度、每枚芯片的计数，以及
 * 「回到同一个工作负载，读者留的筛选还在」。
 */
import { computed, nextTick, ref, watch, type Ref } from 'vue'
import { useDebouncer } from '@/composables/useDebouncer'
import { useLogFilters } from '@/composables/useLogFilters'
import {
  cumulativeSeverityCounts,
  useLogSeverityCounts,
} from '@/composables/useLogSeverityCounts'
import { hasInvalidRegex } from '@/lib/logQuery'
import { buildTraceIdMap } from '@/lib/logTrace'
import {
  DEFAULT_AGGREGATED_FILTER,
  chipCounts,
  distinctValues,
  filterByAttribution,
  readFilterState,
  writeFilterState,
  type AggregatedFilterState,
  type AttributedLine,
} from '@/lib/aggregatedLogFilter'

export function useAggregatedLogFilter(
  lines: Ref<readonly AttributedLine[]>,
  /** `null` = 还没有目标（或没有集群）—— 此时不读也不写。 */
  storageKey: Ref<string | null>,
  /**
   * 当前 `lines` 属于哪个 `storageKey` —— 由视图在「这份轴确实为这个目标读回来
   * 时」写入，没有就等于「不知道轴上是谁家的」。
   *
   * 换目标（页内切集群 / 换工作负载）时 `items` 还是上一个目标的轴（请求尚未
   * 回来，`useCachedFetch.load()` 也不清 `data`）。没有它，`dropUnavailable` 会
   * 拿上一个集群的 Pod 列表去判新目标存下的 `pod`/`container` —— 判不在轴上、
   * 清掉、再回写覆盖新键，读者为新集群存下的筛选就被静默销毁了。
   */
  axisKey: Ref<string | null>,
) {
  const search = ref('')
  /**
   * 已生效的搜索词（防抖之后）。
   *
   * 与日志面板同一个理由：输入框绑 `search`（逐字回显，没有输入延迟），
   * 过滤和「屏幕上剩几行」跟着防抖后的这个词走 —— 两者永远一致。
   */
  const appliedSearch = ref('')
  const minSeverity = ref(0)
  const unknownOnly = ref(false)
  const caseSensitive = ref(false)
  const regexMode = ref(false)
  const selectedPod = ref<string | null>(null)
  const selectedContainer = ref<string | null>(null)

  // 与日志面板同一组参数：120ms / maxWait 600。maxWait 那条尤其要紧 —— 读者
  // 持续输入（拼音逐字、按住退格）时纯 debounce 会让结果永远不更新。
  const searchDebouncer = useDebouncer({ wait: 120, maxWait: 600 })
  watch(search, (v) => {
    // 清空立即生效：读者按 X 是「现在就要全量」，等一个窗口只会像卡住了。
    if (v === '') {
      searchDebouncer.cancel()
      appliedSearch.value = ''
      return
    }
    searchDebouncer.schedule(() => { appliedSearch.value = v })
  })

  const regexInvalid = computed(() =>
    hasInvalidRegex(appliedSearch.value, { caseSensitive: caseSensitive.value, regex: regexMode.value }),
  )

  /**
   * **发给服务端的查询**。
   *
   * 空 = 不筛（服务端返回整条轴）。
   *
   * **正则 / 区分大小写开着时为空** —— 后端这门语言没有这两个维度
   * （`domain/services/log_query.py` 的模块文档明说「后端这门语言没有
   * 正则」）。那种模式下由前端自己筛，所以服务端**不筛**这一段：发了过去
   * 反而会让服务端按「忽略大小写的子串」先筛一遍，把读者用「区分大小写」
   * 特意留下的行先筛掉。
   *
   * 用 `appliedSearch`（防抖后的）而不是 `search`（逐字回显）：防抖才是
   * 「读者停下来了」的那一刻，发出去的才与屏幕上的口径一致。
   */
  const serverQuery = computed(() => {
    if (caseSensitive.value || regexMode.value) return ''
    return appliedSearch.value.trim()
  })

  // 共享引擎：查询语法（level: / -排除 / "短语" / trace: / key=value）+ 级别档位。
  // **只喂整条轴** —— Pod / 容器在它之外套，否则这些维度会同时出现在输入框和
  // 芯片行两处，而两处会互相打架。
  // 与 LogViewer 同一份「跨行共享 UUID」判据（lib/logTrace.ts）。
  // 不传的话 `useLogFilters` 退回「行内第一个 UUID」，会把每请求唯一的
  // httpRequestId 当 trace —— 读者在 Pod 详情页看到的共享 trace 在这里
  // 用 `trace:<uuid>` 会筛不出同一组行（DESIGN.md Trace Id Rule）。
  const traceIdMap = computed(() => buildTraceIdMap(lines.value.map((l) => l.content)))
  function traceIdOf(l: { content: string }): string | null {
    return traceIdMap.value.get(l.content)
  }

  const { filtered, searchMatched, traceFilterActive } = useLogFilters({
    lines,
    search: appliedSearch,
    minSeverity,
    unknownOnly,
    caseSensitive,
    regexMode,
    traceIdOf,
  })

  // 引擎返回的是传进去的那批对象（同一个引用，`pod` 还在）—— 不需要拷贝或
  // 再查一遭，归属列直接可画。

  /**
   * 级别芯片的计数集：当前搜索 ∩ 当前 Pod ∩ 当前容器，**尚未**套级别。
   * 档位是「≥ 某档」，所以计数按累积档位在这些行里数。
   */
  const searchWithinAttribution = computed(() =>
    filterByAttribution(searchMatched.value, selectedPod.value, selectedContainer.value))
  const counts = useLogSeverityCounts(searchWithinAttribution)
  // 芯片显示的是「点了之后会看到几行」，不是该档位自己的行数 —— 写着 2、点下去
  // 得到 5 的芯片在对读者说谎。
  const severityChipCounts = computed(() => cumulativeSeverityCounts(counts.value))
  const levelAllCount = computed(() => searchWithinAttribution.value.length)

  /**
   * 容器芯片在「搜索 + 级别 + Pod」里数，Pod 芯片在「搜索 + 级别 + 容器」里数。
   * 和日志面板同一条纪律：每枚芯片上的数字等于点下去会看到的行数。
   */
  const queryThenPod = computed(() =>
    filterByAttribution(filtered.value, selectedPod.value, null))
  const queryThenContainer = computed(() =>
    filterByAttribution(filtered.value, null, selectedContainer.value))
  const containerChipCounts = computed(() => chipCounts(queryThenPod.value, 'container'))
  const podChipCounts = computed(() => chipCounts(queryThenContainer.value, 'pod'))

  const visibleLines = computed(() =>
    filterByAttribution(filtered.value, selectedPod.value, selectedContainer.value))

  // 轴上有哪些 Pod / 容器。取自**整条轴**（不是筛后的行）：只有一枚 Pod 的轴
  // 没有可筛的东西，芯片行整行不渲染。
  const podOptions = computed(() => distinctValues(lines.value, 'pod'))
  const containerOptions = computed(() => distinctValues(lines.value, 'container'))

  const state = computed<AggregatedFilterState>(() => ({
    search: appliedSearch.value,
    minSeverity: minSeverity.value,
    unknownOnly: unknownOnly.value,
    caseSensitive: caseSensitive.value,
    regexMode: regexMode.value,
    pod: selectedPod.value,
    container: selectedContainer.value,
  }))

  /**
   * 这份轴是不是已经读回来给了**当前**目标。
   *
   * 换目标的那一瞬间它是 false：旧轴还在 `items` 里，而新目标的请求还没回来。
   * `writeFilterState` 也挂在它上面 —— 否则 `resetToDefaults()` 触发的回写会把
   * 新键里存着的筛选覆成默认。
   */
  const axisMatchesTarget = computed(() =>
    storageKey.value !== null && axisKey.value === storageKey.value)

  /**
   * 恢复下来的选择若不在轴上就丢掉。
   *
   * 只在**轴属于当前目标**且非空时才判：轴没读到（挂载时请求还没回来，或刚换了
   * 目标、手上还是上一个目标的轴）时「不在轴上」无从谈起 —— 一判就会把读者
   * 存下的筛选抹掉。
   */
  function dropUnavailable(): void {
    if (!axisMatchesTarget.value) return
    if (lines.value.length === 0) return
    if (selectedPod.value && !podOptions.value.includes(selectedPod.value)) selectedPod.value = null
    if (selectedContainer.value && !containerOptions.value.includes(selectedContainer.value)) {
      selectedContainer.value = null
    }
  }

  function restoreFrom(key: string | null): void {
    const s = key ? readFilterState(key) : { ...DEFAULT_AGGREGATED_FILTER }
    search.value = s.search
    appliedSearch.value = s.search
    minSeverity.value = s.minSeverity
    unknownOnly.value = s.unknownOnly
    caseSensitive.value = s.caseSensitive
    regexMode.value = s.regexMode
    selectedPod.value = s.pod
    selectedContainer.value = s.container
    // 不在 restore 末尾调 dropUnavailable：此刻手才是上一个目标的轴。
  }

  function resetToDefaults(): void {
    searchDebouncer.cancel()
    search.value = ''
    appliedSearch.value = ''
    minSeverity.value = DEFAULT_AGGREGATED_FILTER.minSeverity
    unknownOnly.value = false
    caseSensitive.value = false
    regexMode.value = false
    selectedPod.value = null
    selectedContainer.value = null
  }

  // 目标变了（换工作负载 / 换集群 / 换命名空间）：旧目标的筛选不属于新目标。
  // 首次那份也必须显式读 —— watcher 只管「之后变了」。
  watch(storageKey, (key) => {
    resetToDefaults()
    restoreFrom(key)
  }, { immediate: true })

  // 回写挂在 watcher 上而不是每个操作里：写点太多（两个 toggle、清空、芯片、
  // 快捷键……），散着写必然漏一处。
  //
  // 只在轴已经属于当前目标时写：换目标的那一瞬 state 是 reset/restore 后的值，
  // 此时写回会把新目标存着的筛选覆成默认（读者还没看到这一页）。
  /** 一次性的「这一次变化不要写回去」（见 `clearAllFilters`）。 */
  let skipNextPersist = false

  watch([state, axisKey], ([s]) => {
    const key = storageKey.value
    if (skipNextPersist) {
      skipNextPersist = false
      return
    }
    if (!key || !axisMatchesTarget.value) return
    writeFilterState(key, s)
  })

  watch([podOptions, containerOptions], dropUnavailable)
  // 轴刚属于当前目标时也判一次：options 的 watcher 可能在 axisKey 就位之前
  // 已跑过一轮。
  watch(axisKey, dropUnavailable, { flush: 'post' })

  function setSeverity(rank: number): void {
    minSeverity.value = minSeverity.value === rank ? 0 : rank
    unknownOnly.value = false
  }

  function toggleUnknownOnly(): void {
    unknownOnly.value = !unknownOnly.value
    if (unknownOnly.value) minSeverity.value = 0
  }

  function clearSearch(): void {
    search.value = ''
  }

  /**
   * 清掉全部筛选。
   *
   * `persist: false` 是给**引用角标跳转**用的：清筛选只是为了把那一行露出来，
   * 不是读者的「我不要这些条件了」。照常回写就把读者留在 sessionStorage 里
   * 的条件删掉了 —— 他清一次筛选、看一行、回来，原来的筛选没了。
   *
   * 回写挂在 `watch([state, axisKey])` 上（不在这个函数里），所以「不回写」
   * 需要绕开那个 watcher：`skipNextPersist` 标记 + 下一次写点先看一眼。
   * 标记在**同步**的下一次 watcher 触发时消费掉 —— 上面这些赋值全在同一个
   * tick 里，watch 的 flush 默认是 pre，一次触发一次消费。
   */
  function clearAllFilters(opts: { persist?: boolean } = {}): void {
    if (opts.persist === false) {
      skipNextPersist = true
      // 状态本来就是默认值时 watcher 不会触发，标记不能留到下一次真正要写的
      // 变化上去（那会把读者的一次正常改筛选也吞掉）。
      void nextTick(() => { skipNextPersist = false })
    }
    searchDebouncer.cancel()
    search.value = ''
    appliedSearch.value = ''
    minSeverity.value = 0
    unknownOnly.value = false
    selectedPod.value = null
    selectedContainer.value = null
  }

  return {
    search,
    /**
     * 防抖之后的那个搜索词 —— `visibleLines` 是按它筛出来的。
     *
     * 范围声明必须用它，不能用 `search`（输入框的实时值）：敲完立刻点「分析」
     * 时 `visibleLines` 还是未筛的整条轴，而 `search` 已经把新词写进去了 ——
     * 发给模型的就成了一句「已按 X 筛过」的假话。
     */
    appliedSearch,
    /**
     * 发给服务端的查询（空 = 不筛）。
     *
     * 视图把它放进 `logsApi.aggregate({ query })` —— 筛选在服务端做，
     * 所以 `total` 是「符合条件且读到的行数」。
     */
    serverQuery,
    minSeverity,
    unknownOnly,
    caseSensitive,
    regexMode,
    selectedPod,
    selectedContainer,
    regexInvalid,
    traceFilterActive,
    traceIdOf,
    counts,
    levelAllCount,
    severityChipCounts,
    podChipCounts,
    containerChipCounts,
    podOptions,
    containerOptions,
    visibleLines,
    setSeverity,
    toggleUnknownOnly,
    clearSearch,
    clearAllFilters,
  }
}

/**
 * 整份返回的类型。
 *
 * 筛选栏那个组件收的是**这一整份**（全是 ref，传对象下去不破坏响应性）——
 * 把二十个 prop 逐个传一遍只是把同一张清单写两遍，改一处漏一处。
 */
export type AggregatedFilter = ReturnType<typeof useAggregatedLogFilter>
