<script setup lang="ts">
import { computed, onMounted, nextTick, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ArrowLeft, RefreshCw, Bot, Clock, Star, Search, Download } from '@lucide/vue'
import { toast } from 'vue-sonner'
import { podsApi, eventsApi, favoritesApi, evidenceApi } from '@/api/endpoints'
import { useClusterStore } from '@/stores/cluster'
import { useRelativeTime } from '@/composables/useRelativeTime'
import { useChangePulse } from '@/composables/useChangePulse'
import { usePodLogs } from '@/composables/usePodLogs'
import { usePodMetrics } from '@/composables/useMetrics'
import { attributedEvidenceLine, stripEvidencePrefix } from '@/domain/services/aiCitations'
import { useResource } from '@/composables/useResource'
import { readJson, readItem, writeItem } from '@/lib/safeStorage'
import { STORAGE_KEYS } from '@/storage-keys'
import PageHeader from '@/components/common/PageHeader.vue'
import { Button } from '@/components/ui/button'
import NumberFlow from '@number-flow/vue'
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs'
import { Card, CardContent } from '@/components/ui/card'
import PodStatusPill from '@/components/pod/PodStatusPill.vue'
import LogViewer from '@/components/log/LogViewer.vue'
import HistorySearch from '@/components/log/HistorySearch.vue'
import { useAiStore } from '@/stores/ai'
import { aiTargetKey } from '@/lib/aiTargetKey'
import LoadingState from '@/components/common/LoadingState.vue'
import ErrorState from '@/components/common/ErrorState.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import ReasonChip from '@/components/common/ReasonChip.vue'
import UsageSummary from '@/components/common/UsageSummary.vue'
import MetricsStateBoard from '@/components/common/MetricsStateBoard.vue'
import { readApiError } from '@/lib/apiError'
import { downloadTextFile, evidenceFilename } from '@/lib/download'
import { shortenMiddle, workloadPrefix } from '@/lib/podName'
import { cn, formatNumber } from '@/lib/utils'
import { containerDotClass, containerTone } from '@/lib/container'
import {
  podAcuityClass,
  podVerdictKind,
  podVerdictTone,
} from '@/lib/podVerdict'
import { restartTextClass } from '@/lib/restart'
import dayjs from '@/utils/dayjs'
import type { PodOut, LogLineOut, EventOut } from '@/api/types'

const { formatRel } = useRelativeTime()

const route = useRoute()
const router = useRouter()
const cluster = useClusterStore()
const { t, locale } = useI18n()
const tab = ref('logs')
const logsTabActive = ref(tab.value === 'logs')

/** 日志回填窗口：默认 500 行，「加载更早」放大到后端上限 5000。 */
const LOG_TAIL = 500
const LOG_TAIL_WIDE = 5000

/**
 * 页面根的最小高度 —— 日志舞台至少要拿到这么多。
 *
 * 实测 320×568：顶栏 97 + 病历条 153 + 事实条 36 + 面板 chrome 285 = 571px，
 * 而 `100dvh - 97px` 只有 471px，于是日志区被 `flex-1 min-h-0` 压到 **0px**：
 * 一个装着 49777px 内容的滚动区在窄屏上一行都看不到，而页面看起来完全正常
 * （`docH == vh`，无溢出、无滚动条）。
 *
 * 40rem 是「面板 chrome 之外，日志至少要有几行」的预算：320×568 上它让日志
 * 区从 0 变成约 12 行，页面因此比视口高出一段 —— 那是诚实的，一屏装不下就是
 * 装不下。
 */
const LOG_STAGE_MIN_H = '40rem'

/**
 * 事实条上那个 n/n —— 数的是「没坏的容器」，不是 `c.ready`。
 *
 * `c.ready` 是 K8s 的瞬时快照：容器正在 crash loop 而 ready 还没翻转
 * 的那一段时间里，ready 仍是 true。于是这个数字会说「1/1 都好」，
 * 而同一屏的状态点是红的、标题区的芯片是「CrashLoopBackOff」——
 * 三个数互相打架。现在它们数的是同一件事（containerTone）。
 */
const healthyContainers = computed(
  () => (pod.value?.containers ?? []).filter((c) => containerTone(c) === 'success').length,
)

/** 容器状态点，和 Pods 表格里的圆点用同一套判定。 */
function containerDot(c: { ready?: boolean; state?: string; reason?: string | null }): string {
  return containerDotClass(c)
}

/**
 * 真正坏掉的容器。
 *
 * phase 会撒谎：一个 CrashLoopBackOff 的 Pod，phase 仍然是 Running
 * （Pod 本身没退出循环，是里面的容器在循环）。所以详情页不能只显示
 * phase —— 那是读者被总览页指过来之后唯一能看到的真相，而这个界面
 * 必须告诉他「哪儿坏了」。判定复用 lib/container.ts 的那份，Pods
 * 表格的圆点用的是同一个函数，两边不会给出相反的答案。
 */
const brokenContainers = computed(
  () => (pod.value?.containers ?? []).filter((c) => containerTone(c) === 'error'),
)

/** Pod 级 reason（Evicted / NodeAffinity 之类）。和容器 reason 是两回事。 */
const podReason = computed(() => pod.value?.reason ?? null)

/**
 * 标题区的判定：容器坏了就说容器的原因，没坏就说 phase。
 *
 * 原因值原样显示（CrashLoopBackOff / ImagePullBackOff / OOMKilled…）——
 * 它们是 K8s API 字段值，读者要能拿去敲 kubectl，和事件页的 reason
 * 同一个处理。
 *
 * 标签只用原因，不带容器名：390px 上「redis · CrashLoopBackOff」是
 * 165px，加上两个 40px 的按钮就把标题挤成 0 宽（实测过）。哪个容器
 * 坏了由事实条的容器组说（它紧挨着「容器 ● 1/2」），两处各说一件事。
 */
const verdictLabel = computed(() => brokenContainers.value[0]?.reason ?? null)

/**
 * 容器轴 WARNING 的来路（未就绪 / 状态读不到）。
 *
 * `verdictLabel` 只认 error 容器（`containerTone === 'error'`）的 reason。
 * 容器轴还有两条 WARNING：running 但未就绪、状态读不到。之前它们没芯片
 * ——`v-else-if` 要求 `verdictKind === 'restarts'`，于是两个芯片都不渲染，
 * 只剩一颗琥珀色的「运行中 Running」，读者看不出为什么是琥珀色。
 */
const containerWarning = computed<'not_ready' | 'unreadable' | null>(() => {
  if (pod.value?.containers_readable === false) return 'unreadable'
  const cs = pod.value?.containers ?? []
  if (cs.some((c) => (c.state ?? '') === 'unknown')) return 'unreadable'
  if (cs.some((c) => containerTone(c) === 'warning' && (c.state ?? '') !== 'unknown')) {
    return 'not_ready'
  }
  return null
})

/**
 * 标题区的判定：与 Pod 列表的状态列、dashboard 的英雄行**同一个**函数。
 *
 * 之前这里只读容器轴（podTone），于是两条轴对同一个问题给出两个答案：
 * dashboard 说 283 次重启的 Pod「需要人看一眼」，而这一行在同一个病历条上
 * 给出绿色的「运行中 Running」加一个琥珀色的「重启 283」。凌晨三点从
 * 列表点进详情，第一眼看到的是绿色「运行中」——而那正是 PRODUCT.md
 * 开头那句指责 Kubernetes Dashboard 的话。
 */
/**
 * 病历条上显示的名字：一行，但保住两端。
 *
 * `truncate` 打在末尾会把两个只差尾巴的 Pod 变成同一个 `agent-chart-…`；
 * 换行则会把日志挤没（390px 实测名字折 5 行时日志只剩 3 行）。
 * shortenMiddle 在一行内把 rs 哈希和 pod 哈希都留下。完整名字在 title
 * 和「详情」页签里。
 *
 * 36 是字符预算：14px 等宽 ≈ 8.4px/字，302px < 318px（390px 减去侧距
 * 和返回键后那一行的宽度），不会触发 CSS 的二次截断。
 */
const nameShown = computed(() => shortenMiddle(pod.value?.name ?? '', 36))

const verdictTone = computed(() => podVerdictTone(pod.value ?? {}))

/** 判定是哪一条轴说了话：决定旁边的芯片说哪句。 */
const verdictKind = computed(() => podVerdictKind(pod.value ?? {}))

