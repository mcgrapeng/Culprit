/**
 * Central registry of every localStorage key the app reads or writes.
 *
 * Why a registry?
 * - Typos get caught at compile time (vs. raw strings that only blow up at runtime).
 * - A single `git grep STORAGE_KEYS.SOMETHING` finds every reader/writer.
 * - Renaming a key here is one edit, not 20 across the codebase.
 * - TTLs live next to the key, not buried in random `.5 * 60_000` literals.
 *
 * Naming convention:
 * - `app.*`  — long-lived user preferences, written under user control
 * - `cache.*` — short-lived fetch cache. These strings are handed to
 *   useCachedFetch, which persists them under a `cached:` prefix
 *   (`cached:cache:nodes:prod`). TTL lives in the useCachedFetch call.
 *
 * Not every key here is localStorage: `sessionLogScroll` is sessionStorage
 * (the reading position only has to outlive a tab switch, not a browser
 * restart). It belongs in the registry for the same reason as the others —
 * one `git grep STORAGE_KEYS.SOMETHING` finds every reader/writer.
 */
export const STORAGE_KEYS = {
  /** Pod 表格行密度（compact / standard / loose），per user */
  podTableDensity: 'culprit:pod-table-density',

  /**
   * Pod 表格每页条数（10 / 20 / 50 / 100），per user。
   *
   * 个人偏好，不进 URL：进 URL 的那几项都决定「屏幕上剩下哪几行」，而每页
   * 条数只决定一屏能装多少 —— 把偏好写进分享链接会让同事拿到一个他没选过
   * 的页面大小。
   */
  podTablePageSize: 'culprit:pod-table-page-size',

  /** LogViewer wrap vs nowrap toggle */
  appLogWrap: 'culprit:log-wrap',

  /**
   * LogViewer recent search history (last 10 entries)。
   *
   * **sessionStorage**，不是 localStorage —— 和 `sessionLogFilter` /
   * `sessionLogScroll` 同一个理由：「最近搜过什么」是**这一轮排错**的上下文。
   * 两周后打开同一个 Pod，搜索框下面还挂着他上次搜过的十条词，而筛选早就在
   * 新会话里归零了 —— 同一类状态，两种寿命。
   *
   * 原来它是 localStorage：而同一个文件里的筛选与阅读位置都刻意选了
   * sessionStorage（见它们各自的注释）。搜索历史比筛选更接近「这一轮」——
   * 它甚至会预填进搜索框。
   */
  appLogSearchHistory: 'culprit:log-search-history',

  /**
   * AI 分析发给模型的日志行数（100 / 200 / 500）。
   *
   * 这是产品主打承诺「内容发到哪里」里读者最该能调的那一项：面板上写着
   * 「最近 200 行 / N 字符」，而 200 是写死的 —— 读者想少发一点（或者多发
   * 一点去找更早的 OOMKilled）都做不到。
   *
   * 进个人偏好而不进 URL：它不决定屏幕上剩下哪几行（那个才该跟着分享链接走）。
   */
  appAiExcerptLines: 'culprit:ai-excerpt-lines',

  /**
   * cluster store 的集群 + 命名空间选择 —— 跨刷新存活。
   *
   * **按身份分组**：`{ "<用户名>": { cluster, namespace } }`。集群选择是
   * **身份**的属性，不是浏览器的属性 —— Alice 选的集群在 Bob 的会话里根本
   * 不存在（他的 kubeconfig 里没有那个 context），留着它，Bob 的每个请求
   * 都 409。所以这份记录必须知道它属于谁。
   *
   * v3 换了形状（v2 是扁平的 `{cluster, namespace}`，没有归属）。v2 的
   * 记录读不出来、也就认不了 —— 一份不知道属于谁的选择，正是要避免的那
   * 件事。升级后的第一次登录会回到默认集群，之后按人记住。
   */
  appClusterSelection: 'culprit.selection.v3',

  /** UI locale ('zh-CN' | 'en-US') — survives reload, user-controlled */
  appLocale: 'culprit.locale',

  /** Theme mode ('light' | 'dark' | 'system') — survives reload, user-controlled */
  appThemeMode: 'culprit.theme-mode',

  // ─── sessionStorage ───────────────────────────────────────────
  /**
   * LogViewer 的阅读位置（哪个 group 在视口顶 + 往里多少像素）。
   *
   * 三个维度都要进键：`default/nginx` 在几乎每个集群里都存在，只写
   * namespace + pod 会让两个集群的同一个名字互相覆盖阅读位置 —— 读者在
   * A 集群读到的第 200 行，切到 B 集群后落在一个完全无关的位置上。
   *
   * 这条以前是 LogViewer 里裸拼的 `k8s-log-scroll:${ns}:${pod}`，绕过了这个
   * registry —— 而 registry 存在的理由（可 grep、可重命名、TTL 集中）对它
   * 同样成立。
   */
  sessionLogScroll: (cluster: string, namespace: string, pod: string) =>
    `culprit:log-scroll:${cluster}:${namespace}:${pod}`,

  /**
   * 这个 Pod 的日志窗口是否拉宽过（loadEarlier → 5000 行）。
   *
   * 阅读位置的记忆只在**窗口还在**时才落得回去：读者读的是加宽后的深处，
   * 重进页面若窗口归回 500 行，记忆里那组根本不在缓冲里，恢复必然落空。
   * 和 `sessionLogScroll` 同寿命（sessionStorage）、同三个维度、同一个
   * 理由：「这一轮排错」的上下文。
   */
  sessionLogWidened: (cluster: string, namespace: string, pod: string) =>
    `culprit:log-widened:${cluster}:${namespace}:${pod}`,

  /**
   * LogViewer 的**筛选**（级别档位 / 未识别 / 容器 / 搜索词）。
   *
   * 同一个键结构、同样三个维度。
   *
   * 筛选以前完全不持久化：读者在某个 Pod 上按 `e`（只看待处理）、选了一个
   * 容器、看了一屏之后 —— 切到「事件」页签再切回来，或者关掉面板重开，全部
   * 归零。折行模式是持久化的（`appLogWrap`），搜索历史也是，而**决定屏幕上
   * 剩下哪些行**的那几个筛选不是。
   *
   * sessionStorage 而非 localStorage：筛选是「这一轮排错」的上下文。读者在
   * 凌晨三点按「只看待处理」是为了眼前这个 Pod；两周后他打开同一个 Pod，
   * 面板还记得他上次只看错误 —— 那是一条没人要的状态。阅读位置是同一个
   * 道理（见 `sessionLogScroll`）。
   *
   * 搜索词**不进**这里：它每次都不同，而 `appLogSearchHistory` 已经管了「最近
   * 搜过什么」。而且输入框里的词在读者回车之前就写进 sessionStorage，会让
   * 输入框显得「记得他打到一半的话」。
   */
  sessionLogFilter: (cluster: string, namespace: string, pod: string) =>
    `culprit:log-filter:${cluster}:${namespace}:${pod}`,

  /**
   * 聚合日志页的筛选（搜索词 / 级别档位 / 未识别 / Pod / 容器 / 查询模式）。
   *
   * 与 `sessionLogFilter` 同一寿命（sessionStorage）、同一理由（「这一轮排错」
   * 的上下文），但键的维度是**工作负载目标**：`default/web` 这样的名字在每个
   * 集群里都存在，少一维就会两个集群的同一个 Deployment 互相覆盖读者的筛选
   * （同 `sessionLogScroll` 的三个维度）。
   *
   * **搜索词在这里**，与 `sessionLogFilter` 的划法不同：那一页有
   * `appLogSearchHistory` 管「最近搜过什么」，这一页没有，而这一页的搜索词就是
   * 「哪些行还在屏幕上」的那个条件 —— 回到同一个工作负载，只剩半截筛选等于
   * 把读者留的那句话悄悄改了。写的也是**已生效**的词（防抖之后），不是打到
   * 一半的半个词。
   */
  sessionAggregatedLogFilter: (cluster: string, namespace: string, kind: string, name: string) =>
    `culprit:aggregated-log-filter:${cluster}:${namespace}:${kind}:${name}`,

  /**
   * 事件页的滚动位置。
   *
   * 原来在 EventsView 里裸拼（`culprit:events-scroll:…`），绕过了这个
   * registry —— 而 registry 存在的理由（可 grep、可重命名、维度集中）对它
   * 同样成立：改键名或加维度时 `git grep STORAGE_KEYS` 找不到它，两套键格式
   * 各自漂移（03-P3-3）。
   */
  sessionEventsScroll: (cluster: string, namespace: string, type: string) =>
    `culprit:events-scroll:${cluster}:${namespace}:${type}`,

  /**
   * Pod 表格的滚动位置。键里带决定「这是哪个视图」的每一个维度 —— 少了
   * 任何一维，读者翻页 / 换密度后的位置记忆就会串。
   *
   * 搜索词**不进**键：每敲一个字符就换一次键，一次搜索把整个视图的位置
   * 记忆全丢（与 `sessionLogFilter` 同一条理由）。
   */
  sessionPodTableScroll: (
    cluster: string, namespace: string,
    status: string, attention: boolean,
    sortKey: string, sortDir: string, pageSize: number,
  ) =>
    `culprit:pod-table-scroll:${cluster}:${namespace}`
    + `:${status}:${attention}:${sortKey}:${sortDir}:${pageSize}`,

  // ─── useCachedFetch keys ───────────────────────────────────────
  // Passed to useCachedFetch; it prefixes them with `cached:` itself. Only
  // list a key here if some code builds it from this registry — an entry
  // nothing reads is a second place to keep in sync for no benefit.
  cacheEventsBadgeFor: (cluster: string, ns: string) =>
    `cache:events-badge:${cluster}:${ns}`,
} as const

export type StorageKey = (typeof STORAGE_KEYS)[keyof typeof STORAGE_KEYS]
