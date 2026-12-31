/**
 * 聚合日志页的「范围声明」—— 发出去的这批行是怎么选出来的。
 *
 * 这一页发给模型的永远是**筛选之后**的行（读者屏幕上是哪几行，发出去就是
 * 哪几行），而这份数据有三个层次的边界，任何一条不说清都会让模型把子集
 * 当成整体（PRODUCT.md 原则 2：不能给模型关于集群的假事实）：
 *
 * 1. **筛选**：`filtered=120/4800` 是筛后剩的行 / 轴上的总行数。不写，模型会
 *    把「只有 error 行」当成「日志只有 error」。
 * 2. **轴上本来就不全**：后来截断（`axis-truncated`）、有些 Pod 读不到
 *    （`unreadable=N`）、超过上限被跳过（`skipped=N`）、没读全（`pods=2/4`）、
 *    只回填了一段窗口（`since=5m`）—— 这些都是「没读」而不是「没有」。
 * 3. **只发尾部**：摘录档位（100/200/500）取的是最后 N 行。模型自己会拿到
 *    prompt 头里的 `# Log lines: N (most recent last)` —— 我们负责把筛选与
 *    缺读说清，不在这里重复计数。
 *
 * 语法沿用 `buildLogScope` 的 token 风格（读者在面板上看到同一句，模型在
 * prompt 头看到同一句）。
 */
import { buildLogScope } from '@/lib/logScope'

export interface AggregatedScopeInput {
  /** 已生效的搜索词（防抖之后）。 */
  search: string
  minSeverity: number
  unknownOnly: boolean
  caseSensitive: boolean
  regexMode: boolean
  /** 已生效的 Pod / 容器芯片选择。 */
  pod: string | null
  container: string | null
  /**
   * 回填的时间窗（发给接口的那个原样 token：5m / 1h / ISO）；`null` = 不限。
   *
   * 窗口决定的是**这一批行从哪里回来**（服务端每个 Pod 各自切过）—— 不说，
   * 模型会把「最近 5 分钟只有 2 行」当成「工作负载一直只有 2 行」。
   */
  since: string | null
  /**
   * 时间窗的上界（发给接口的那个原样 token：ISO 或短格式）；`null` = 读到最新。
   *
   * `since` 只说了「从哪一刻起」，没有它，模型会把「到 10:00 为止的 12 行」
   * 当成「工作负载到此刻就只有 12 行」。
   */
  until: string | null
  /** 屏幕上筛后剩几行。 */
  shown: number
  /** 轴上总行数（截断**前**的 `data.total`）。 */
  total: number
  /** 轴自己就被后端截断了（只取回了最近 MAX_LINES 行）。 */
  truncated: boolean
  unreadable: number
  skipped: number
  podsRead: number
  podsTotal: number
  /**
   * 这些行是**上一个实例**（崩溃前那一轮）的输出 —— `kubectl logs --previous`。
   *
   * 不说，模型会把死掉的进程的输出当成现在的状态（「服务现在连不上」），
   * 而真相是它上一轮崩了、现在已经重启在跑。Pod 详情页早就有这个 token
   * （`instance=previous`），聚合页此前漏了。
   */
  previousInstance?: boolean
}

/** `AIAnalyzeIn.scope` 的上限（max_length=500）。超了后端 422。 */
const MAX_SCOPE_LEN = 500
/** 搜索词最多写多少个字符 —— 长正则会把整个范围预算吃光，把缺读那些事实挤掉。 */
const MAX_SEARCH_LEN = 200

/** 与 `logScope.quoteToken` 同一种加引号规则（那份没导出）。 */
function quote(v: string): string {
  return /[\s"]/.test(v) ? `"${v.replace(/"/g, '\\"')}"` : v
}

export function buildAggregatedScope(s: AggregatedScopeInput): string {
  const tokens: string[] = []

  // 先是「手上这份数据有多完整」—— 这些事实排在前面，后面万一要截断，
  // 丢的是搜索词而不是「3 个 Pod 读不到」。
  tokens.push(`filtered=${s.shown}/${s.total}`)
  if (s.podsRead < s.podsTotal) tokens.push(`pods=${s.podsRead}/${s.podsTotal}`)
  if (s.truncated) tokens.push('axis-truncated')
  if (s.unreadable > 0) tokens.push(`unreadable=${s.unreadable}`)
  if (s.skipped > 0) tokens.push(`skipped=${s.skipped}`)
  // 窗口紧跟着「有多完整」那组：它决定的是**有多少日志回来了**（服务端截的），
  // 与缺读同一层，所以截尾时不能先丢它。
  if (s.since) tokens.push(`since=${quote(s.since)}`)
  if (s.until) tokens.push(`until=${quote(s.until)}`)
  // 与窗口同层（「这一批行说的是哪一段」），截尾时不能先丢 —— 丢了它，
  // 模型会把死进程的输出当成现在的状态。token 与 Pod 详情页同一写法。
  if (s.previousInstance) tokens.push('instance=previous')

  // Pod / 容器芯片排在搜索词之前：这两个筛选从行上读不出来（行的前缀只说是
  // 哪个副本，不说读者为什么只看这几行），而搜索词往往已经被 `filtered=`
  // 与 `search=` 自己限定，又最长（密码引号转义后还会翻倍）—— 截尾时
  // 先丢的应该是它的尾巴，不是 `pod=` / `container=`。
  if (s.pod) tokens.push(`pod=${quote(s.pod)}`)
  if (s.container) tokens.push(`container=${quote(s.container)}`)

  // 级别 / trace / 搜索词：与日志面板同一套语法（一份实现）。容器单独走
  // 芯片，所以这里给 null，免得同一个维度写成两个 token。
  const capped = s.search.length > MAX_SEARCH_LEN
    ? `${s.search.slice(0, MAX_SEARCH_LEN)}…`
    : s.search
  const searchPart = buildLogScope({
    search: capped,
    minSeverity: s.minSeverity,
    unknownOnly: s.unknownOnly,
    container: null,
  })
  if (searchPart) tokens.push(searchPart)
  if (s.regexMode && s.search) tokens.push('regex')
  if (s.caseSensitive && s.search) tokens.push('case-sensitive')

  const text = tokens.join(' ')
  // 兜底：加引号转义之后仍可能超长（搜索词里全是引号）。切尾并注明截断 ——
  // 一个 422 会让读者点了「分析」得到一句 HTTP 422，比少几个字符糟得多。
  if (text.length > MAX_SCOPE_LEN) {
    return `${text.slice(0, MAX_SCOPE_LEN - 1)}…`
  }
  return text
}