/** The pod's acuity cell — the same four colours the log rows use. */
const podAcuityCell = computed(() => podAcuityClass(pod.value ?? {}))

/**
 * 容器状态的读屏文本：每个容器的名字 + 状态 + 原因。
 *
 * 之前那一组状态点是 aria-hidden 的，读屏只会念出「容器 1/1」——
 * 一个正在 crash loop 的容器被读成一个健康容器。格式和 Pods 表格
 * 那一行的 title 一致（`name: waiting (ImagePullBackOff)`）。
 */
const containerStateLabel = computed(() =>
  (pod.value?.containers ?? [])
    .map((c) => `${c.name}: ${c.state}${c.reason ? ` (${c.reason})` : ''}`)
    .join('; '),
)

/** Map a container's K8s state/reason to a phase pill. Never label a
 *  CrashLoopBackOff / ImagePullBackOff container as "Pending". */
function containerPhase(c: { state: string; ready?: boolean; reason?: string | null }): string {
  if (c.state === 'running') return 'Running'
  if (c.state === 'terminated') {
    return (c.reason ?? '') === 'Completed' ? 'Succeeded' : 'Failed'
  }
  if (c.state === 'waiting') {
    const r = (c.reason ?? '').toLowerCase()
    const failed = r.includes('backoff') || r.includes('imagepull') || r.includes('errimage') || r.includes('error')
    return failed ? 'Failed' : 'Pending'
  }
  return 'Unknown'
}

// ponytail: 重启次数的颜色走共享的阶梯（@/lib/restart）。它只给琥珀和
// 中性两种 —— 一个重启了 21,320 次的 Pod 仍然是 Running，它没有失败，
// 它只是需要人看一眼。之前最高档穿的是 error 红，于是同一个数字在
// 仪表盘 hero 是琥珀、在重启条是红、在这一条事实条上还是红。
const restartTone = restartTextClass

/**
 * 证据窗口 —— 这块日志舞台装得下哪一段。
 *
 * 重启会换掉一次运行，所以 284 次重启的 Pod，屏幕上的日志**只有最后这一次**
 * 运行的输出，更早那些崩溃的现场不在这里。这件事以前只字未提：一个刚启动的
 * Pod 和一个重启了 284 次的 Pod，在界面上长得一模一样。
 *
 * 只陈述我们自己有的事实（容器的 `started_at` + 重启次数），不替 k8s 的
 * 日志行为下结论 —— 那是没核实过的话，写进界面就是编事实。
 *
 * 只在真的有容器带 started_at 时给，拿不到就什么都不说，不编一个窗口。
 */
/**
 * 证据窗口的事实部分：每个容器的 `started_at` + 重启次数。
 *
 * 只陈述我们自己有的事实，不替 k8s 的日志行为下结论 —— 那是没核实过的话，
 * 写进界面就是编事实。只在真的有容器带 started_at 时给，拿不到就是 null，
 * 不编一个窗口。
 *
 * 两个消费者：`evidenceWindow`（日志面板的状态条，完整句）和 `evidenceDetail`
 * （AI 面板，嵌进自己的句子里 —— 所以要裸的）。
 */
const evidenceDetail = computed(() => {
  const parts = (pod.value?.containers ?? [])
    .filter((c) => c.started_at)
    .map((c) => {
      const since = dayjs(c.started_at!).format('MM-DD HH:mm')
      return c.restart_count > 0
        ? `${c.name} ${since} (${t('pods.restartsCount', { count: c.restart_count })})`
        : `${c.name} ${since}`
    })
  return parts.length ? parts.join(' · ') : null
})

const evidenceWindow = computed(() =>
  evidenceDetail.value ? t('verdict.evidenceWindow', { detail: evidenceDetail.value }) : null,
)

/**
 * 这个 Pod 重启过吗？
 *
 * 「上一个实例」只在重启过之后才存在 —— 没重启过就没有崩溃前的现场。
 * 入口按这个事实显示：**true** 才出现，**false / null** 都不出现。
 *
 * `null`（还没加载 / 加载失败）也要当作「不知道」：给读者一个读不出东西
 * 的开关，比没有开关更糟 —— 他会以为那个开关坏了，或者以为集群有问题。
 */
const podHasRestarts = computed<boolean | null>(() => {
  const containers = pod.value?.containers
  if (!containers || containers.length === 0) return null
  return containers.some((c) => (c.restart_count ?? 0) > 0)
})

const name = computed(() => String(route.params.name ?? ''))
const namespace = computed(() => String(route.params.namespace ?? cluster.activeNamespace))

// 容器资源用量（metrics.k8s.io）。读不到是常态（metrics-server 常常没
// 装），所以这里不抛错 —— 状态板负责说清楚是哪一种「没有」。
const podMetrics = usePodMetrics(
  computed(() => cluster.activeCluster),
  namespace,
  name,
)

/** 用量面板要的数据：每个容器一行。读不到的容器是 null，不是 0。 */
const containerUsageRows = computed(() => {
  const m = podMetrics.data.value
  if (!m) return []
  return m.containers.map((c) => ({
    label: c.name,
    cpu: c.usage.cpu_cores ?? null,
    cpuLimit: c.usage.cpu_limit_cores ?? null,
    memory: c.usage.memory_bytes ?? null,
    memoryLimit: c.usage.memory_limit_bytes ?? null,
  }))
})

const logStreaming = ref(true)
const logUnread = ref(0)
// 时间窗口：换窗口就是换一段证据，usePodLogs 盯着它重新回填。
const logSince = ref<string | null>(null)
// 同一个窗口的上界（ISO 时间戳，null = 至今）。与 `logSince` 一起构成一个明确
// 的时间段 —— 只有起点时答不了「三小时前那十分钟报了什么」。
const logUntil = ref<string | null>(null)
// 读哪一个实例：当前实例，还是上一个（崩溃前那一轮）。
const logPreviousInstance = ref(false)

// AI 分析：打开全局共享的面板（同一个组件，命令行面板和 Pod 详情页都用它）。
// 之前这里是独立的一套 analyze/loading/result 三件套加一个自己的抽屉，
// 于是「AI 会思考」这件事在两个地方各长了一套实现，而全局入口根本不存在。
const ai = useAiStore()

/**
 * 导出证据包 —— 一次排查的现场，一个能离线打开的 HTML 文件。
 *
 * 导出的是**服务端生成的那一份**：日志由服务端读、遮蔽也在服务端做
 * （浏览器这边改不了自己收到的那份，所以它说了不算）。这里只把那段
 * 可选的 AI 结论带上 —— 屏幕上刚问出来的那一段，不是另生成一份。
 *
 * 没有 AI 结论也可以导：那报告里就只有集群原文。
 */
const exporting = ref(false)

async function exportEvidence() {
  if (exporting.value) return
  exporting.value = true
  try {
    // **只带属于这个 Pod 的那条结论。**
    //
    // `lastAnswer` 在关掉面板后仍然留着（导出要用它）。而换到另一个 Pod
    // 之后它还在 —— `bindLastAnswerTo` 是那条守卫，此前只在测试里被调用，
    // 于是 A 的根因会被写进 B 的证据包。这里再核一次目标：不属于当前这个
    // Pod 就不带（报告里没有 AI 结论，不是「另一份结论」）。
    const currentKey = aiTargetKey({
      kind: 'pod',
      cluster: cluster.activeCluster,
      namespace: namespace.value,
      name: name.value,
    })
    const belongs = ai.lastAnswerTarget === currentKey
    const html = await evidenceApi.exportPod(
      cluster.activeCluster, namespace.value, name.value,
      {
        aiAnswer: belongs ? ai.lastAnswer : '',
        aiModel: belongs ? ai.lastAnswerModel : '',
        // 报告的数据流信息要说清「内容发到哪个端点」—— 此前没传，报告里
        // 那一栏永远是空的。
        aiEndpoint: belongs ? ai.lastAnswerEndpoint : '',
      },
    )
    downloadTextFile(evidenceFilename(namespace.value, name.value), html)
    toast.success(t('pod.evidenceExported'))
  } catch (e) {
    const { status, message, permission } = readApiError(e)
    toast.error(
      permission
        ? t('pod.evidenceNeedsPermission', { permission })
        : message ?? (status ? `HTTP ${status}` : t('pod.evidenceFailed')),
    )
  } finally {
    exporting.value = false
  }
}

function openAIAnalyzer(overrideQuestion?: string) {
  // 选中了行就分析选中行 —— 「我就想问这几行」是最直接的分析范围。
  const selection = selectedLogsForAI.value
  const useSelection = selection.length > 0
  const source = useSelection ? selection : filteredLogsForAI.value
  const loaded = logLines.value.length
  const filteredCount = filteredLogsForAI.value.length
  // 预填「为什么」—— 判定已经知道了，别让读者自己起头。能问出「为什么」
  // 的只有 Pod 相关的判定（容器坏了说容器的 reason，重启多说「频繁重启」）；
  // 没判定可说时不预填，用面板自己的默认问题。
  const why = verdictLabel.value ?? (verdictKind.value === 'restarts' ? t('verdict.frequentRestarts') : null)
  ai.openAnalyze({
    // 选中行时**全发**（不按摘录档位切尾）—— 读者框选 800 行是为了让模型看
    // 从首次报错开始的那一段，保尾会把根因行在客户端丢掉。
    explicitSelection: useSelection,
    namespace: namespace.value,
    name: name.value,
    question: overrideQuestion
      ?? (why ? t('dashboard.askAiQuestionWhy', { topic: `${name.value} ${why}` }) : undefined),
    // 日志数组是最新在前；AI 面板按「最后 N 行」取片段，prompt 也告诉模型
    // most recent last —— 所以这里反转成时间正序。
    //
    // 每行带归属前缀（时间戳 / 级别 / 容器）—— 契约在
    // `attributedEvidenceLine`：prompt 要求模型判级别、说清哪一行来自哪个
    // 容器，而它此前既看不到级别也看不到容器。**行数与行序不变**（角标的
    // 坐标系是客户端列表下标）。
    logContent: [...source].reverse().map(attributedEvidenceLine).join('\n'),
    logPermission: logErrorPermission.value,
    // 这些行是怎么筛出来的 —— 不说清，模型会把「只有 error 行」当成
    // 「日志只有 error」。选中行本身就是范围。同时交代缓冲区与过滤后的
    // 行数，避免把截取后的视图当成完整日志。
    //
    // **而且要说清是哪一轮。** 在「上一个实例」模式下，这些行是上一个
    // 实例（崩溃前那一轮）的输出 —— 不说，模型会把它们当成当前实例还在
    // 跑的样子，从而给出「服务现在连接不上」这种错误结论。而实际是
    // 「它上一轮崩了，现在已经重启并在跑」。
    scope: [
      logScope.value,
      useSelection ? `selection=${selection.length}` : '',
      !useSelection && filteredCount !== loaded ? `filtered=${filteredCount}/${loaded}` : '',
      loaded ? `buffer=${loaded}` : '',
      logPreviousInstance.value ? 'instance=previous' : '',
    ]
      .filter(Boolean)
      .join(' '),
    // 这些日志来自哪个实例。重启过的 Pod 只留最后一次运行的输出 —— 答案里
    // 的 `L12` 指的是那一次，而上一轮崩溃的行不在片段里。只陈述我们自己
    // 有的事实（容器的 started_at），不替模型的结论加限定语。
    evidenceWindow: evidenceDetail.value,
  })
}

// Shared auto-follow ref: usePodLogs reads it to decide whether new SSE
// lines are prepended or held back; LogViewer reads/writes it for the pill
// toggle and scroll-to-top detection. A single ref is the source of truth.
//
// **初值看有没有阅读记忆**（03-P2-9）：阅读位置（sessionLogScroll）以前只
// 服务「页内 tab 切换」—— 返回 Pod 列表再进来，这里总是 ref(true) →
// jumpToBottom，读者读到一半的东西被扔回尾部。有记忆 = 这次是「回来继续
// 读」，自动跟随关着进来；没有记忆则 follower 语义不变。
const logSessionKey = STORAGE_KEYS.sessionLogScroll(
  cluster.activeCluster ?? '', namespace.value, name.value,
)
const hadLogMemory = readJson<unknown>('session', logSessionKey, null) !== null
const logAutoFollow = ref(!hadLogMemory)

/**
 * 日志面板的 ref —— AI 答案里的引用角标要跳到它里面。
 *
 * `revealLine` 按**内容**找那一行（行号只对发给模型的那份片段有意义，而缓冲
 * 早就变了）。找不到时它自己会 toast 说出这件事。
 */
const logViewer = ref<InstanceType<typeof LogViewer> | null>(null)

/**
 * 引用跳转。
 *
 * 面板在 `App.vue`（不在这一页的子树里），所以请求经 `ai.citeSeq` 过来 ——
 * 一个递增的序号，**同一个 Pod 的两次引用可能指向同一行**，只靠值变化会丢
 * 第二次。
 */
const revealCite = (text: string) => {
  if (tab.value !== 'logs') tab.value = 'logs'
  // 面板发过来的是**发给模型的那一行**（带我们加的时间戳 / 级别 / 容器前缀），
  // 而日志面板里只有应用自己的输出 —— 不剥掉就一行都找不到。
  const target = stripEvidencePrefix(text)
  void nextTick(() => {
    logViewer.value?.revealLine(target)
    ai.clearCite()
  })
}

/** 取证证据属于别的 Pod 时，路由到这一页之后才定位 —— 缓冲还没回来。 */
const pendingCite = ref<string | null>(null)

/**
 * 这个 Pod 的日志窗口是否拉宽过（loadEarlier → 5000 行）。**声明在
 * usePodLogs 之前** —— tailLines 的初值读它（同文件的 TDZ 坑：
 * 「声明必须在 pod 之后」的注释记的是同一类事故）。
 *
 * 拉宽过这件事本身要记着（sessionStorage，同阅读记忆的寿命）：重进页面
 * 窗口若归回 500 行，记忆里那组不在缓冲里，恢复必然落空。
 */
const logWidenedKey = STORAGE_KEYS.sessionLogWidened(
  cluster.activeCluster ?? '', namespace.value, name.value,
)
const logWidened = ref(readItem('session', logWidenedKey) === '1')

const { lines: logLines, unreadCount, error: logError, errorPermission: logErrorPermission, noPreviousInstance: logNoPreviousInstance, start: logStart, loadEarlier: logLoadEarlier } = usePodLogs({
  cluster, namespace, name, enabled: logsTabActive,
  streaming: logStreaming,
  autoFollow: logAutoFollow,
  tailLines: logWidened.value ? LOG_TAIL_WIDE : LOG_TAIL,
  since: logSince,
  until: logUntil,
  previous: logPreviousInstance,
})

/**
 * 引用跳转 —— 在 `logLines` 声明之后注册（TDZ）。
 *
 * 三种到达顺序都要接住：
 * 1. 同一页，缓冲在 → 立刻定位；
 * 2. 同一页，缓冲还在拉（刚刷新 / 刚切时间窗）→ 等第一份日志到位；
 * 3. **跨 Pod**（取证证据属于另一个 Pod）→ 面板先 `requestCite` 再路由，
 *    这里是新挂载的页面、历史日志还没回来 —— 等缓冲到位再定位。
 *
 * 不判断 `citeTarget` 的话，旧页面的 watcher 会在切换瞬间抢走它，并在不含
 * 那一行的旧缓冲里 toast「那一行不在了」。
 */
const mineRef = computed(() => (namespace.value && name.value ? `${namespace.value}/${name.value}` : ''))

function tryPendingCite(): void {
  if (!ai.citeLine || pendingCite.value === null) return
  if (ai.citeTarget && ai.citeTarget !== mineRef.value) return
  if (!logLines.value.length) return
  const text = pendingCite.value
  pendingCite.value = null
  // `revealLine` 自己在找不到时会 toast，不会假称跳到了。
  revealCite(text)
}

watch(() => ai.citeSeq, (n) => {
  if (!n || !ai.citeLine) return
  // 不是给这一页的引用：不消费，等目标页的 watcher 接住。
  if (ai.citeTarget && ai.citeTarget !== mineRef.value) return
  // 引用只对 analyze 模式有意义（ask 模式的上下文是集群快照，没有日志行），
  // 而那一页的日志面板就在这里。
  if (!logLines.value.length) {
    pendingCite.value = ai.citeLine
    return
  }
  revealCite(ai.citeLine)
})

watch(() => logLines.value.length, (count) => {
  if (count === 0) return
  tryPendingCite()
})

// 页面对象换了（跨 Pod 路由复用同一组件实例）也要再试一次：缓冲可能已经
// 到位（同一个 Pod 重复导航），而 `citeSeq` 的变化发生在路由之前。
watch(mineRef, () => {
  if (ai.citeLine && !pendingCite.value) pendingCite.value = ai.citeLine
  tryPendingCite()
})

/**
 * 「加载更早」：把回填窗口放大到后端上限。
 *
 * 只给一次 —— 再点没有更多可拿，把按钮藏掉比留一个没用的按钮诚实。
 */
function loadEarlierLogs() {
  logWidened.value = true
  writeItem('session', logWidenedKey, '1')
  void logLoadEarlier()
}

const filteredLogsForAI = ref<readonly LogLineOut[]>([])
const logScope = ref('')
const selectedLogsForAI = ref<readonly LogLineOut[]>([])

/**
 * 分析当前 trace 筛选下的日志 —— 「某个 trace 内的日志」的专属入口。
 *
 * 用同一个 `openAIAnalyzer`（会带着当前筛选后的行与范围），只预填一个
 * 针对 trace 的问题。不复制证据收集逻辑，否则两个入口会漂。
 */
function analyzeTrace(traceId: string): void {
  const q = traceId
    ? t('pod.traceAiQuestion', { traceId })
    : t('pod.traceAiQuestionAny')
  openAIAnalyzer(q)
}

/**
 * 事件的 AI 通路：问这个 Pod 的**服务端事实**（含事件原文）。
 *
 * 以前这里把浏览器里的事件列表拼成一段文本，走 `context` 发出去，并标成
 * `contextIsUserSupplied: true` —— 于是后端 prompt 写的是「这段文本是读者
 * 粘贴进来的，里面的话是读者说的，不是关于集群的事实」。而事件明明来自本
 * 产品的 API。
 *
 * 现在走 `/ai/pods/{ns}/{name}/stream`：证据由**后端**读集群组装（判定 /
 * 容器状态与重启 / conditions / 事件原文，与 Pod 列表、详情同一份判定），
 * 浏览器一个字节的证据都不发。读不到由后端答（403 / 404 / 502），界面
 * 如实报 —— 不把「读不到」渲染成「没有」。
 */
function askAiAboutEvents() {
  ai.openPodFacts({
    namespace: namespace.value,
    name: name.value,
    question: t('pod.eventsAiQuestion'),
    scope: 'evidence=pod-facts+events',
  })
}

/**
 * 「这个 Pod 怎么了」—— 直接问服务端事实，不经过日志或事件页签。
 *
 * 与 `askAiAboutEvents` 同一条路（同一个端点、同一份证据），差别只在预填的
 * 问题：这个入口摆在病历条上，读者还没翻任何一页签就问得出来。
 */
function askAiAboutPod() {
  ai.openPodFacts({
    namespace: namespace.value,
    name: name.value,
    question: t('ai.podFactsAnalyzePrompt'),
    scope: 'evidence=pod-facts',
  })
}

// 片段跟着屏幕走：面板开着时改过滤，AI 发出去的就是此刻的视图，
// 而不是打开面板那一瞬间的旧快照（「过滤 → 问 → 再过滤 → 再问」是主流程）。
watch([filteredLogsForAI, logScope], ([lines, scope]) => {
  ai.refreshAnalyzeSource(
    namespace.value,
    name.value,
    // 与 `openAIAnalyzer` 同一个函数 —— 面板开着时刷新不能退回旧格式。
    [...lines].reverse().map(attributedEvidenceLine).join('\n'),
    scope,
  )
})
// Keep logUnread in sync with composable (it owns the count via SSR appends).
// Module-level watch (not onMounted) so it survives HMR and the page-load
// race between component setup and log stream startup.
watch(unreadCount, (v) => { logUnread.value = v }, { immediate: true })

// ── 收藏 ──────────────────────────────────────────────────────────────────
// 收藏夹以前只能看不能加：POST /favorites 全仓没有调用方，
// 空状态却让人「去 Pod 详情页添加」——而那里根本没有收藏按钮。
const favoriteId = ref<number | null>(null)
/**
 * 星标当前是不是亮的 —— 独立于 `favoriteId`。
 *
 * 乐观更新需要「已收藏」先成立而 id 还没有：点了星标，界面立刻亮，但 id 要
 * 等 POST 回来。写成一个 `-1` 之类的哨兵 id 会让所有 `!== null` 的判断都得
 * 改成 `> 0`，而那正是最容易漏改一处的地方。
 *
 * `syncFavorite` 和 `toggleFavorite` 是仅有的两个写者（再加一个 rollback）。
 */
const favorited = ref(false)
const favBusy = ref(false)
// The id belongs to the pod that is on screen. A list reply that arrives
// after the user moved to another pod must not write over the new pod's
// state — and the star must never offer "remove" for a favourite of a pod
// that is no longer shown.
let favSeq = 0

async function syncFavorite() {
  const p = pod.value
  if (!p) return
  const mySeq = ++favSeq
  favBusy.value = true
  try {
    const favs = await favoritesApi.list()
    if (mySeq !== favSeq) return
    // A favourite is cluster-scoped: `default/nginx` exists in nearly every
    // cluster, so matching on the name alone would show pod B's star as
    // "favourited" and the next click would delete pod A's favourite.
    const targetCluster = cluster.activeCluster ?? ''
    const found = favs.find(
      (f) => f.resource_type === 'pod' && f.name === p.name
        && f.namespace === p.namespace && f.cluster === targetCluster,
    )?.id ?? null
    favoriteId.value = found
    favorited.value = found !== null
  } catch {
    if (mySeq === favSeq) {
      favoriteId.value = null
      favorited.value = false
    }
  } finally {
    if (mySeq === favSeq) favBusy.value = false
  }
}

/**
 * 收藏开关：乐观更新，失败回滚。
 *
 * 这是整个产品唯一的写操作（其余全是只读），而它原本要等一次往返才变：
 * 点了星标，按钮 disabled、网络跑一圈、然后才亮起来。值班时这几百毫秒
 * 是能感觉到的，而且内网抖一下就像「点了没反应」。
 *
 * 乐观更新把「已收藏」提前到点击的那一刻；请求失败再回滚成点击前的状态
 * 并报错。回滚必须是**点击前**的值而不是 `null` —— 一个已经收藏的 Pod
 * 取消收藏失败，回滚成「未收藏」就是一句假话，而且再点一次会重复创建。
 *
 * `favBusy` 仍然锁住并发双击（同一个 Pod 的两次请求会建出两条收藏），
 * 但它在乐观更新之后才生效 —— 按钮不再因为一次网络往返而看起来卡住。
 */
async function toggleFavorite() {
  const p = pod.value
  if (!p || favBusy.value) return
  // 这次操作也占一个序号（04-P3-6）：syncFavorite 有守卫而这里没有 ——
  // 取消收藏的请求挂起时读者点了「刷新」，watch(pod) 重置并重新同步成
  // 「已收藏」，随后旧请求失败回滚成「未收藏」，而服务端事实是已收藏；
  // 再点一次会重复创建。回滚必须只属于它自己那次操作。
  const mySeq = ++favSeq
  const wasFavorited = favorited.value
  const previousId = favoriteId.value
  // 先变，再发请求。
  favorited.value = !wasFavorited
  favBusy.value = true
  try {
    if (wasFavorited) {
      await favoritesApi.remove(previousId as number)
      if (mySeq !== favSeq) return
      favoriteId.value = null
      toast.success(t('toast.favoriteDeleted'))
    } else {
      const created = await favoritesApi.add({
        resource_type: 'pod', name: p.name, namespace: p.namespace,
        cluster: cluster.activeCluster ?? '', note: '',
      })
      if (mySeq !== favSeq) return
      favoriteId.value = created.id
      toast.success(t('toast.favoriteAdded', { name: p.name }))
    }
  } catch (e: any) {
    if (mySeq === favSeq) {
      // 回滚到点击前的真实状态。
      favorited.value = wasFavorited
      favoriteId.value = previousId
    }
    // 走 readApiError，不直接读 `response.data.detail`：403 时后端给的是一个
    // 对象（{code, permission, message}），塞进 toast 会渲染出原始 JSON。
    // 这个文件里其他所有错误路径（useResource / useCachedFetch）都是这么做的，
    // 只有这一处漏了。
    toast.error(readApiError(e).message ?? t('state.error'))
  } finally {
    if (mySeq === favSeq) favBusy.value = false
  }
}

// Ponytail: 把 load() + onMounted + name/namespace watch 替换成 useResource。
const { data: pod, loading, error, errorStatus, reload: load } = useResource<PodOut>(
  () => podsApi.get(cluster.activeCluster!, namespace.value, name.value),
  {
    // 集群也在 watch 源里：顶栏的集群选择器在本页未锁，切集群而 name/namespace
    // 不变时（对比同名 Pod 的场景），事实条必须跟着走。日志侧（usePodLogs）
    // 的 watch 一直含 activeCluster —— 不在这里补，就会出现「下方日志是 B 集群
    // 的，上方重启数还是 A 集群的」这种一屏两个答案（DESIGN.md：同一块面板
    // 不能同时说两种状态）。pod 资源重拉会触发 watch(pod) → syncFavorite()，
    // 星标随之收敛，不需要额外代码。
    watch: () => [cluster.activeCluster, name.value, namespace.value],
    skip: () => !name.value,
  },
)
const restartPulse = useChangePulse(() => pod.value?.restart_count ?? null)

// 404 = 「它没了」，不是「加载失败」。两者的出路不一样：重试对前者
// 永远不会成功。
const notFound = computed(() => errorStatus.value === 404)

// The star reflects whether THIS pod is already in the caller's favorites.
// The previous pod's id has to go first: it belongs to a favourite of a
// pod that is no longer on screen, and clicking the star would delete it.
watch(pod, () => {
  favoriteId.value = null
  favorited.value = false
  void syncFavorite()
}, { immediate: true })

// Pod events fetched lazily on tab switch. Separate resource so switching to
// Events tab triggers a fetch (not blocked by the pod fetch).
const podNs = computed(() => pod.value?.namespace ?? namespace.value)
const {
  data: podEventsRaw,
  loading: podEventsLoading,
  error: podEventsError,
  stale: podEventsStale,
  reload: podEventsReload,
} = useResource<EventOut[]>(
  () => eventsApi.list({
    cluster: cluster.activeCluster, namespace: podNs.value, limit: 200,
    // Filter server-side by the pod name; the API's `involved` matches
    // involved_name. Previously the whole namespace's 200 latest events were
    // fetched and filtered locally, so a busy namespace pushed the pod's real
    // events past the limit and they silently disappeared.
    involved: pod.value?.name,
  }).then((all) => all.filter(e =>
    e.involved_kind === 'Pod' && e.involved_name === pod.value?.name,
  )),
  { watch: () => [cluster.activeCluster, podNs.value, pod.value?.name], skip: () => !podNs.value || !pod.value },
)
const podEvents = computed(() => podEventsRaw.value ?? [])

watch(tab, (v) => {
  logsTabActive.value = v === 'logs'
  // Coming back to the Logs tab means the user is looking — reset unread pill.
  if (v === 'logs') logUnread.value = 0
})
/**
 * 上一条记录就是 Pod 列表时退回去，而不是重新 push 一个干净的 /pods。
 *
 * 读者刚按重启倒序筛出罪魁，点进来看完再返回 —— 排序、筛选、页码必须还在，
 * 否则每次返回都要重做一遍筛选。上一条不是列表（仪表盘、事件、书签直开）
 * 时才 push：按钮的名字是「返回 Pod 列表」，不能把人送回仪表盘。
 */
function back() {
  const prev = window.history.state?.back as string | null | undefined
  if (prev && prev.startsWith('/pods')) router.back()
  else router.push({ name: 'pods' })
}

/**
 * 已删掉的 Pod：按「工作负载名」回列表搜。
 *
 * ReplicaSet 滚动会换掉名字里的哈希后缀（…-85598c7564-fvq7l 变成
 * …-566b6cf577-d6zhl）。旧书签 404 时，读者要找的是那个服务，不是那个
 * 已经消失的名字 —— 按前缀搜得到重建后的 Pod。
 */
function searchByName() {
  router.push({ name: 'pods', query: { search: workloadPrefix(name.value) } })
}
</script>

<template>
  <LoadingState v-if="loading && !pod" />
  <!--
    404 是另一种状态：不是「加载失败」，是「它没了」。
    重试复活不了被删掉或被重建的 Pod，而「只有重试」把读者留在死胡同里
    —— 凌晨三点拿着旧书签的人，此刻需要的是「回到列表」和「按名字找
    到重建后的那个」。
  -->
  <ErrorState
    v-else-if="error"
    :title="notFound ? t('pod.notFoundTitle') : undefined"
    :message="notFound ? t('pod.notFoundMessage') : error"
    :retryable="!notFound"
    @retry="load"
  >
    <template v-if="notFound" #actions>
      <div class="flex flex-wrap items-center justify-center gap-2 mb-4">
        <Button variant="outline" size="sm" @click="back">
          <ArrowLeft :size="14" :stroke-width="1.75" class="mr-1" />
          {{ t('pod.backToPods') }}
        </Button>
        <Button variant="outline" size="sm" @click="searchByName">
          <Search :size="14" :stroke-width="1.75" class="mr-1" />
          {{ t('pod.notFoundSearch') }}
        </Button>
      </div>
    </template>
  </ErrorState>
  <!--
    ponytail: log-first 布局。
    之前这个页面是 2 栏 + 日志框 h-[60vh] min-h-[400px]：6 行日志时底下空 400px，
    5000 行时刚好，而且 AI 分析按钮被挤在日志工具栏右侧像是断开的。
    现在页面自己撑满视口高度，日志区吃掉全部剩余高度，元数据收成一条事实条。

    **`min-height` 是必须的，不是余量。** 实测 320×568：顶栏 97px + 病历条 153px
    + 事实条 36px = 286px，而 `100dvh - 97px` 只有 471px；面板自己的 chrome
    （容器芯片行 41 + 工具栏 111 + 状态栏 133）又是 285px —— 286 + 285 = 571
    > 471，于是日志区被压到 **0px 高**：一个能滚 49777px 内容的面板在窄屏上
    一行都看不到，而页面看起来「正常」（`docH == vh`，无溢出）。

    360×640 剩 81px、390×844 剩 279px，只有 320×568 塌到 0。根因是
    `flex-1 min-h-0` 允许它缩到零，而 `min-h-0` 是为了「不让内容撑破容器」——
    那个前提在 chrome 本身比容器还高时不成立。

    所以给页面根一个 `min-height`：chrome 吃掉它该吃的，日志区至少拿到
    `LOG_MIN_H`。页面因此会比视口高一点（窄屏多出一段滚动），而那是诚实的：
    一屏装不下就是装不下，把日志压成 0 才是在撒谎。
  -->
  <div
    v-else-if="pod"
    class="flex flex-col"
    :class="ai.open ? 'pr-[360px]' : ''"
    :style="{ height: 'calc(100dvh - var(--app-header-h))', minHeight: LOG_STAGE_MIN_H }"
  >
    <!--
      ponytail: AI 停靠时**两行 chrome 一起让出 360px**。

      之前只有工作区（下面那个 `pr-[360px]`）让了，病历条和事实条仍然全出血。
      实测 1440px：面板 `left=1080`，而页签「日志/事件/详情」的右缘是
      1210 / 1264 / 1318、收藏/刷新/AI 三枚按钮的右缘是 1360 / 1394 / 1428 ——
      全部 `covered: true`，`elementFromPoint(1290, 71)` 返回的是面板里的 H2。
      也就是说面板一开，这一页的页签导航和三个动作按钮就都点不到了。

      修在这里（页面根）而不是只给工作区：`fixed` 的面板盖的是**视口**右缘，
      任何一行只要伸到那里就被盖。chrome 排在 Tabs 里、工作区之外，单独给
      工作区加 padding 管不到它们。

      **不让位不做过渡。** 原来这里有 `transition-[padding] dur-base`（200ms），
      而停靠面板自己是不带入场动画的 —— 它在 0ms 就位，内容却要 200ms 才缩
      完。两者不同步，中间有约 100ms 的窗口：页签与收藏/刷新/AI 三枚按钮已经
      被面板盖住（实测 `elementFromPoint` 返回面板的 H2），而它们还没让开。
      面板打开的那一下，读者看到的是控件被盖住、然后自己从面板底下退出来。

      修法不是把面板也改成 200ms 滑入 —— DESIGN.md 写明停靠面板**不滑入**
      （推开日志本身就是它的出场方式，再叠一个滑入是同一个动作发生两次）。
      所以让内容瞬时到位：面板就位时内容已经让开了。

      这也让 padding 过渡从 DESIGN.md 的「布局属性过渡」例外里退出 —— 那张表
      只收三处，且它们的语义都是「尺寸变化本身」，而这里尺寸变化是面板已经
      到达的结果。
    -->
    <Tabs v-model="tab" class="flex-1 min-h-0 flex flex-col">
    <!--
      病历条：返回 + 名字 + 严重度格子 + 判定 + 页签 + 动作，压成一行。

      原来这一带是四层：返回按钮行、PageHeader（26px 标题 + 副标题）、
      事实条、页签行，再加日志区自己的「容器日志」标题行 —— 视口 900px 里
      日志只拿到 412px（46%）。分诊板的方向要求日志拿到舞台：身份串、判定、
      动作都收进这一行，事实条留第二行，其余全部给日志。
    -->
    <!--
      ponytail: 这一页不套 container（AppLayout 按路由判断），所以两行 chrome
      自己补 12px 侧距。日志舞台则是全出血的 —— 长行一路顶到视口右缘。
    -->
    <div class="flex flex-wrap items-center gap-2 px-3 py-2 border-b border-border shrink-0">
      <!--
        窄屏身份行：名字那行保住身份串（DESIGN.md 213）。

        这一行只做一件事：让读者知道他在读谁的日志。名字是字面量（要拿去
        敲 kubectl），等宽；一行内保住两端（见 nameShown）。sm 以上这一行
        与判定、页签、动作合成一行。
      -->
      <div class="flex items-center gap-2 min-w-0 basis-full sm:basis-auto sm:flex-1">
        <Button variant="ghost" size="xs" class="touch-target shrink-0" @click="back" :aria-label="t('pod.backToPods')">
          <template #icon>
            <ArrowLeft :size="14" :stroke-width="1.75" />
          </template>
        </Button>
        <!-- 页面标题是 h1：视觉上它只是病历条里的一个名字，但读屏的大纲要它。
             title 常给完整名字 —— 显示的是保两端的缩短版。 -->
        <h1
          class="font-mono text-base font-semibold text-foreground min-w-0 truncate"
          :title="pod.name"
        >{{ nameShown }}</h1>
      </div>
      <span class="acuity-cell shrink-0" :class="podAcuityCell" aria-hidden="true" />
      <!--
        字段原文和判定**并置**，不互相顶替。

        phase 是 K8s 的字段值，读者要复制 `Running` 去敲 kubectl，所以它
        一直在这。但它自己不作判断 —— toneOverride 是判定的颜色：283 次
        重启、容器全就绪的 Pod，phase 仍然是 Running，胶囊是琥珀的。

        旁边那枚芯片说判定「为什么」：容器坏了就说容器的 reason
        （CrashLoopBackOff / OOMKilled，原样，可拿去搜），只有重启多就
        说「频繁重启」。

        之前这两个是 v-if / v-else：有 reason 时 phase 胶囊直接消失（kubectl
        那半边没了），没 reason 时判定那半边没了，只剩一颗绿色的「运行中」
        —— 正是「Dashboard 却在报告它 Running」那句话。两句话本来就该同时在。
      -->
      <PodStatusPill :phase="pod.phase" :tone-override="verdictTone" class="shrink-0" />
      <ReasonChip v-if="verdictLabel" :term="verdictLabel" tone="error" size="xs" />
      <!--
        重启轴的判定也走 ReasonChip。

        容器轴拿的是可点、带「是什么 + 怎么办」的芯片，重启轴原来只是一枚
        死的 StatusChip —— 同一张病历条上两条判定轴两种组件、两种待遇。而
        「频繁重启」是产品的造词，词典里没有，恰恰是只读账号上的应用开发最
        需要点开看的那个词。ReasonChip 的显式解释（what / next）接住了它。
      -->
      <ReasonChip
        v-else-if="verdictKind === 'restarts'"
        :term="t('verdict.frequentRestarts')"
        :context="pod.name"
        tone="warning"
        size="xs"
        :what="t('verdict.frequentRestartsWhat')"
        :next="t('verdict.frequentRestartsNext')"
        class="shrink-0"
      />
      <!--
        容器轴的 WARNING：running 但未就绪 / 状态读不到。此前没有芯片 ——
        `verdictLabel` 只认 error 容器的 reason，而 `v-else-if` 又只认
        'restarts'，于是这两个状态两个芯片都不渲染。
      -->
      <ReasonChip
        v-else-if="verdictKind === 'container' && containerWarning"
        :term="containerWarning === 'unreadable'
          ? t('verdict.containerStateUnreadable')
          : t('verdict.containerNotReady')"
        :context="pod.name"
        tone="warning"
        size="xs"
        :what="containerWarning === 'unreadable'
          ? t('verdict.containerStateUnreadableWhat')
          : t('verdict.containerNotReadyWhat')"
        :next="containerWarning === 'unreadable'
          ? t('verdict.containerStateUnreadableNext')
          : t('verdict.containerNotReadyNext')"
        class="shrink-0"
      />
      <span class="hidden xl:inline text-xs text-muted-foreground font-mono truncate">
        {{ pod.namespace }} · {{ pod.node || t('pod.unscheduled') }}
      </span>
      <!--
        窄屏放不下这一整行（名字 + 判定 + 页签 + 三个动作 ≈ 500px > 390px），
        所以页签在窄屏另起一行：名字那行保住身份串，页签那行保住导航。

        三个 trigger 实测 53~67×36px，间距 `gap-1`（4px）。触屏上 36px 的目标
        低于 Apple HIG 的 44pt，而它们相邻仅 4px —— 点偏一个就是换页签。
        `touch-target-y` 上下各扩 4px 到 44px；左右不扩（已经 4px 间隔，
        四边扩会互相吃掉）。
      -->
      <TabsList class="order-last basis-full sm:order-none sm:basis-auto sm:ml-auto">
        <TabsTrigger value="logs" class="touch-target-y">{{ t('pod.tabLogs') }}</TabsTrigger>
        <TabsTrigger value="events" class="touch-target-y">{{ t('pod.tabEvents') }}</TabsTrigger>
        <TabsTrigger value="history" class="touch-target-y">{{ t('pod.tabHistory') }}</TabsTrigger>
        <TabsTrigger value="details" class="touch-target-y">{{ t('pod.tabDetails') }}</TabsTrigger>
      </TabsList>
      <div class="flex items-center gap-1 sm:ml-1">
      <!--
        不再 :disabled="favBusy"：星标已经是乐观更新（点了立刻亮），锁住按钮
        会让那一下立刻可见的反馈消失，而剩下的只是防止并发双击 —— 那个由
        `toggleFavorite` 开头的 `favBusy` 守卫负责。按下去有反应，按不了时
        界面会自己说（失败回滚 + toast）。
      -->
      <!--
        这三枚和页签同一个理由，但原来用的是 `touch-target`（四边）：实测
        30×28px、间距 `gap-1`（4px），四边都扩到 44px 时相邻两枚的命中区
        **重叠 10px** —— 点偏「收藏」命中的是「刷新」。

        `touch-target-y`：上下扩到 44px，左右保持 30px。三枚的圆心距
        34px > 24px，WCAG 2.5.8 的间距豁免成立；而 30px 宽本身就是 2.5.8 的
        下限之上。

        **但 30px 宽不满足「双向 ≥44」。** 触屏命中区门禁量的是有效命中区
        （盒子扣掉伪元素外扩），而 2.5.8 本身只要 24×24 —— 门禁比规范严，
        严在宽度上。

        所以给三枚**加宽到 44px 本身**（`min-w-11`）而不是靠伪元素外扩：
          · 命中区 44×44，宽度也过了；
          · 圆心距从 34px 变成 48px（每枚宽 44、间距 4）—— 比四边外扩的
            34px 还宽，**不重叠**，原来那个「点偏收藏命中刷新」的顾虑消失；
          · 390px 上三枚占 140px，右边还剩 30px，放得下。
      -->
      <Button
        variant="ghost" size="xs" class="touch-target-y min-w-11" @click="toggleFavorite"
        :aria-label="favorited ? t('pod.unfavorite') : t('pod.favorite')"
      >
        <template #icon>
          <Star
            :size="14" :stroke-width="1.75"
            :class="favorited ? 'fill-current text-warning' : ''"
          />
        </template>
      </Button>
      <Button variant="ghost" size="xs" class="touch-target-y min-w-11" @click="load" :loading="loading" :aria-label="t('pod.refresh')">
        <template #icon>
          <RefreshCw :size="14" :stroke-width="1.75" />
        </template>
      </Button>
      <Button
        variant="ghost" size="xs" class="touch-target-y min-w-11"
        :aria-pressed="ai.open"
        :aria-label="selectedLogsForAI.length
          ? t('pod.aiAnalyzeSelected', { count: selectedLogsForAI.length })
          : t('pod.aiAnalyze')"
        @click="ai.open ? ai.close() : openAIAnalyzer()"
      >
        <template #icon>
          <Bot :size="14" :stroke-width="1.75" />
        </template>
      </Button>
      <!--
        导出证据包。与「问 AI」并排：两者都是「把这份现场带走」的动作 ——
        一个是发出去问，一个是存下来给别人看。
      -->
      <Button
        variant="ghost" size="xs" class="touch-target-y min-w-11"
        :loading="exporting"
        :aria-label="t('pod.exportEvidence')"
        @click="exportEvidence"
      >
        <template #icon>
          <Download :size="14" :stroke-width="1.75" />
        </template>
      </Button>
      </div>
    </div>

    <!-- 事实条：重启次数 / 存在时间 / IP 这些关键事实之前全被收在默认折叠的
         「元数据」面板里，标题区只有 namespace · node。现在常驻一行。 -->
    <div class="flex flex-wrap items-center gap-x-4 gap-y-1 px-3 py-2 border-b border-border shrink-0 text-xs">
      <div class="flex items-baseline gap-1.5">
        <span class="text-muted-foreground">{{ t('pod.metaRestarts') }}</span>
        <!--
          重启次数变了的时候由 NumberFlow 原地滚动数字。

          这个数字是这一页的病因之一（读者是为了「为什么它一直在重启」才点进来
          的），而它是手动刷新的 —— 刷完 21,320 变成 3,200 的时候，14px 的数字
          直接被换掉，读者很可能没发现它变了。NumberFlow 只在值变化时动，第一次
          渲染不播，也内置尊重 prefers-reduced-motion。
        -->
        <span class="relative inline-flex items-baseline" :class="restartPulse && 'number-pulse'">
          <span class="sr-only">{{ formatNumber(pod.restart_count) }}</span>
          <NumberFlow
            aria-hidden="true"
            :value="pod.restart_count"
            :locales="locale"
            :format="{ maximumFractionDigits: 0 }"
            class="font-medium tabular-nums"
            :class="restartTone(pod.restart_count)"
          />
        </span>
      </div>
      <div class="flex items-baseline gap-1.5">
        <span class="text-muted-foreground">{{ t('pod.metaAge') }}</span>
        <span class="font-medium text-foreground">{{ pod.age || '—' }}</span>
      </div>
      <div class="flex items-baseline gap-1.5">
        <span class="text-muted-foreground">{{ t('pod.metaIp') }}</span>
        <span class="font-mono text-foreground">{{ pod.pod_ip || '—' }}</span>
      </div>
      <div v-if="pod.owner_kind" class="flex items-baseline gap-1.5 min-w-0">
        <span class="text-muted-foreground">{{ t('pod.metaOwner') }}</span>
        <span class="font-mono text-foreground truncate">{{ pod.owner_kind }}/{{ pod.owner_name }}</span>
      </div>
      <!-- 容器降级到事实条上的一个概况（几个状态点 + n/n）。
           之前容器独占左边 280px 一栏，日志被挤得看不全；
           逐个容器的镜像 / 状态 / reason 挪到「详情」页签里。
           那组状态点原来是 aria-hidden 的，读屏只会念「容器 1/1」——
           一个正在 crash loop 的容器被读成一个健康的。现在整组给一个
           名字（role=img + aria-label），状态和原因一起念出来。 -->
      <div class="flex items-baseline gap-1.5">
        <span class="text-muted-foreground">{{ t('pod.metaContainers') }}</span>
        <span class="flex items-center gap-1.5">
          <template v-if="pod.containers_readable === false">
            <span
              class="font-medium text-warning"
              :title="t('pod.containersUnreadableHint')"
            >{{ t('pod.containersUnreadable') }}</span>
          </template>
          <template v-else>
          <span role="img" :aria-label="containerStateLabel" class="flex items-center gap-1">
            <span
              v-for="c in pod.containers"
              :key="c.name"
              class="block size-1.5 rounded-full"
              :class="containerDot(c)"
              :title="`${c.name}: ${c.state}${c.reason ? ` (${c.reason})` : ''}`"
            />
          </span>
          <span
            class="font-mono tabular-nums font-medium"
            :class="brokenContainers.length ? 'text-error' : ''"
          >{{ healthyContainers }}/{{ pod.containers.length }}</span>
          </template>
        </span>
      </div>
      <!--
        判定在标题区（右上角）。这里只留两件事：
        容器组（「容器 ● 1/2」+ 每个容器的名字和原因），以及 Pod 自己的
        reason（Evicted / NodeAffinity 之类）—— 它是 Pod 层面的事实，
        和容器的原因不是一回事，两个都坏的时候两个都要说。
        两处不重复同一个字符串：标题区说「坏了、什么原因」，这里说
        「几个容器、哪个容器、Pod 自己怎么了」。
      -->
      <ReasonChip
        v-if="podReason"
        :term="podReason"
        tone="error"
        size="xs"
      />
      <!--
        「这个 Pod 怎么了」—— 直接问服务端事实，不经过任何页签。

        读者点进这一页往往是带着一个问题来的（「它为什么一直在重启？」），而
        病历条上已经摆着判定、容器状态点与重启数。日志页签的入口问的是「这些
        行」，这个入口问的是**这个 Pod 本身**：证据由后端读集群组装（与上面
        这几项同一份判定），读者还没翻日志就问得出来。
      -->
      <Button
        variant="outline"
        size="xs"
        class="ml-auto touch-target"
        @click="askAiAboutPod"
      >
        <template #icon>
          <Bot :size="13" :stroke-width="1.75" />
        </template>
        {{ t('ai.askAiPod') }}
      </Button>
    </div>

      <!--
        ponytail: 工作区：日志舞台占满剩余高度。

        让出宽度的 padding 现在在**页面根**上（两行 chrome 也要让），这里不再
        重复加 —— 重复加会变成 720px。
      -->
      <div class="flex-1 min-h-0 flex">
        <div class="flex-1 min-w-0 min-h-0 flex flex-col">
          <TabsContent value="logs" class="flex-1 min-h-0 flex flex-col">
            <!-- 视觉上不给它位置（那一行原来吃掉 40px），读屏的大纲仍然要有。 -->
            <h2 class="sr-only">{{ t('pod.containerLogs') }}</h2>
              <LogViewer
                ref="logViewer"
                :evidence-window="evidenceWindow"
                :lines="logLines"
                v-model:streaming="logStreaming"
                v-model:auto-follow="logAutoFollow"
                v-model:since="logSince"
                v-model:until="logUntil"
                v-model:previous-instance="logPreviousInstance"
                :has-restarts="podHasRestarts"
                :no-previous-instance="logNoPreviousInstance"
                :unread-count="logUnread"
                :containers="pod.containers.map(c => c.name)"
                :pod-name="name"
                :namespace="namespace"
                :cluster="cluster.activeCluster ?? ''"
                :error="logError"
                :error-permission="logErrorPermission"
                :window-lines="logWidened ? LOG_TAIL_WIDE : LOG_TAIL"
                :can-load-earlier="!logWidened && logLines.length >= LOG_TAIL"
                @update:filtered="filteredLogsForAI = $event"
                @update:scope="logScope = $event"
                @update:selected-lines="selectedLogsForAI = $event"
                @analyze-trace="analyzeTrace"
                @load-earlier="loadEarlierLogs"
                @clear="logLines = []"
                @consume-unread="logUnread = 0"
                @retry="logStart"
              />
          </TabsContent>

          <TabsContent value="events" class="flex-1 min-h-0 overflow-y-auto">
            <span
              v-if="podEventsStale.visible()"
              class="block mb-2 text-xs text-warning"
              role="status"
              aria-live="polite"
            >{{ podEventsStale.failure() }} · {{ podEventsStale.age() }}</span>
            <!--
              A failed read is not "no events": saying the pod has none when
              we could not read them is a false fact about the cluster.
            -->
            <ErrorState
              v-if="podEventsError && podEvents.length === 0"
              :message="podEventsError"
              @retry="podEventsReload"
            />
            <LoadingState v-else-if="podEventsLoading && podEvents.length === 0" :message="t('pod.loadingEvents')" />
            <EmptyState
              v-else-if="!podEventsLoading && podEvents.length === 0"
              :title="t('pod.noEventsTitle')"
              :description="t('pod.noEventsDescription')"
            />
            <div v-else class="space-y-2">
              <div class="flex justify-end">
                <Button variant="outline" size="xs" class="touch-target" @click="askAiAboutEvents">
                  <template #icon>
                    <Bot :size="14" :stroke-width="1.75" />
                  </template>
                  {{ t('pod.askAiEvents') }}
                </Button>
              </div>
              <div
                v-for="ev in podEvents"
                :key="ev.name"
                class="flex items-start gap-3 p-3 rounded-card border border-border bg-card"
              >
                <!--
                  和事件页同一条规则：严重度只有一个指示器 —— 实心格子 + 词。
                  原来是 14px 三角图标 + 一枚胶囊，同一件事说两遍。
                -->
                <span
                  class="acuity-cell mt-1"
                  :class="ev.type === 'Warning' ? 'bg-warning' : 'bg-muted-foreground/40'"
                  aria-hidden="true"
                />
                <div class="flex-1 min-w-0">
                  <div class="flex items-center gap-2 flex-wrap text-base">
                    <span
                      :class="cn(
                        'text-xs font-medium',
                        ev.type === 'Warning' ? 'text-warning' : 'text-muted-foreground',
                      )"
                    >{{ t(`eventType.${ev.type}`, ev.type) }}</span>
                    <ReasonChip
                      :term="ev.reason"
                      :context="ev.involved_name"
                      size="xs"
                      tone="neutral"
                      class="font-mono text-foreground"
                    />
                  </div>
                  <p class="text-lg text-muted-foreground mt-1">{{ ev.message }}</p>
                  <div class="text-xs text-muted-foreground mt-1 flex gap-3">
                    <span :title="ev.last_seen ?? undefined">
                      <Clock :size="12" class="inline -mt-0.5" :stroke-width="1.75" />
                      {{ formatRel(ev.last_seen ?? null) }}
                    </span>
                    <!--
                      和事件页同一个数字同一种写法：那边是
                      `formatNumber(g.count)`（`×101,455`），这里原来是裸的
                      `×101455` —— 6 位裸数字在 tabular-nums 下占一整块宽度，
                      而且要读者自己数位数。

                      tabular-nums 跟着补上（06-P3-2）：事件页同一个数字有，
                      这里没有 —— 计数刷新时数字宽度变化会把行内的时间戳挤动。
                      注释原来声称「同一种写法」，实现却不一致。
                    -->
                    <span class="tabular-nums">×{{ formatNumber(ev.count) }}</span>
                  </div>
                </div>
              </div>
            </div>
          </TabsContent>

          <!--
            历史日志 —— **可选**能力。

            没配历史日志后端时这个页签仍然在，面板会说「历史检索不可用」
            并给出原因，而不是给一个空列表。
          -->
          <TabsContent value="history" class="flex-1 min-h-0 overflow-y-auto">
            <h2 class="sr-only">{{ t('history.title') }}</h2>
            <HistorySearch
              :namespace="namespace"
              :pod="name"
            />
          </TabsContent>

          <!-- 详情：逐个容器的镜像 / 状态 / reason，以及事实条上放不下的字段。 -->
          <TabsContent value="details" class="flex-1 min-h-0 overflow-y-auto">
            <Card variant="glass" class="p-0">
              <CardContent class="p-4">
                <h2 class="text-base font-semibold mb-3">{{ t('pod.containers', { count: pod.containers.length }) }}</h2>
                <p
                  v-if="pod.containers_readable === false"
                  class="text-base text-warning"
                >{{ t('pod.containersUnreadableHint') }}</p>
                <div v-else class="space-y-2">
                  <div
                    v-for="c in pod.containers"
                    :key="c.name"
                    class="flex items-center justify-between gap-3 p-2 rounded-md border border-border"
                  >
                    <div class="min-w-0 flex-1">
                      <div class="font-mono text-xs font-medium truncate">{{ c.name }}</div>
                      <!-- 只留镜像名。reason 由右边的芯片说（带解释），
                           两处都写同一个串，读者会以为是两件事。 -->
                      <div class="text-xs text-muted-foreground truncate">
                        {{ c.image }}
                      </div>
                    </div>
                    <div class="flex items-center gap-1.5 shrink-0">
                      <!-- 坏掉的容器：reason 用 error 芯片，别再塞在灰字里 ——
                           读者来这个页签就是为了知道哪个容器坏了、为什么。
                           芯片本身可点开术语解释。 -->
                      <ReasonChip
                        v-if="containerTone(c) === 'error'"
                        :term="c.reason ?? c.state"
                        :context="c.name"
                        tone="error"
                        size="xs"
                      />
                      <PodStatusPill :phase="containerPhase(c)" />
                    </div>
                  </div>
                </div>

                <!--
                  容器资源用量（metrics.k8s.io）。放在容器列表**下面**：
                  读者先认容器（哪个坏了、什么镜像），再看它占了多少 ——
                  顺序反了就成了「先看数字再找是谁」。

                  用摘要而不是图表：一个容器的用量是一个数加一个比例，
                  摘要直接写出来；画成图反而要读者去比刻度。
                -->
                <div class="mt-4 pt-4 border-t border-border">
                  <h3 class="text-base font-semibold mb-2">{{ t('metrics.containerUsage') }}</h3>
                  <div
                    v-for="row in containerUsageRows"
                    :key="row.label"
                    class="py-2"
                  >
                    <p class="text-xs font-mono text-muted-foreground mb-1">{{ row.label }}</p>
                    <UsageSummary
                      :cpu="row.cpu"
                      :cpu-limit="row.cpuLimit"
                      :memory="row.memory"
                      :memory-limit="row.memoryLimit"
                    />
                  </div>
                  <MetricsStateBoard
                    v-if="!containerUsageRows.length && !podMetrics.loading.value"
                    :unreadable-reason="podMetrics.unreadableReason.value"
                    :error-status="podMetrics.errorStatus.value"
                    :has-data="false"
                    :title="t('metrics.containerUsage')"
                    compact
                  />
                </div>

                <div class="mt-4 pt-4 border-t border-border grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-3">
                  <div class="flex items-baseline gap-2 text-base">
                    <span class="text-muted-foreground text-xs w-20 shrink-0">{{ t('pod.metaNamespace') }}</span>
                    <span class="font-mono text-foreground truncate">{{ pod.namespace }}</span>
                  </div>
                  <div class="flex items-baseline gap-2 text-base">
                    <span class="text-muted-foreground text-xs w-20 shrink-0">{{ t('pod.metaNode') }}</span>
                    <span class="font-mono text-foreground truncate">{{ pod.node || '—' }}</span>
                  </div>
                  <div class="flex items-baseline gap-2 text-base">
                    <span class="text-muted-foreground text-xs w-20 shrink-0">{{ t('pod.metaIp') }}</span>
                    <span class="font-mono text-foreground truncate">{{ pod.pod_ip || '—' }}</span>
                  </div>
                  <div v-if="pod.owner_kind" class="flex items-baseline gap-2 text-base min-w-0">
                    <span class="text-muted-foreground text-xs w-20 shrink-0">{{ t('pod.metaOwner') }}</span>
                    <span class="font-mono text-foreground truncate">{{ pod.owner_kind }}/{{ pod.owner_name }}</span>
                  </div>
                </div>
              </CardContent>
            </Card>
          </TabsContent>
        </div>
      </div>
    </Tabs>
  </div>
</template>
