<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import { toast } from 'vue-sonner'
import { Bot, Send, AlertTriangle, ChevronDown, ChevronRight, Copy, Check, ArrowRightLeft } from '@lucide/vue'
import { motion, useReducedMotion } from 'motion-v'
import { BotIcon } from '@animateicons/vue/lucide'
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetDescription,
} from '@/components/ui/sheet'
import { Button } from '@/components/ui/button'
import { Input, Textarea } from '@/components/ui/input'
import { useAiStore } from '@/stores/ai'
import MarkdownAnswer from './MarkdownAnswer.vue'
import { useClusterStore } from '@/stores/cluster'
import { aiTargetKey } from '@/lib/aiTargetKey'
import { aiApi, type AnalyzeEvidence } from '@/api/endpoints'
import type { AIHistoryTurn, AIRetrievalIn } from '@/api/types'
import { useNodeTarget } from '@/composables/useNodeTarget'
import { useResourceTarget } from '@/composables/useResourceTarget'
import { usePodFactsTarget } from './usePodFactsTarget'
import { cn, formatNumber } from '@/lib/utils'
import { modelEndpoint, nameCoversModel } from '@/lib/modelEndpoint'
import { readApiError, isFetchNetworkError } from '@/lib/apiError'
import { readItem, writeItem } from '@/lib/safeStorage'
import { STORAGE_KEYS } from '@/storage-keys'
import { isComposingEvent } from '@/composables/useKeyboardShortcuts'
import { useAutoFollow } from '@/composables/useAutoFollow'
import dayjs from '@/utils/dayjs'
import { applyCollapse, collapseOrigins, isCollapsed, originalFromCollapsed } from '@/domain/services/logDenoise'
import { parseRetrievalLine } from '@/lib/retrievalEvidence'
import { severityAcuityClass } from '@/lib/severityAcuity'

/**
 * Docked beside the content instead of floating over it.
 *
 * On the Pod detail page the panel IS part of the task — you read the logs and
 * ask about them at the same time — so there it renders without a scrim, does
 * not trap focus, and the log stage gives up the width instead of being covered.
 */
defineProps<{ inline?: boolean }>()

/**
 * The AI panel.
 *
 * One job: **带着证据问一个 Pod 的问题**。
 *
 * 以前有两种：集群级提问（对着仪表盘快照问「哪个 Pod 在反复重启」）和
 * Pod 日志分析。前者已下线 —— 仪表盘自己就把「谁坏了、坏在哪、下一步
 * 做什么」说清楚了，让模型对着同一份数据再答一遍，只是在一个已经回答
 * 过的问题上多花一次钱、多给一个可能更差的答案。AI 真正不可替代的是
 * **读非结构化文本**。
 *
 * 于是证据有两种形态，走同一条通路：
 *   - 日志行（`ai.pod.logContent`）—— Pod 详情页的日志面板
 *   - 事件原文（`ai.pod.context`）—— Pod 详情页的事件页签
 *
 * 两者不能混：事件记录不是日志行，模型按日志的读法去读它，会把
 * `Warning OOMKilled` 当成一行应用输出。
 */
const { t } = useI18n()
const shouldReduceMotion = useReducedMotion()
const route = useRoute()
const router = useRouter()
const cluster = useClusterStore()
const ai = useAiStore()

const question = ref('')
const context = ref('')
const result = ref('')
const error = ref('')
const loading = ref(false)
const noProvider = ref(false)
/**
 * **读模型列表失败**（后端 500 / 网关 502 / 断网）—— 与「还没配」是两件事。
 *
 * 此前一律当成「没配」：读者被告知「请先配置模型」并被指向设置页，而模型
 * 明明配好了 —— 他去查一个不存在的问题。`providerLoadFailed` 让这条路径
 * 说清是服务端/网络的问题，并给一个「重新加载」。
 */
const providerLoadFailed = ref(false)
const showRawContext = ref(false)
const copied = ref(false)
const elapsedMs = ref<number | null>(null)
const answerModel = ref('')
/** Completed earlier turns of this on-screen conversation (bounded to 6). */
const history = ref<AIHistoryTurn[]>([])
/** Exact question text sent for the currently displayed answer. */
const askedQuestion = ref('')
const HISTORY_MAX_TURNS = 6
/**
 * 屏上最多留几段「未完成的尝试」。
 *
 * 与 `HISTORY_MAX_TURNS` 同一条纪律：这些是给人看的旧文本，不是发出去的
 * 东西，留太多只会让面板变成一个堆满半截答案的垃圾场。三段够读者看清
 * 「它试了三次都没跑完」；更早的折起来不给。
 */
const PREVIOUS_ATTEMPTS_MAX = 3
/**
 * 面板里那块滚动区。
 *
 * 答案是一段几十秒里不断变长的文本，而这块区域原来**完全没有跟随逻辑**
 * —— `scrollTop` 一动不动，于是模型写出来的每一段都堆在折线以下：读者盯
 * 着一个字不动的「正在分析…」，直到流结束才发现下面已经有一整篇答案。
 *
 * 而答案常常比面板高好几倍 —— 不滚到底就等于没读。这个面板的主功能（读
 * 一份分析）在默认状态下拿不到结果。
 */
const scrollerEl = ref<HTMLElement | null>(null)
/** 403 时缺哪个权限——后端说的是对象，直接塞进界面会渲染成 JSON。 */
const errorPermission = ref<string | null>(null)
/** 流被干净截断（无 done 帧）：答案在屏上，但可能只是一半（08-P2-1）。 */
const truncated = ref(false)
/** 读不到 provider 时缺哪个权限——与「还没配模型」分开。 */
const providerPermission = ref<string | null>(null)

const provider = ref<{ id: number; name: string; provider: string; model: string; api_base?: string | null } | null>(null)

/**
 * 内容发去了哪里。
 *
 * Culprit 把日志片段（analyze）或集群快照（ask）发给使用者自己配置的
 * 模型。模型可能跑在集群内（Ollama / vLLM），也可能是外部 SaaS。
 * 产品不对部署位置设硬约束，所以这句话必须**按当前配置**说 —— 写死
 * 「第三方」在自托管场景下是假的，写死「都在内网」在 SaaS 场景下危险。
 */
/**
 * 判定依据是 provider 的**类型**（"ollama" / "openai"…），不是使用者
 * 给它起的名字。名字是随便写的——一个叫「本地模型」的 openai provider
 * 照样连的是厂商 API。传名字会让这句话反过来：叫「本地模型」的 ollama
 * 会被判成「走厂商公开 API」。
 */
const endpoint = computed(() => modelEndpoint(provider.value?.api_base, provider.value?.provider))

/**
 * 这条答案的端点（写进导出报告的数据流信息）。
 *
 * 用读者看到的那句（`ai.endpoint*` 的同一个来源）拼成可读串：有地址写地址，
 * 走默认路由写 provider 类型 —— 报告要能说清「发去哪儿了」。
 */
function endpointForAnswer(): string {
  const p = provider.value
  if (!p) return ''
  return p.api_base?.trim() || p.provider
}

/**
 * 把答案落库并绑定目标。
 *
 * `bindLastAnswerTo` 是「换对象就不能把上一个 Pod 的结论当本次的」那条
 * 保证 —— 它此前只在测试里被调用，`lastAnswerTarget` 永远是空串，守卫
 * 从不生效：A 问完 → 关面板 → 去 B → 导出，B 的报告里写着 A 的根因。
 */
function rememberAnswer(): void {
  ai.bindLastAnswerTo(answerTargetKey.value)
  ai.setLastAnswer(result.value, answerModel.value)
  ai.setLastAnswerEndpoint(endpointForAnswer())
}

/**
 * 名字里已经带了模型名吗？
 *
 * 「本地 Ollama (qwen3:8b)」这种命名很常见 —— 那是区分几个 provider
 * 最快的办法。于是模型名不必再说一遍。
 */
const modelNotInName = computed(() => {
  const p = provider.value
  if (!p) return false
  return !nameCoversModel(p.name, p.model)
})
/**
 * 分析对象是**节点**吗？
 *
 * 节点的事实是**结构化**的（状态、原因、余量、Pod 密度），不是日志。走
 * 节点那条路时：没有日志片段、没有摘录档位，证据由后端组装。
 *
 * 细节在 `useNodeTarget` 里 —— 面板只问它「是不是节点」与「怎么提交」。
 */
const { isNode: isNodeTarget, submitNode } = useNodeTarget(() => ai.pod)

const { isResource: isResourceTarget, submitResource } = useResourceTarget(() => ai.pod)

const { isPodFacts: isPodFactsTarget, submitPodFacts } = usePodFactsTarget(() => ai.pod)

/**
 * 分析对象是**工作负载**的聚合日志吗？
 *
 * 与 Pod 那条路同样发日志行（摘录档位、范围声明、引用角标都适用），
 * 但证据来自多个 Pod，每行带着 `[pod/container]` 归属 —— 标题、披露
 * 与请求里的 `target_kind` 都得与这个事实一致。
 */
const isWorkloadTarget = computed(() => ai.pod?.kind === 'workload')

/**
 * 粘贴片段目标：读者自己带来的一段文本，不挂在任何 Pod 上。
 *
 * 与 Pod 日志同样发 `log_lines`（摘录档位 / 范围 / 引用角标都适用），
 * 但标题与披露不能说是「这个 Pod 的日志」—— 它没有 Pod。
 */
const isSnippetTarget = computed(() => ai.pod?.kind === 'snippet')

/**
 * 工作负载这条路的 `target_kind` —— 后端据此把 prompt 头写成
 * `# Workload:` 而不是 `# Pod:`。不是工作负载时给 undefined（= 一个 Pod）。
 */
const targetKind = computed(() =>
  isWorkloadTarget.value ? ai.pod?.workloadKind : undefined,
)

/**
 * 发出去的是**日志原文**吗？
 *
 * 日志原文和事件原文都是原始内容（可能带镜像名、内部对象名），敏感度不
 * 同，披露的措辞也不同。
 */
const sendsRawContent = computed(() =>
  !!ai.pod?.logContent,
)

/**
 * 发出去的是**事件原文**吗？
 *
 * 事件原文和日志原文的敏感度不同：事件的 message 里可能带镜像名、内部
 * 对象名（08-P1-2）。披露的措辞要跟着实际发出去的东西走 —— 披露说「日志」
 * 而实发事件原文，是关于数据流向的假话。
 *
 * `podFacts` 那条路**也是**事件原文（后端读出来的那些），所以它走同一档
 * 措辞；差别只在来源，而来源那一半由 `sendsPodFacts` 单独说。
 */
const sendsEventContent = computed(() =>
  !isResourceTarget.value && !isPodFactsTarget.value
  && !!(ai.pod?.context && !ai.pod?.logContent),
)

/**
 * 发出去的是**两份证据**吗？（日志片段 + 非日志证据）
 *
 * 后端支持两份都在（`log_lines` 与 `context` 各一段），而披露只说一种
 * 就是关于数据流向的假话 —— 读者以为只发了日志，实际事件原文也出去了。
 *
 * 现在的界面不会造出这个状态（事件提问那条路有独立的证据），但披露
 * 必须**按实际发出去的东西**走 —— 后端支持什么，披露就得说什么。
 */
const sendsBothKinds = computed(() =>
  !!(ai.pod?.context && ai.pod?.logContent),
)

/**
 * 提问框的话要对着**实际发出去的那份证据**说。
 *
 * 日志的措辞（“这些行”“某个错误”“某个 trace”）说的是日志行。节点分析发的
 * 是事实清单，事件分析发的是事件原文 —— 两者都没有“行”。让读者去问“某个
 * trace”，描述的是一个并不存在的控件；而在事件那条路上，“这些行”指的是
 * 日志行，读者要问的却是事件本身。
 *
 * 所以标题与描述切换模式时，**提问框也得跟着切**。
 */
const isEventTarget = computed(() =>
  !isNodeTarget.value && !isResourceTarget.value && !isPodFactsTarget.value
  && !!(ai.pod?.context && !ai.pod?.logContent),
)

const questionPlaceholder = computed(() =>
  isNodeTarget.value
    ? t('ai.nodeAnalyzePrompt')
    : isResourceTarget.value
      ? t('ai.resourceAnalyzePrompt')
      : isPodFactsTarget.value
        ? t('ai.podFactsAnalyzePrompt')
        : (isEventTarget.value
          ? t('ai.eventsAnalyzePrompt')
          : t('ai.analyzePrompt')),
)

const questionHint = computed(() =>
  isNodeTarget.value
    ? t('ai.nodeQuestionHint')
    : isResourceTarget.value
      ? t('ai.resourceQuestionHint')
      : isPodFactsTarget.value
        ? t('ai.podFactsQuestionHint')
        : (isEventTarget.value
          ? t('ai.eventsQuestionHint')
          : (isSnippetTarget.value
            ? t('ai.snippetQuestionHint')
            : t('ai.analyzeQuestionHint'))),
)

/**
 * 面板开着时换了范围（顶栏的集群 / 命名空间）。
 *
 * 证据是按**打开面板时**的集群取的，而请求按当前集群发出去 —— 换了集群
 * 就是把旧证据配上新范围。所以不重载（那会清掉正在写的答案），而是停掉
 * 提交并说清原因，让读者自己重开。
 */
const scopeKey = computed(() => cluster.activeCluster)
const scopeStale = ref(false)
watch(scopeKey, () => {
  // 粘贴片段不属于任何集群，换集群不该让它过期。
  if (ai.open && !isSnippetTarget.value) scopeStale.value = true
})

const canSubmit = computed(() => {
  if (loading.value || !provider.value || scopeStale.value) return false
  // 没权限读日志时 logContent 是空的，按钮必须禁用 —— 但界面要说是权限，
  // 不是「这个 Pod 没有日志」。
  if (ai.pod?.logPermission || ai.pod?.previewError) return false
  if (isResourceTarget.value) {
    return !!(ai.pod?.resourceKind && ai.pod.context)
  }
  // Pod 事实这条路**没有**本地证据可判：证据在提交那一刻才由后端读集群
  // 组装，读不读得到由后端答（403/404/502）。在这里用「有没有 context」
  // 判能不能问，等于把「读不到」渲染成「没有」—— 而那正是三态纪律禁止的。
  if (isPodFactsTarget.value) return true
  // 至少要有一段证据 —— 没有证据的提问只会让模型编。
  return !!(ai.pod?.logContent || ai.pod?.context)
})

// A sequence token: the panel can be opened again before the previous
// load resolves, and a stale answer must not overwrite a newer one.
let providerSeq = 0
let answerSeq = 0
/**
 * The in-flight stream, so closing the panel (or opening a new question)
 * actually stops the request instead of letting the provider keep billing
 * for an answer nobody will read.
 */
let answerAbort: AbortController | null = null
/**
 * 读者自己按了「停止」——abort 之后不该再报「超时」。
 *
 * ref 而非 let：`canRetry` 这个 computed 要读它（自己按了停止就不是失败，
 * 不该出「重试」）。写它的只有四处，全在本文件里。
 */
const userStopped = ref(false)
/**
 * 这次失败是 **403**（缺权限）—— 重试不会授予权限，所以不给「重试」。
 *
 * 不能只判 `errorPermission` 有没有值：`k8s_errors.py` 的 403 `detail` 是
 * **纯字符串**（「没有权限…」），`readApiError` 因此解析出 `permission: null`，
 * 于是那条路上又给了重试 —— 一个永远授不了权的空头承诺。
 */
const forbidden = ref(false)
/**
 * 这次失败是**请求本身被拒**（422：payload 超了 DTO 上限），不是瞬时故障。
 *
 * 重发同样的载荷必然再 422，所以不该给「重试」—— 那是个空头承诺，读者会
 * 反复点、反复烧 token。给的是「点新问题重新开始 / 减少发送内容」。
 */
const rejected = ref(false)

/**
 * 总时长上限 —— 只管「一个字节都还没来」的阶段。
 *
 * 非流式那两条（节点 / 资源）整包拿回，没有字节可数，所以全程都按它掐。
 *
 * 流式那两条只掐**首帧之前**：后端在发第一帧前要遮蔽、降噪、裁预算、读
 * provider，这些本地活儿不该让读者无限等下去。首帧一到就撤掉它，之后交给
 * `readSSE` 的空闲看门狗 —— 几百行的分析跑过 90s 是常态，而那时答案正在
 * 一个字一个字地写出来，按总时长掐它，屏幕上就是「答案完整 + 底下挂着超时
 * 与重试」，而那句「模型没有在时限内返回」是关于这次请求的一句假话。
 */
const ASK_TIMEOUT_MS = 90_000

/** 到点就 abort；返回撤销它的函数。 */
function armDeadline(abort: () => void): () => void {
  const id = setTimeout(abort, ASK_TIMEOUT_MS)
  return () => clearTimeout(id)
}

/**
 * 发出去的日志片段有多大 —— 读者自己选。
 *
 * 以前是写死的 200。而这个面板的主打承诺就是「内容发到哪里」，面板上那句
 * 「最近 200 行 / N 字符」是读者判断“我发了多少”的唯一依据 —— 他想少发一点
 * （日志里有敏感内容），或者多发一点去找三小时前那次 OOMKilled，都做不到。
 *
 * 产品不对模型部署位置设硬约束（自托管 / 外部 SaaS 都可能），那么“发出去多少”
 * 也不该由产品替他决定。三档：100 / 200 / 500。
 *
 * 存个人偏好（不进 URL）：它不决定屏幕上剩下哪几行。
 */
const EXCERPT_OPTIONS = [100, 200, 500] as const

/**
 * 这次证据是不是「选中行」模式（scope 里带 `selection=N`）。
 *
 * 选中行模式发出去的是选中的那几行，不一定是「最近」的 —— 标签写
 * 「最近 N 行」是假话，scope 里的 `selection=N` 在选中超过上限被截后
 * 也会与实发数不符（08-P3-1）。两处都按实发数说。
 */
const isSelectionScope = computed(() => /\bselection=\d+\b/.test(ai.pod?.scope ?? ''))
const excerptLabelKey = computed(() =>
  isSelectionScope.value ? 'ai.logExcerptSelected' : 'ai.logExcerpt',
)

function readStoredExcerptLines(): number {
  const raw = Number(readItem('local', STORAGE_KEYS.appAiExcerptLines))
  return (EXCERPT_OPTIONS as readonly number[]).includes(raw) ? raw : 200
}

const excerptLines = ref<number>(readStoredExcerptLines())
watch(excerptLines, (v) => {
  writeItem('local', STORAGE_KEYS.appAiExcerptLines, String(v))
})

/**
 * 服务端取证：让**后端**自己去集群取日志证据。
 *
 * **为什么要有它**：面板能发的证据是「屏幕上这几行」—— 同一个 Pod 的。
 * 想让模型看「另一个 Pod 的日志」「三小时前那段」「某个 trace 在别处的
 * 出现」，人得先在 UI 里筛出来，而 UI 只能筛当前这一个 Pod。取证把这条
 * 窄路拆了：**条件由读者给，执行由服务端做**，模型不参与决定检索什么。
 *
 * **为什么不让模型自己调工具**：provider 无保证（任意 OpenAI 兼容端点
 * 可能不支持 tools）、不可观测（每次工具调用都是一次打集群）、循环无界、
 * 信任边界扩张（模型能指定 namespace/pod = 一次幻觉就是一次真实读取）。
 * 见后端 `application/use_cases/ai_retrieval.py` 的模块文档。
 *
 * **默认关**：不打开它，请求与以前逐字不变。
 */
const retrievalOn = ref(false)
/** 取证的查询条件 —— 与日志面板同一门语言（`level:err`、`container:app`…）。 */
const retrievalQuery = ref('')
/** 取证的时间窗起点。空 = 不限。 */
const retrievalSince = ref('')
/** 取证只读这一个 Pod。空 = 该命名空间的全部 Pod。 */
const retrievalPod = ref('')
/**
 * 时间窗**终点**。空 = 读到最新。
 *
 * 此前写死 `''` —— 于是「时间段」这个维度只开放了起点：读者想查「10:00 到
 * 11:00 之间」根本填不进去，而 `since` 的 placeholder 写着 `24h`，他会以为
 * 模型看的是这 24 小时的错误日志，实际每个 Pod 只拿到最近 `tail_lines` 行。
 */
const retrievalUntil = ref('')
/** 限定容器。空 = 全部容器（含 init 容器）。 */
const retrievalContainer = ref('')
/** 每个 Pod 取多少行（后端区间 10–5000）。 */
const retrievalTailLines = ref(200)
/**
 * 取证读**上一轮**（`kubectl logs --previous` 那份）。
 *
 * 重启过的容器根因在上一轮：当前实例只带「进程起来了」。后端早已支持
 * （`AIRetrievalIn.previous`），此前界面没有开关 —— 读者不可达。
 *
 * 默认关：请求与从前逐字不变。
 */
const retrievalPrevious = ref(false)

/**
 * 取证能用的命名空间。
 *
 * Pod / 资源那几条路有现成的命名空间（当前上下文的那个）；取证是**跨 Pod**的，
 * 所以默认范围是该命名空间的全部 Pod，读者想收窄就自己填 Pod 名。
 *
 * **节点与粘贴片段没有命名空间** —— 节点不属于任何命名空间，片段不挂在任何
 * 对象上。这两条路此前 `canRetrieve` 恒为 false，开关**根本不渲染**：模型只有
 * 结构化事实，而「这个节点为什么 NotReady」的答案在日志里。所以这两条路给一个
 * 命名空间输入框，让读者自己说去哪个命名空间取。
 */
const retrievalNamespaceOverride = ref('')
const retrievalNamespace = computed(() => {
  const own = ai.pod?.namespace ?? ''
  return own || retrievalNamespaceOverride.value.trim()
})
/** 命名空间要读者自己填吗（节点 / 片段）—— 这两条路没有可推断的命名空间。 */
const retrievalNamespaceEditable = computed(() => !ai.pod?.namespace)

/** 取证的条件包。`retrievalOn` 关时是 `undefined`（请求与以前逐字不变）。 */
const retrievalRequest = computed<AIRetrievalIn | undefined>(() => {
  if (!retrievalOn.value) return undefined
  const ns = retrievalNamespace.value
  // 没有命名空间就没有取证可做 —— 不能发一个空的 namespace 过去。
  if (!ns) return undefined
  return {
    namespace: ns,
    query: retrievalQuery.value.trim(),
    since: retrievalSince.value.trim(),
    until: retrievalUntil.value.trim(),
    container: retrievalContainer.value.trim(),
    pod: retrievalPod.value.trim(),
    tail_lines: retrievalTailLines.value,
    limit: 200,
    previous: retrievalPrevious.value,
  }
})

/**
 * 取证是否真的能被发出去。
 *
 * 开关**只在能真的发出去时**才渲染 —— 一枚渲染了却发不出去的开关是在骗
 * 读者（他以为模型拿到了证据）。节点与片段那两条路现在靠命名空间输入框
 * 满足这个条件。
 */
const canRetrieve = computed(() => !!retrievalNamespace.value)

/**
 * 这些行是读者**逐行选中**的（或特意粘贴的一段），不是筛出来的尾部窗口。
 *
 * 摘录档位（100/200/500）是为「屏幕上有一大段日志」准备的：读者要的是
 * **最近**那段，保尾是对的。而读者框选 800 行时，他要的是**从首次报错开始的
 * 那一整段** —— 保尾会把根因行在客户端就丢掉，模型只看到一串连锁症状的尾巴。
 *
 * 粘贴同理：对话框显示「2000 行」，默认档位只发最后 200 行，读者无从知道。
 */
const explicitSelection = computed(() => ai.pod?.explicitSelection === true)

const logExcerpt = computed(() => {
  // 空内容 = 0 行，不是 1 行：`''.split('\n')` 给的是 `['']`，直接拿它当
  // 行数会把「屏幕上 0 行」写成「日志片段（最近 1 行 / 0 字符）」—— 一条
  // 关于发出去多少的假事实（工作负载页筛到 0 行时就是这个状态）。
  const content = ai.pod?.logContent ?? ''
  if (content === '') return { text: '', lines: 0, chars: 0 }
  const lines = content.split('\n')
  // 选中 / 粘贴模式不切尾 —— 档位对它没有意义（它管的是「发多少最近日志」）。
  const excerpt = explicitSelection.value ? lines : lines.slice(-excerptLines.value)
  return { text: excerpt.join('\n'), lines: excerpt.length, chars: excerpt.join('\n').length }
})

/**
 * 实际发出的 scope：当匹配行多于摘录档位时，显式声明 `window=last:N/M`，
 * 告诉模型「这是 M 行匹配结果里的末尾 N 行」，避免把末尾连锁症状当成最早根因。
 */
const effectiveScope = computed(() => {
  const base = (ai.pod?.scope ?? '').trim()
  if (!ai.pod?.logContent) return base.slice(0, 500)
  // 选中 / 粘贴模式：行**全发**，所以 `selection=N` 就是实发行数（改写它是
  // 在掩盖丢弃），也没有尾部窗口可声明。
  if (explicitSelection.value) {
    const sent = logExcerpt.value.lines
    return base.replace(/\bselection=\d+\b/, `selection=${sent}`).slice(0, 500)
  }
  // 筛选模式（保尾）下 `selection=N` 说的是开启 AI 时选了多少行，而面板只发
  // 摘录档位以内的行 —— 选 800 发 500 时 scope 仍写 800 是一句假话。
  // 改成实发行数（未截断时两者相等）。
  const sent = logExcerpt.value.lines
  const withSelection = base.replace(/\bselection=\d+\b/, `selection=${sent}`)
  const total = ai.pod.logContent.split('\n').length
  if (total <= excerptLines.value) return withSelection.slice(0, 500)
  const extra = `window=last:${sent}/${total}`
  // Reserve room for the window token so a long filter query cannot truncate
  // it (a chopped `window=last:10` silently removed the tail-window note).
  const budget = 500 - extra.length - (withSelection ? 1 : 0)
  const trimmed = budget > 0 ? withSelection.slice(0, budget).trimEnd() : ''
  return trimmed ? `${trimmed} ${extra}` : extra
})

/**
 * 提交那一刻发出去的片段 —— 引用角标的坐标系。
 *
 * `logExcerpt` 是活的：改摘录档位（100/200/500）或刷新分析源都会改写它。
 * 答案展示期间如果角标跟随活片段重算，「发给模型的第 12 行」会变成
 * 「第 312 行」或干脆消失 —— 读者正要靠这个坐标去日志里核对
 * （2026-12-12 八维度审查 08-P1-1）。快照一次定坐标，下次提交才更新。
 */
const sentExcerpt = ref('')

/**
 * 本次被遮蔽的行（下标 → 遮蔽后的文本），以及共遮蔽了几处。
 *
 * 模型引用的是**遮蔽后**的那一行，而引用角标靠「整行精确相等」挂行号
 * （`aiCitations.ts`）。不给它遮蔽后的文本，带凭据的日志行就永远得不到
 * 角标 —— 而那恰好是生产环境里最需要定位的行。
 *
 * `redactedCount` 是给读者看的一个数：「本次遮蔽了 3 处」。读者问的从来
 * 不是「有没有遮蔽」，而是「遮蔽了什么」，而那个数能当场核对。
 */
const maskedLines = ref<Record<string, string>>({})
const redactedCount = ref(0)
/**
 * 服务端降噪折掉了哪些行（`[原下标, 次数]`）与共折了几行。
 *
 * 服务端折叠了相邻重复行（`log_denoise.py`）—— 模型看到的是折叠后的
 * `boom  (x3)`，而客户端手里是原始的 500 行。不发回来的话，模型引用的
 * 那一句就永远匹配不上（`aiCitations.ts` 只认整行精确相等），角标不会
 * 出现。折叠记录让客户端能重现「模型看到的那份」。
 */
const collapsed = ref<[number, number][]>([])
const denoisedCount = ref(0)
/** 本次因字符预算从前面裁掉了几行。0 = 全量发出去了（与遮蔽/降噪同一个可核对数）。 */
const budgetDropped = ref(0)
/**
 * 发出的行里有被字符预算**单行截断**的（` …[truncated]`）。
 *
 * 单行截断时行数不变、`budgetDropped` 是 0 —— 所以它不能靠那个数触发提示，
 * 否则读者看不到任何「有一行被截断了」。模型那边 prompt 已有同一条说明。
 */
const lineTruncated = ref(false)
/**
 * 服务端取证的覆盖事实 —— 与给模型那份 prompt 里的头同一组事实。
 *
 * 此前它们只写进了模型看到的 prompt：模型知道证据不全，读者却不知道。
 * 答案的边界必须对两边都成立。
 */
const retrievalUnreadablePods = ref<string[]>([])
const retrievalSkippedPods = ref<string[]>([])
const retrievalScanDropped = ref(0)
const retrievalBudgetDropped = ref(0)
/**
 * 最终进了 prompt 的那段服务端取证行（已遮蔽、降噪、按预算裁剪）——
 * 与给模型的 `## Retrieved logs` 逐行对应。
 *
 * 此前取证行只存在于给模型的 prompt 里：读者看不到模型究竟读了哪几行，
 * 也点不到那一行。它带着自己的坐标系（与浏览器片段无关），所以角标是
 * `R{n}` 而不是 `L{n}` —— 两套坐标不能混成一个。
 */
const retrievalLines = ref<string[]>([])
/** 这次取证按什么条件、在哪个范围读的 —— 证据列表上方的来源说明。 */
const retrievalScope = ref<{
  query: string
  namespace: string
  since: string
  until: string
  podsRead: number
  podsTotal: number
}>({ query: '', namespace: '', since: '', until: '', podsRead: 0, podsTotal: 0 })

/** 取证证据列表里可引用的那一行的文本（带归属前缀，与发给模型的一致）。 */
const retrievalExcerpt = computed(() => retrievalLines.value.join('\n'))

/**
 * 把一次响应的取证证据与范围写进状态（非流式那三条路共用）。
 *
 * 流式那条走 `evidence` 帧（`evidenceCb`），字段名不同（snake_case → camelCase
 * 在这里已经转好）—— 同一份数据只有一种处理方式。
 */
function applyRetrievalEvidence(res: {
  retrievalLines?: string[]
  retrievalQuery?: string
  retrievalNamespace?: string
  retrievalSince?: string
  retrievalUntil?: string
  retrievalPodsRead?: number
  retrievalPodsTotal?: number
  retrievalUnreadablePods?: string[]
  retrievalSkippedPods?: string[]
  retrievalScanDropped?: number
  retrievalBudgetDropped?: number
}) {
  retrievalUnreadablePods.value = res.retrievalUnreadablePods ?? []
  retrievalSkippedPods.value = res.retrievalSkippedPods ?? []
  retrievalScanDropped.value = res.retrievalScanDropped ?? 0
  retrievalBudgetDropped.value = res.retrievalBudgetDropped ?? 0
  retrievalLines.value = res.retrievalLines ?? []
  retrievalScope.value = {
    query: res.retrievalQuery ?? '',
    namespace: res.retrievalNamespace ?? '',
    since: res.retrievalSince ?? '',
    until: res.retrievalUntil ?? '',
    podsRead: res.retrievalPodsRead ?? 0,
    podsTotal: res.retrievalPodsTotal ?? 0,
  }
}

/** 解析成「时间戳 / 级别 / 归属 / 正文」—— 证据列表按列显示。 */
const parsedRetrievalLines = computed(() => retrievalLines.value.map(parseRetrievalLine))

/**
 * 取证条件的可读摘要：`namespace=prod · query=level:err · since=2h · Pods 2/3`。
 *
 * 空的条件不写（「没有过滤条件」不是一条要读的事实）；两个 Pod 数都要在 ——
 * 「找过 3 个、只读到 2 个」与「只有 2 个 Pod」是两件事。
 */
const retrievalScopeText = computed(() => {
  const s = retrievalScope.value
  const parts: string[] = []
  if (s.namespace) parts.push(`namespace=${s.namespace}`)
  if (s.query) parts.push(`query=${s.query}`)
  if (s.since) parts.push(`since=${s.since}`)
  if (s.until) parts.push(`until=${s.until}`)
  if (s.podsTotal || s.podsRead) parts.push(`pods ${s.podsRead}/${s.podsTotal}`)
  return parts.join(' · ')
})

/**
 * 读者点了取证证据里的某一行（或答案里 `R{n}` 角标）。
 *
 * 取证行**不是**当前 Pod 的日志面板里的行：它可能是另一个 Pod 的、也可能
 * 是上一轮的（`previous`）。所以去向分两种：
 *
 * - 就是这个 Pod（`ai.pod` 是 Pod 且名字对上）：走现有 `requestCite`
 *   跳到日志面板那一行；
 * - 是别的 Pod：跳到那个 Pod 的详情页（`<pod>/<container>` 前缀里有名字）。
 *   同一套坐标在别的页面上不会自动定位 —— 路由过去是诚实的那一步，而不是
 *   在一个不含这行的缓冲里「跳」一次并 toast 找不到。
 */
function onCiteRetrieval(text: string): void {
  const parsed = parseRetrievalLine(text)
  const own = ai.pod
  if (!parsed.pod || !own || own.kind !== 'pod' || parsed.pod === own.name) {
    ai.requestCite(text)
    return
  }
  // 取证行属于**另一个 Pod**：带上目标 Pod 再路由过去 —— 旧页面的 watcher
  // 看到目标不是自己就不会消费它（不然会在旧缓冲里找不到而 toast）。
  const ns = own.namespace
  const target = ns ? `${ns}/${parsed.pod}` : parsed.pod
  ai.requestCite(text, target)
  if (ns) {
    void router?.push({
      name: 'pod-detail',
      params: { namespace: ns, name: parsed.pod },
    })
  }
}

/**
 * 本次调用用了多少 token。
 *
 * **`null` = 没读到，绝不显示成 0。** 一个 0 是关于这次调用的一个断言，而
 * provider 可能根本不报（后端整帧不发 `usage`）。所以界面上这一项只在真的
 * 读到数时出现 —— 「0 tokens」与「不知道」是两件事。
 *
 * 两条来源：非流式的 `AIAnalyzeOut.input_tokens/output_tokens`，流式的
 * `usage` 帧。
 */
const usage = ref<{ inputTokens: number | null; outputTokens: number | null }>({
  inputTokens: null,
  outputTokens: null,
})

/**
 * 读不到 provider 有两种成因：「还没配」和「没权限读」。
 *
 * 之前一律当成「没配」——于是没有 ai.use 的用户每次打开面板都被告知
 * 「请先配置模型」，并被指向一个他自己同样进不去的设置页。真相是权限，
 * 而界面把他引向了错误的动作。
 */
async function loadProvider(): Promise<void> {
  const mine = ++providerSeq
  try {
    const providers = await aiApi.listProviders()
    if (mine !== providerSeq) return
    provider.value = providers.find((p) => p.enabled) ?? null
    noProvider.value = !provider.value
    providerPermission.value = null
    providerLoadFailed.value = false
  } catch (e) {
    if (mine !== providerSeq) return
    provider.value = null
    const { status, permission } = readApiError(e)
    providerPermission.value = status === 403 ? permission : null
    // 三种成因，三种动作：
    //   403      → 权限（`providerPermission` 有值时）—— 去要权限；
    //   其它失败  → **加载失败**（服务端/网络）—— 重新加载，不是去配模型；
    //   403 但 detail 是纯字符串 → `permission` 为 null，同样算加载失败，
    //              因为我们说不出缺哪个权限，不能把它说成「没配」。
    providerLoadFailed.value = providerPermission.value === null
    noProvider.value = false
  }
}

/** 重新拉一次模型列表 —— 加载失败那条路上唯一的出路。 */
function reloadProviders(): void {
  void loadProvider()
}

// The panel is opened by the command palette, by the pod detail page, or by
// the keyboard. Each of those arrives with a different mode, and the mode
// decides what has to be loaded before the reader can ask anything.
// Every open is a fresh request: the panel resets, reloads the provider
// and — in ask mode — the cluster snapshot. Watching the request counter
// rather than `open` means asking from a different mode while the panel
// is already up also reloads.
/**
 * 上一次问答。
 *
 * 实测：问「哪个 pod 在反复重启？」→ 答案流出 390 字符 → Esc → 重开，问题
 * 和答案全没了。ask 模式要跑几十秒、花的是模型的钱，而误触一次 Esc 是最
 * 容易发生的事 —— 对照这个面板的兄弟设计：日志面板为了「切 tab 不丢阅读
 * 位置」写了一整套身份锚定，而这里的答案是完全 ephemeral 的。
 *
 * 所以关闭不再等于丢弃。答案存在组件实例里（面板在 App.vue 常驻，不随路由
 * 卸载），同一种模式重开时原样还回去。
 *
 * 模式变了就不还：analyze 的答案配 ask 的输入框是自相矛盾的画面，所以键里
 * 带 mode。
 */
interface LastExchange {
  /** Identity of the object the answer belongs to (kind/cluster/namespace/name). */
  targetKey: string
  question: string
  result: string
  answerModel: string
  elapsedMs: number | null
  /** Earlier completed turns so a reopened panel keeps the conversation. */
  history: AIHistoryTurn[]
  /**
   * 这条答案是**半截**的（超时 / 读者停止 / provider 截断）。
   *
   * 恢复时用它把状态一起恢复 —— 否则那半截回来后**看起来像完整答案**，
   * 而下一次提问会把它当成已完成的一轮推进 history（见 `rememberExchange`
   * 的注释）。
   */
  incomplete: boolean
  /**
   * 半截的**原因**（`error` 的原文 / provider 截断 / 读者停止）。
   *
   * 此前只存了 `incomplete: boolean`，恢复时一律写「模型停止返回数据」——
   * 一个权限拒绝 / provider 鉴权失败 / context 超限 / max_tokens 截断都被
   * 说成了「模型停止返回数据」，把读者引向错误的地方。现在按真实原因还原。
   */
  incompleteReason?: 'error' | 'truncated' | 'stopped'
  /** `incompleteReason === 'error'` 时原本显示的那句话。 */
  incompleteMessage?: string
}
const lastExchange = ref<LastExchange | null>(null)

/**
 * 之前**没跑完**的那几次尝试各自写出来的半截答案。
 *
 * 重试不能把新答案接在半截旧答案后面 —— 那样屏幕上就是「旧半截 + 新完整」
 * 粘成一段：导出报告（`ai.setLastAnswer`）会带走这段，而角标的坐标系已经
 * 换了（`sentExcerpt` 重拍），旧半截里的行号指向错行。
 *
 * 但也不能直接丢掉 —— 那段是读者花了钱等来的。所以它**离开**当前答案、摆进
 * 自己的块里：每一段都标明是「第 n 次未完成的尝试」，新旧两段在界面上分开，
 * 导出与角标都只认当前这一段。
 *
 * 旧段**不给角标**：它的行号属于它自己那一次发出去的片段，而坐标系已经换了。
 */
const previousAttempts = ref<Array<{ seq: number; text: string }>>([])
/** 未完成尝试的累计序号：滑窗裁掉旧段之后序号不能重新从 1 数起。 */
const previousAttemptSeq = ref(0)

const currentTargetKey = computed(() => {
  const p = ai.pod
  if (!p) return ''
  return aiTargetKey({
    kind: p.kind,
    workloadKind: p.workloadKind,
    resourceKind: p.resourceKind,
    cluster: cluster.activeCluster,
    namespace: p.namespace,
    name: p.name,
    snippetKey: p.kind === 'snippet'
      ? `${p.logContent.length}:${p.logContent.slice(0, 32)}`
      : null,
  })
})
/** The target the currently displayed answer was produced for. */
const answerTargetKey = ref('')
/**
 * 界面上这条答案是「还回来的上一条」，不是刚问出来的。
 *
 * 没有这个标记，读者会把上一条当成他新问题的答案 —— 一句关于另一个问题的
 * 话，读起来像是对他现在这个问题的回答。实测重开时上下文已经重新抓过
 * （8 告警→7），上一条的依据确实可能已经过时。
 */
const restored = ref(false)

/**
 * 答案流式长出来时，视线跟着走。
 *
 * 面板原来完全没有跟随逻辑，于是 `scrollTop` 一动不动：模型写出来的每一段
 * 都堆在折线以下，读者盯着一个不动的屏幕，直到流结束才发现下面已经有一整
 * 篇答案。而答案常常比面板高好几倍 —— **不滚到底就等于没读**。
 *
 * 与日志面板的 auto-follow 是同一套模型（跟随尾巴 / 读者上滚就断开），但
 * 少一样东西：日志面板的「N 条新」跳转。那边的尾部是**新日志到达**（另一
 * 批数据），这边的尾部是**同一段流的增量** —— 内容一直在屏上，读者知道还
 * 有多少，只是位置被拉上去了。所以这边只需要一个「跳到最新」把读者带回
 * 底部。
 *
 * `live` 只在答案**正在流**时为真：还回来的上一条答案不跟着跳 —— 一打开
 * 就滚到它的末尾，那行「这是上一次提问的答案」反而被顶到屏幕外去了。
 */
const {
  following: followingAnswer,
  onScroll: onScrollerScroll,
  jumpToBottom: jumpToLatestAnswer,
  reset: resetFollow,
} = useAutoFollow({
  scroller: scrollerEl,
  content: result,
  live: computed(() => !restored.value),
})

/** 存下当前这条：只在真的有答案时存（空答案存了也没用）。 */
function rememberExchange(): void {
  if (!result.value) return
  lastExchange.value = {
    targetKey: answerTargetKey.value,
    question: askedQuestion.value || question.value,
    result: result.value,
    answerModel: answerModel.value,
    elapsedMs: elapsedMs.value,
    history: [...history.value],
    // **这一条是不是完整的。** 超时、被读者停止、provider 报错截断 ——
    // 那些情况下 `result` 里是**半截**答案。
    //
    // 不记这个标记，恢复之后那半截会**看起来像完整答案**：面板上不显示
    // 「超时」，读者以为模型就说了这些；而下一次提问时它会被当成**已完成的
    // 一轮**推进 history（`submit()` 判的是 `!error.value && !userStopped.value`，
    // 而那两个状态没有跟着一起恢复），于是模型收到一段半截的「结论」当作
    // 前情。
    //
    // 那是关于证据的一句假话：模型会以为上一轮的诊断是完整的。
    incomplete: Boolean(error.value || truncated.value || userStopped.value),
    // **记住是哪一种半截。** 只存布尔会把权限拒绝 / 鉴权失败 / context
    // 超限都还原成「模型停止返回数据」—— 把那件事说错了，读者会去查模型。
    incompleteReason: truncated.value
      ? 'truncated'
      : userStopped.value
        ? 'stopped'
        : error.value ? 'error' : undefined,
    incompleteMessage: error.value || undefined,
  }
}

/** Restore the previous answer only when it belongs to the same target. */
function restoreExchange(): void {
  const last = lastExchange.value
  if (!last || last.targetKey !== currentTargetKey.value) return
  question.value = last.question
  askedQuestion.value = last.question
  result.value = last.result
  answerModel.value = last.answerModel
  elapsedMs.value = last.elapsedMs
  answerTargetKey.value = last.targetKey
  history.value = [...last.history]
  // 答案属于哪个对象 —— 换 Pod 之后导出不能把上一个 Pod 的结论写进报告。
  ai.bindLastAnswerTo(last.targetKey)
  ai.setLastAnswer(last.result, last.answerModel)
  ai.setLastAnswerEndpoint(endpointForAnswer())
  restored.value = true
  // **状态要跟着答案一起回来。**
  //
  // 上一条是半截的（超时 / 读者停止 / provider 截断）时，光恢复 `result`
  // 会让那半截**看起来像完整答案** —— 面板上不显示「超时」，读者以为模型
  // 就说了这些。更要紧的是下一次 `submit()` 判的是
  // `!error.value && !userStopped.value`：那两个状态没恢复 → 条件成立 →
  // 半截被当成**已完成的一轮**推进 history，于是模型收到一段半截的「结论」
  // 当作前情。
  //
  // 恢复成「读者自己停的」：面板上说得清，而且它**不会**进 history。
  if (last.incomplete) {
    // 按真实原因还原，不一律说成「模型停止返回数据」。
    if (last.incompleteReason === 'truncated') {
      truncated.value = true
      error.value = t('ai.streamTruncatedByLength')
    } else if (last.incompleteReason === 'stopped') {
      userStopped.value = true
      error.value = t('ai.streamStalled')
    } else {
      error.value = last.incompleteMessage || t('ai.streamStalled')
    }
  }
}

/** 「新问题」：读者确实要重问，而不是误触了 Esc。 */
function startNewQuestion(): void {
  lastExchange.value = null
  restored.value = false
  history.value = []
  previousAttempts.value = []
  previousAttemptSeq.value = 0
  askedQuestion.value = ''
  result.value = ''
  question.value = ''
  error.value = ''
  errorPermission.value = null
  answerModel.value = ''
  elapsedMs.value = null
  copied.value = false
  ai.setLastAnswer('', '')
  // 新的一条答案从零开始跟：读者上一条看哪，不该决定这一条从哪开始。
  resetFollow()
}

/** Closing via X/Esc must clear the store like `ai.close()` does. */
function onSheetOpenChange(open: boolean): void {
  if (open) {
    ai.open = true
    return
  }
  rememberExchange()
  ai.close()
}

watch(
  () => ai.requestId,
  () => {
    // ponytail: 以前这里只清了界面，没动正在跑的流。于是「问一个问题 →
    // 关掉面板 → 再打开」之后，上一条流的后续片段会落进新面板里 ——
    // 一个用户没问过的问题，答案自己长了出来。answerSeq 递增作废旧流，
    // abort 直接把它掐掉。
    //
    // 先把已有的答案存下来：上一条流被 abort 了，但它已经写出来的部分还是
    // 读者花时间等来的，不能随手丢。
    rememberExchange()
    answerSeq++
    answerAbort?.abort()
    answerAbort = null
    // loading 不在重置清单里，于是「提问中重开面板」之后旧 submit 的 finally
    // 因 answerSeq 已变而跳过，loading 永远停在 true —— 按钮再也不能点了。
    loading.value = false
    userStopped.value = false
    scopeStale.value = false
    resetDeltas()
    // 重开是一次新的阅读：跟随从头算。上一条的位置不该带过来 ——
    // 面板会还回上一条答案（restored），而那条不参与跟随。
    resetFollow()
    history.value = []
    // 未完成的尝试跟着上一轮面板走：重开是一次新的阅读，把旧半截堆在新的
    // 提问上面，读起来像是这个新问题的答案。
    previousAttempts.value = []
    previousAttemptSeq.value = 0
    askedQuestion.value = ''
    result.value = ''
    error.value = ''
    errorPermission.value = null
    question.value = ''
    context.value = ''
    provider.value = null
    noProvider.value = false
    providerLoadFailed.value = false
    providerPermission.value = null
    showRawContext.value = false
    copied.value = false
    elapsedMs.value = null
    answerModel.value = ''
    void loadProvider()
    // 预填优先于「还回上一条」：一个带着问题进来的入口，它带来的问题是
    // 读者此刻想问的，而上一条是他上一次问的。两者只能留一个。
    if (ai.prefill) {
      question.value = ai.prefill
      restored.value = false
      ai.prefill = null
    } else {
      // 清完之后把上一条还回来（模式相同时）。
      restoreExchange()
    }
  },
)

/**
 * 流式答案按帧合批。
 *
 * 每个 delta 都重解析整篇 markdown、重建整棵 vnode 树，而答案在几十秒里
 * 一直变长 —— 近似 O(n²)。实测（400 段 delta）：一个 674ms 的长任务。
 * 缓冲 delta、每帧 flush 一次，解析次数从「每 delta 一次」降到「每帧一次」。
 */
let deltaBuffer = ''
let flushHandle = 0

function flushDeltas(mine: number): void {
  if (flushHandle) { cancelAnimationFrame(flushHandle); flushHandle = 0 }
  if (mine !== answerSeq) { deltaBuffer = ''; return }
  if (!deltaBuffer) return
  result.value += deltaBuffer
  deltaBuffer = ''
  // 导出按钮在别处读 store 里的这一份 —— 它必须与屏幕上的答案一致。
  rememberAnswer()
}

function onDelta(text: string, mine: number): void {
  if (mine !== answerSeq) return
  deltaBuffer += text
  if (flushHandle) return
  flushHandle = requestAnimationFrame(() => {
    flushHandle = 0
    flushDeltas(mine)
  })
}

/** 新的一次提问/重开/关闭：缓冲属于上一条流，不能留给下一条。 */
function resetDeltas(): void {
  if (flushHandle) { cancelAnimationFrame(flushHandle); flushHandle = 0 }
  deltaBuffer = ''
}

async function submit(): Promise<void> {
  // Keep the previous completed answer as conversation context. A failed or
  // reader-stopped partial answer is not a completed turn; retry keeps it.
  if (result.value && askedQuestion.value && !error.value && !userStopped.value) {
    history.value = [...history.value, {
      question: askedQuestion.value, answer: result.value,
    }].slice(-HISTORY_MAX_TURNS)
  }
  // 新提交就是新答案：上一条已经让位，「还回来的」标记跟着消失。
  restored.value = false
  lastExchange.value = null
  previousAttempts.value = []
  previousAttemptSeq.value = 0
  result.value = ''
  answerModel.value = ''
  elapsedMs.value = null
  ai.setLastAnswer('', '')
  await runRequest()
}

/**
 * 「重试」—— 与新提交的区别只有一条：上一次**没跑完**的那段不能丢。
 *
 * 但它也**不能**留在 `result` 里：`runRequest` 不清空 `result`，于是新答案
 * 的 delta 直接接在半截旧答案后面，屏幕上就是「旧半截 + 新完整」粘成一段。
 * 三件事同时错：
 *
 * - 读者读到的是一句从没被模型说出来的话；
 * - 导出报告（`ai.setLastAnswer`）把这段带走 —— 报告是拿去做决定的；
 * - 角标坐标系已经换了（`sentExcerpt` 重拍），旧半截里的行号指向错行。
 *
 * 所以旧段**离开**当前答案、摆进 `previousAttempts`（界面上单开一块，标明
 * 是未完成的尝试），新答案从零开始。旧段的行号不给角标：那份片段的坐标系
 * 已经不在屏上了。
 */
async function retry(): Promise<void> {
  if (result.value) {
    previousAttemptSeq.value += 1
    previousAttempts.value = [
      ...previousAttempts.value,
      { seq: previousAttemptSeq.value, text: result.value },
    ].slice(-PREVIOUS_ATTEMPTS_MAX)
  }
  result.value = ''
  answerModel.value = ''
  elapsedMs.value = null
  ai.setLastAnswer('', '')
  await runRequest()
}

/**
 * 发一次请求 —— submit() 和「重试」共用。
 *
 * 抽出来是因为这两条路径对已有内容的处理**不一样**：新提交要清空，重试要
 * 保留。ask 模式是流式的，一次跑几十秒，中途超时或网络抖动时答案已经写出
 * 了一部分 —— 重试如果从头清空，读者就丢了那段已经花钱等来的内容。所以
 * `runRequest` 不动 `result`，由调用方决定（`retry()` 把它挪进
 * `previousAttempts` 再清空）。
 */
async function runRequest(): Promise<void> {
  // 没有可用的 provider：说「还没配」，不发请求。重试路径上它也会出现 ——
  // provider 是异步拉回来的，面板开着时它可能被删掉。
  const p = provider.value
  if (!p) {
    noProvider.value = true
    return
  }
  const defaultQuestion = isNodeTarget.value
    ? t('ai.nodeAnalyzePrompt')
    : isResourceTarget.value
      ? t('ai.resourceAnalyzePrompt')
      : isPodFactsTarget.value ? t('ai.podFactsAnalyzePrompt') : t('ai.analyzePrompt')
  const asked = question.value.trim() || defaultQuestion
  askedQuestion.value = asked
  const historyPayload = history.value.slice(-HISTORY_MAX_TURNS)
  const mine = ++answerSeq
  answerTargetKey.value = currentTargetKey.value
  answerAbort?.abort()
  const controller = new AbortController()
  answerAbort = controller
  userStopped.value = false
  resetDeltas()
  // 锁定引用坐标：从这一刻起，角标说的是**这份**片段的行号。
  sentExcerpt.value = logExcerpt.value.text
  // 上一次的遮蔽信息不属于这一次。
  maskedLines.value = {}
  redactedCount.value = 0
  lineTruncated.value = false
  collapsed.value = []
  denoisedCount.value = 0
  budgetDropped.value = 0
  retrievalUnreadablePods.value = []
  retrievalSkippedPods.value = []
  retrievalScanDropped.value = 0
  retrievalBudgetDropped.value = 0
  // 上一次的取证证据不属于这一次。
  retrievalLines.value = []
  retrievalScope.value = { query: '', namespace: '', since: '', until: '', podsRead: 0, podsTotal: 0 }
  // 上一次的用量不属于这一次（`null` = 这次还没读到，不是 0）。
  usage.value = { inputTokens: null, outputTokens: null }
  // 只有非流式那两条会 arm（见 ASK_TIMEOUT_MS）；流式的超时是空闲看门狗，
  // 在 `readSSE` 里。
  let disarmDeadline: (() => void) | null = null
  loading.value = true
  error.value = ''
  errorPermission.value = null
  rejected.value = false
  forbidden.value = false
  truncated.value = false
  const started = Date.now()
  try {
    // 证据有两种形态，走**同一条**通路：日志行进 log_lines，非日志的证据
    // （事件原文、节点快照）进 context。后端按「有没有 context」选提示词，
    // 而两份证据都在时以日志为主体、context 为附加段落。
    //
    // 流式：几百行日志的分析经常跑过 45s 的后端硬超时，整包 JSON 意味着
    // 超时即全丢；流式至少保住已写出的部分。
    const podReq = ai.pod
    if (!podReq) {
      error.value = t('ai.analyzeFailed')
      return
    }
    // 工作负载目标却没说是哪个 kind：拒绝发，不默默按 Pod 那一档发。
    //
    // 不传 `target_kind` 时后端会把 prompt 头写成 `# Pod: ns/web` —— 几个副本的
    // 聚合行被说成同一个进程的输出，而这正是 `target_kind` 要消除的那句假话。
    // 宁可让读者看到一句「分析失败」，也不给模型一句假话。
    if (isWorkloadTarget.value && !podReq.workloadKind) {
      error.value = t('ai.analyzeFailed')
      return
    }
    // 节点走**另一条路**：证据由后端组装（节点事实清单），前端不拼。
    //
    // 前端拼的那份会与节点页看到的判定对不上 —— 而节点级提问的全部意义
    // 就是「模型看到的与读者看到的是同一件事」。
    if (isNodeTarget.value) {
      disarmDeadline = armDeadline(() => controller.abort())
      const res = await submitNode({
        cluster: cluster.activeCluster,
        name: podReq.name,
        providerId: p.id,
        question: asked,
        signal: controller.signal,
        history: historyPayload,
        // 取证是跨 Pod 的，而节点本身不属于任何命名空间 —— 所以这里没有
        // 可推断的命名空间，`retrievalRequest` 是 undefined（面板上那枚开关
        // 也不渲染，见 `canRetrieve`）。
        retrieval: retrievalRequest.value,
      })
      if (mine !== answerSeq) return
      // 节点这条不是流式的 —— 一次拿回完整答案，直接写进结果。
      result.value = res.answer
      answerModel.value = res.model
      applyRetrievalEvidence(res)
      if (res.truncated) {
        truncated.value = true
        error.value = t('ai.streamTruncatedByLength')
      }
      usage.value = {
        inputTokens: res.inputTokens ?? null,
        outputTokens: res.outputTokens ?? null,
      }
      elapsedMs.value = Date.now() - started
      rememberAnswer()
      return
    }
    // 资源目标：后端在提交时重新实时读集群组装事实，前端只发问题与范围。
    if (isResourceTarget.value) {
      if (!podReq.resourceKind) {
        error.value = t('ai.analyzeFailed')
        return
      }
      disarmDeadline = armDeadline(() => controller.abort())
      const res = await submitResource({
        cluster: cluster.activeCluster,
        namespace: podReq.namespace,
        kind: podReq.resourceKind,
        name: podReq.name,
        providerId: p.id,
        question: asked,
        scope: podReq.scope ?? '',
        signal: controller.signal,
        history: historyPayload,
        retrieval: retrievalRequest.value,
      })
      if (mine !== answerSeq) return
      result.value = res.answer
      answerModel.value = res.model
      redactedCount.value = res.redactedCount
      applyRetrievalEvidence(res)
      if (res.truncated) {
        truncated.value = true
        error.value = t('ai.streamTruncatedByLength')
      }
      usage.value = {
        inputTokens: res.inputTokens,
        outputTokens: res.outputTokens,
      }
      elapsedMs.value = Date.now() - started
      rememberAnswer()
      return
    }
    const evidenceCb = (info: AnalyzeEvidence) => {
      if (mine !== answerSeq) return
      // 首帧到了：流已经活着，总时长上限让位给空闲看门狗。
      disarmDeadline?.()
      maskedLines.value = info.maskedLines
      redactedCount.value = info.redactedCount
      collapsed.value = info.collapsed ?? []
      denoisedCount.value = info.denoisedCount ?? 0
      budgetDropped.value = info.budgetDropped ?? 0
      lineTruncated.value = info.lineTruncated ?? false
      applyRetrievalEvidence(info)
    }
    /** `usage` 帧到了：读到就是读到，`null` 原样留（没读到 ≠ 0）。 */
    const usageCb = (u: { inputTokens: number | null; outputTokens: number | null }) => {
      if (mine !== answerSeq) return
      usage.value = u
    }
    // `truncated` 帧到了：答案在 max_tokens 处被截断。它不是故障，而是对
    // 答案完整性的边界声明 —— 截断的结论不能看起来像完整结论。
    const truncatedCb = () => {
      if (mine !== answerSeq) return
      truncated.value = true
      error.value = t('ai.streamTruncatedByLength')
    }
    // Pod 事实这条路：证据由后端读集群组装（判定 / 容器状态与重启 /
    // conditions / 事件原文），前端**一个字节的证据都不发**。
    //
    // 它与节点、资源两条同构，差别是流式的 —— Pod 事实里带着事件原文，
    // 一次分析经常跑过后端的硬超时，整包 JSON 意味着超时即全丢。
    if (isPodFactsTarget.value) {
      disarmDeadline = armDeadline(() => controller.abort())
      await submitPodFacts({
        cluster: cluster.activeCluster,
        namespace: podReq.namespace,
        name: podReq.name,
        providerId: p.id,
        question: asked,
        scope: podReq.scope ?? '',
        signal: controller.signal,
        history: historyPayload,
        retrieval: retrievalRequest.value,
        onDelta: (text) => { disarmDeadline?.(); onDelta(text, mine) },
        onEvidence: evidenceCb,
        onUsage: usageCb,
        onTruncated: truncatedCb,
      })
      flushDeltas(mine)
      if (mine !== answerSeq) return
      answerModel.value = p.model
      elapsedMs.value = Date.now() - started
      rememberAnswer()
      return
    }
    const excerptLines = logExcerpt.value.text
      ? logExcerpt.value.text.split('\n')
      : []
    // 首帧之前按总时长掐（后端一个字节都没发出来 = 它卡在组装证据或读
    // provider 上），首帧一到就撤（见 evidenceCb / onDelta）。
    disarmDeadline = armDeadline(() => controller.abort())
    if (isSnippetTarget.value) {
      await aiApi.analyzeSnippetStream(
        p.id,
        excerptLines,
        asked,
        effectiveScope.value,
        (text) => { disarmDeadline?.(); onDelta(text, mine) },
        controller.signal,
        podReq.context,
        podReq.contextIsUserSupplied ?? true,
        evidenceCb,
        historyPayload,
        usageCb,
        truncatedCb,
        explicitSelection.value,
        // 粘贴的片段不属于任何 Pod —— 取证的命名空间由读者在面板上填。
        retrievalRequest.value,
      )
    } else {
      await aiApi.analyzeStream(
        cluster.activeCluster,
        podReq.namespace,
        podReq.name,
        p.id,
        // 空日志时不能发 `['']` —— 那是给模型的一句「有一行日志，内容是空
        // 的」。事件提问的证据在 context 里，log_lines 要真的为空。
        excerptLines,
        asked,
        effectiveScope.value,
        (text) => { disarmDeadline?.(); onDelta(text, mine) },
        controller.signal,
        podReq.context,
        podReq.contextIsUserSupplied ?? true,
        evidenceCb,
        // 工作负载的聚合行 —— 不传就是 Pod 那一档，prompt 头会说成同一个
        // 进程的输出。
        targetKind.value,
        podReq.evidenceWindow ?? '',
        historyPayload,
        usageCb,
        truncatedCb,
        // 选中 / 粘贴的行不按尾部窗口裁（两端都是）。
        explicitSelection.value,
        // 服务端取证：给了就**后端**自己去集群取这一份证据。
        retrievalRequest.value,
      )
    }
    // 流的最后一段不能留在缓冲里等下一帧 —— 答案已经写完了。
    flushDeltas(mine)
    if (mine !== answerSeq) return
    answerModel.value = p.model
    elapsedMs.value = Date.now() - started
    rememberAnswer()
  } catch (e: any) {
    if (mine !== answerSeq) return
    // fetch 断掉是 AbortError，axios 断掉是 CanceledError —— 同一个动作。
    const aborted = e?.name === 'AbortError' || e?.name === 'CanceledError' || e?.code === 'ERR_CANCELED'
    if (aborted) {
      // 读者自己按了「停止」：那不是失败，也不用报错。
      if (!userStopped.value) {
        // 首帧之前超时，**开着服务端取证时**后端要先读全命名空间的 Pod 日志
        // —— 卡住的可能是集群读取，不是模型。一律说「模型没有在时限内返回」
        // 会把读者引向模型 Key / 服务商，而该查的是 K8s。
        error.value = retrievalRequest.value
          ? t('ai.askTimeoutWithRetrieval')
          : t('ai.askTimeout')
      }
    } else {
      // 后端的 detail 在权限拒绝时是一个对象
      // （{code, permission, message}）——直接塞进界面会渲染出原始 JSON。
      const { status, message, permission } = readApiError(e)
      errorPermission.value = permission
      forbidden.value = status === 403
      if (status === 422) {
        // 请求本身被拒（payload 超了 DTO 上限）—— 重发同样的载荷必然再 422。
        // 所以既不给「重试」（`canRetry` 读 `rejected`），也不亮 FastAPI 的
        // 英文校验片段（「String should have at most 8000 characters」读者
        // 无从知道是哪条字段、也不知道下一步该做什么）。
        rejected.value = true
        error.value = t('ai.askRejected')
      } else if (e?.code === 'ECONNABORTED') {
        error.value = t('ai.askTimeout')
      } else if (isFetchNetworkError(e)) {
        // fetch 的网络层失败 reject TypeError，message 是浏览器引擎原文
        // （"Failed to fetch"）—— 中文界面不亮它，说「连不上后端」
        // （08-P2-2）。
        error.value = t('state.networkError')
      } else if ((e as Error)?.name === 'StalledStreamError') {
        // 连接还开着，但一个字节都不来了（空闲看门狗掐的）。答案同样可能只
        // 写了一半 —— 与截断是同一种边界声明。
        truncated.value = true
        error.value = t('ai.streamStalled')
      } else if ((e as Error)?.name === 'TruncatedStreamError') {
        // 流被代理干净地掐断：答案可能只写了一半，而屏幕上看起来像完整的
        // —— 必须说出来（08-P2-1）。用 status 不用 alert：答案还在，这是
        // 对它的边界声明，不是新故障。
        truncated.value = true
        error.value = t('ai.streamTruncated')
      } else {
        rejected.value = false
        error.value = message ?? e?.message ?? (status ? `HTTP ${status}` : t('ai.analyzeFailed'))
      }
    }
  } finally {
    disarmDeadline?.()
    if (mine === answerSeq) {
      loading.value = false
      answerAbort = null
    }
  }
}

onUnmounted(() => {
  answerAbort?.abort()
  resetDeltas()
})

/**
 * ⌘/Ctrl + Enter 提交。
 *
 * 输入法组合期间按的 Enter 是「上屏」，不是「提交」—— 中文用户打一个带
 * 从句的问题时，⌘Enter 可能在组词中途被按到，直接把半截拼音发了出去
 * （而这个问题要跑几十秒、花模型的钱）。
 */
function onQuestionKeydown(e: KeyboardEvent): void {
  if (isComposingEvent(e)) return
  if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
    e.preventDefault()
    void submit()
  }
}

/** 读者按「停止」：掐掉在飞的请求，不等它跑完。 */
function stop(): void {
  userStopped.value = true
  answerAbort?.abort()
}

/**
 * 这次失败值不值得一个「重试」按钮。
 *
 * 两种失败不能给：
 *   - 权限拒绝（403）：重试不会授予权限。同一条规则已经守在日志面板、
 *     Pod 列表、事件页上，而这个面板的权限拒绝还是裸文字。
 *   - 读者自己按了「停止」：那是他要的结果，不是失败（`userStopped` 为真
 *     时 `error` 甚至是空的，所以这一条其实是防御性的）。
 *
 * 另外：上下文过期（`scopeStale`）时也不能重试 —— 重试会把旧证据配新范围，
 * 而面板已经停掉提交并说清原因了。
 *
 * 工作负载目标缺 `workloadKind` 时同样不能重试：`runRequest` 每次都拒绝发，
 * 重试按下去只会再失败一次。「分析失败」后面的重试按钮在这里是空头承诺。
 */
const canRetry = computed(() =>
  !!error.value && !errorPermission.value && !userStopped.value && !scopeStale.value
  && !rejected.value
  && !forbidden.value
  && !(isWorkloadTarget.value && !ai.pod?.workloadKind),
)

/**
 * 读者按了「停止」，而屏幕上已经有一段答案 —— 那段是**半截**的。
 *
 * 只在真的有答案时说：按停止时一个字都还没写出来的话，屏幕上本来就是空的，
 * 「下面的答案只写到一半」会指向一个不存在的东西。
 *
 * `loading` 也得为假：abort 之后 `finally` 才把它清掉，中间有一帧 `loading`
 * 还是 true 而 `userStopped` 已经是 true —— 那一帧不能把声明提前画出来
 * （那时流还在写）。
 */
const stoppedWithPartialAnswer = computed(() =>
  userStopped.value && !loading.value && result.value !== '',
)

// 关面板要真的停掉在飞的请求 —— 注释一直这么写，但 watch 的是 requestId
// 而不是 open，所以「关掉」从来不会 abort，模型继续计费到超时。
watch(
  () => ai.open,
  (open) => {
    if (open) return
    // `ai.close()` is called directly from App.vue / PodDetailView /
    // AggregatedLogsView (not through the sheet's X/Esc handler), so saving
    // the current answer here keeps it across every close path.
    rememberExchange()
    answerSeq++
    answerAbort?.abort()
    answerAbort = null
    loading.value = false
    resetDeltas()
  },
)

async function copyAnswer() {
  try {
    await navigator.clipboard.writeText(result.value)
    copied.value = true
    toast.success(t('toast.aiAnswerCopied'))
    setTimeout(() => { copied.value = false }, 2000)
  } catch {
    toast.error(t('toast.aiAnswerCopyFailed'))
  }
}

/**
 * 证据摘要（面板上那一句人话）。
 *
 * 由**调用方**给 —— 它知道自己的证据是什么（事件原文？某个 Pod 的日志？）。
 * 面板不猜：猜出来的那句十有八九与实际发出去的东西对不上，而那正是关于
 * 「发了什么」的假话。
 */
const contextSummary = computed(() => ai.pod?.contextSummary ?? '')
const contextTakenAt = computed(() => ai.pod?.contextTakenAt ?? '')
// 可见的是绝对时刻、相对时间做 title —— 与总览「更新于」同一取舍：
// 绝对时刻是可复述的事实，相对时间只是一句关于「现在」的话。
// 不用 useRelativeTime 的全局心跳：它挂一个 30s 定时器，而面板的
// contextTakenAt 在打开那一刻就固定了，可见时刻本身不会变。
const contextTakenTitle = computed(() => {
  const iso = contextTakenAt.value
  if (!iso) return ''
  return t('ai.contextAsOfTitle', {
    stamp: dayjs(iso).format('YYYY-MM-DD HH:mm:ss'),
    rel: dayjs(iso).fromNow(),
  })
})

/**
 * 用量 —— 只有真的读到数时才有这一项。
 *
 * `null` = provider 没报，**不是 0**：后端在 provider 不报时整帧不发
 * `usage`（非流式则是 `input_tokens` / `output_tokens` 为 null），界面就
 * 整项不出现。「0 tokens」是一个我们没有依据的断言。
 */
const usageText = computed(() => {
  const input = usage.value.inputTokens
  const output = usage.value.outputTokens
  if (input === null && output === null) return ''
  return t('ai.usageNotice', {
    input: input === null ? t('ai.usageUnknown') : formatNumber(input),
    output: output === null ? t('ai.usageUnknown') : formatNumber(output),
  })
})

const answerMeta = computed(() => {
  if (!answerModel.value && elapsedMs.value === null) return ''
  const seconds = elapsedMs.value !== null ? (elapsedMs.value / 1000).toFixed(1) : '—'
  return t('ai.answerMeta', { model: answerModel.value || '—', seconds })
})

/**
 * 答案里可以被链接的 Pod 名。
 *
 * analyze 模式：当前正在分析的这个 Pod（标题里的对象）—— 模型在答案里
 * 提到它时可以点回详情页；工作负载/节点/资源与还原的旧答案不给链接。
 */
const linkablePods = computed<string[]>(() => {
  if (restored.value) return []
  const p = ai.pod
  if (!p) return []
  if (p.kind && p.kind !== 'pod') return []
  return p.namespace && p.name ? [`${p.namespace}/${p.name}`] : []
})

/**
 * 发给模型的那份日志片段 —— 让答案里的逐字引用能标出「发出去的第 N 行」。
 *
 * 和 `linkablePods` 同样的两个限制：
 *   - 只在 analyze 模式（ask 模式的上下文是集群快照，不是日志行，没有行号）
 *   - `restored` 的上一条答案不给：那份片段可能已经不在了，而上面已经挂着
 *     一条「依据可能已过时」的警告 —— 再给一个指向旧片段的行号就是自相矛盾。
 */
const citedExcerpt = computed<string>(() => {
  if (restored.value) return ''
  // 粘贴片段没有日志面板可以跳 —— 给了角标也点不到，还可能在 Pod 页上错跳。
  if (isSnippetTarget.value) return ''
  const text = sentExcerpt.value
  const keys = Object.keys(maskedLines.value)
  // 模型看到的是**遮蔽后**的那份。不把遮蔽过的行换成它看到的样子，
  // 模型引用的那句就和这里的索引对不上 —— 角标永远不会出现。
  //
  // 行数不变，所以下标仍然就是「发出去的第 N 行」。
  let lines = text.split('\n')
  for (const k of keys) {
    const i = Number(k)
    if (i >= 0 && i < lines.length) lines[i] = maskedLines.value[k]!
  }
  // 再把重复行按服务端的折叠记录折一遍 —— 模型看到的是折叠后的那份。
  lines = applyCollapse(lines, collapsed.value)
  return lines.join('\n')
})

/**
 * 与 `citedExcerpt` 同一坐标系、同一条折叠链，但**不遮蔽**。
 *
 * 给 `indexExcerpt` 做碰撞检测用：两行不同的原文（`password=hunter2` 与
 * `password=s3cret`）被遮成同一行 `password=***` 之后，模型引用的那句就同时
 * 对应两个位置 —— 无论标哪一个都可能指错。原文也重复时不算碰撞（那两行确实
 * 一模一样），只有「遮蔽后相同、原文不同」才剔除角标。
 */
const citedExcerptOrigin = computed<string>(() => {
  if (restored.value) return ''
  if (isSnippetTarget.value) return ''
  return applyCollapse(sentExcerpt.value.split('\n'), collapsed.value).join('\n')
})

/**
 * 角标指向的文本 → 要跳到的那一行。
 *
 * 角标认的是模型引用的那句（**遮蔽后**的），而日志面板里只有**原文**
 * —— 直接拿遮蔽后的文本去 `revealLine`，一行都找不到。所以遮蔽过的行
 * 反向映回原文：读者点「L42」目的是看那个位置的真实内容。
 *
 * 返回的是**发给模型的那一行**（带我们加的时间戳 / 级别 / 归属前缀），
 * 不是日志面板里的裸内容：归属前缀是「哪个副本在说话」的唯一依据，聚合日志
 * 上两个副本写出同一句话时，剥掉它就会跳到错的那一行。各消费方按自己的
 * 面板形状决定要不要剥（`stripEvidencePrefix`）。
 */
function originalLineFor(text: string): string {
  const lines = sentExcerpt.value.split('\n')
  // 先把遮蔽过的行映回「发出去的那一行」（与 `citedExcerpt` 同一条链：
  // 先遮蔽、再折叠）。模型引用的文本与折叠后的第几个元素相等，它就是
  // 第几个元素 —— 按**位置**回推，不靠去猜文本里有没有 `  (xN)`。
  const maskedLinesArr = lines.map((l, i) => maskedLines.value[String(i)] ?? l)
  const folded = applyCollapse(maskedLinesArr, collapsed.value)
  const origins = collapseOrigins(maskedLinesArr, collapsed.value)
  const needle = text.trim()
  const at = folded.findIndex((l) => l.trim() === needle)
  if (at >= 0) {
    const origin = origins[at]
    if (origin !== undefined && lines[origin] !== undefined) return lines[origin]!
  }
  // 兜底：没命中折叠后的那份（例如 restored 的旧答案，或模型引用的文本
  // 与片段对不上）。仍然只在**确实是折叠行**时才剥 `  (xN)` —— 拿一段
  // 自然以 `  (xN)` 结尾的日志去剥会把它改坏。
  const idx = folded.findIndex((l) => originalFromCollapsed(l).trim() === needle)
  if (idx >= 0 && isCollapsed(folded[idx]!)) {
    const origin = origins[idx]
    if (origin !== undefined && lines[origin] !== undefined) return lines[origin]!
  }
  return text
}
</script>

<template>
  <Sheet :open="ai.open" :modal="!inline" @update:open="onSheetOpenChange">
    <!--
      停靠时**不抢焦点**。

      面板在这一页是非模态的（无遮罩、`aria-modal` 为 null、外部元素仍可聚焦），
      而 reka 的 DialogContent 默认会把焦点移到自己的第一个可聚焦元素 —— 实测
      面板一开，`document.activeElement` 变成右上角那枚关闭 X。后果是日志面板的
      `j` / `k` / `g` 立刻失效：`useLogKeyboardShortcuts` 按焦点判定，而焦点已经
      不在日志里了 —— 「看着日志问问题」这件事正好被面板自己打断。

      `trapFocus` 一起关掉：非模态面板不该把 Tab 困在自己里面（Tab 应该能从
      面板流到日志区）。Esc 仍能关面板（`escapeKeyDown` 不受影响）。

      reka 的 FocusScope 尊重 `mountEvent.defaultPrevented`（见
      node_modules/reka-ui/dist/FocusScope/FocusScope.js 的
      dispatchMountAutoFocus），所以 `.prevent` 就够。
    -->
    <SheetContent side="right" :inline="inline"
      :close-label="t('ai.close')"
      :instant="ai.instant"
      :trap-focus="!inline"
      @open-auto-focus="(e) => { if (inline) e.preventDefault() }"
      :class="inline
        ? 'glass-panel p-0 gap-0 sm:max-w-none sm:w-[360px] !top-[var(--app-header-h)] !h-[calc(100dvh-var(--app-header-h))] !border-l !shadow-none'
        : 'glass-panel w-full sm:w-[520px] p-0 gap-0'">
      <SheetHeader class="px-4 py-3 border-b border-border">
        <SheetTitle class="flex items-center gap-2">
          <BotIcon :size="18" />
          {{ isNodeTarget
            ? t('ai.nodeAnalysisTitle')
            : isResourceTarget
              ? t('ai.resourceAnalysisTitle')
              : isPodFactsTarget
                ? t('ai.podFactsTitle')
                : (isSnippetTarget
                  ? t('ai.snippetTitle')
                  : (isWorkloadTarget
                    ? t('ai.workloadAnalysisTitle')
                    : (ai.pod?.context && !ai.pod?.logContent
                      ? t('ai.eventsTitle')
                      : t('ai.logAnalysisTitle')))) }}
        </SheetTitle>
        <SheetDescription>
          {{ isNodeTarget
            ? t('ai.nodeAnalysisDescription')
            : isResourceTarget
              ? t('ai.resourceAnalysisDescription')
              : isPodFactsTarget
                ? t('ai.podFactsDescription')
                : (isSnippetTarget
                  ? t('ai.snippetDescription')
                  : (isWorkloadTarget
                    ? t('ai.workloadAnalysisDescription')
                    : (ai.pod?.context && !ai.pod?.logContent
                      ? t('ai.eventsDescription')
                      : t('ai.logAnalysisDescription')))) }}
        </SheetDescription>
      </SheetHeader>

      <!--
        数据流向告知。放在标题正下方、输入框之上 —— 读者点「提问」之前
        就该看到内容要去哪，而不是答完才知道。

        三种情况分开说，因为它们的严重程度不同：
          本机 / 内网   —— 不会离开你的网络
          外部地址      —— 会离开集群
          默认路由      —— 走 LiteLLM 的默认端点，通常是厂商的公开 API
      -->
      <div
        v-if="provider"
        class="flex items-start gap-2 border-b border-border bg-muted/40 px-4 py-2 text-xs"
      >
        <ArrowRightLeft :size="13" :stroke-width="1.75" class="mt-0.5 shrink-0 text-muted-foreground" aria-hidden="true" />
        <p class="text-muted-foreground">
          <!--
            内容源是**两种**：日志片段与事件原文。

            事件入口（「问 AI：这些事件」）发出去的是 Pod 事件原文
            （reason / message / 次数 / 时间）—— 事件 message 里可能带镜像
            名、内部对象名（2026-12-12 八维度审查 08-P1-2：披露说「集群概
            况」，实发事件原文，是关于数据流向的假话）。
          -->
          <template v-if="isNodeTarget">{{ t('ai.sendsNodeFactsTo') }}</template>
          <template v-else-if="isResourceTarget">{{ t('ai.sendsResourceFactsTo') }}</template>
          <template v-else-if="isPodFactsTarget">{{ t('ai.sendsPodFactsTo') }}</template>
          <template v-else-if="sendsBothKinds">{{ t('ai.sendsBothTo') }}</template>
          <template v-else-if="sendsEventContent">{{ t('ai.sendsEventsTo') }}</template>
          <template v-else-if="isSnippetTarget">{{ t('ai.sendsSnippetTo') }}</template>
          <template v-else-if="sendsRawContent && isWorkloadTarget">{{ t('ai.sendsWorkloadLogsTo') }}</template>
          <template v-else-if="sendsRawContent">{{ t('ai.sendsLogsTo') }}</template>
          <template v-else>{{ t('ai.sendsContextTo') }}</template>
          <!--
            &nbsp;：Vue 会把模板里换行之间的纯空白节点删掉，
            名字和模型名会粘成一坨「我的内网模型qwen2.5-72b」。

            **模型名只在名字没提它的时候显示。** 常见的命名是「本地
            Ollama (qwen3:8b)」—— 名字里已经带了模型名，于是这一句读成
            「本地 Ollama (qwen3:8b) qwen3:8b」，同一个串说了两遍。

            读者起名字时把模型名写进去是自然的事（那是区分几个 provider
            的最快办法），界面不该因此把它念两遍。
          -->
          <span class="font-medium text-foreground">{{ provider.name }}&nbsp;</span>
          <span v-if="modelNotInName" class="font-mono">{{ provider.model }}</span>
          <template v-if="endpoint.local">
            <template v-if="endpoint.host">
              {{ t('ai.endpointLocal', { host: endpoint.host }) }}
            </template>
            <template v-else>
              {{ t('ai.endpointLocalNoAddress') }}
            </template>
          </template>
          <template v-else-if="endpoint.defaultRoute">
            {{ t('ai.endpointDefaultRoute') }}
          </template>
          <template v-else>
            {{ t('ai.endpointExternal', { host: endpoint.host }) }}
          </template>
          <!--
            排在这里的原因：上一句刚说完「内容会发到外面」，紧接着说
            「发之前会蔽掉凭据」—— 两件事是同一个决定的而面。

            只在真的会发原文的时候说：节点那条不发日志（也没有凭据）。
          -->
          <span v-if="sendsRawContent || sendsEventContent || sendsBothKinds || isResourceTarget || isPodFactsTarget" class="block mt-0.5">
            {{ t('ai.redactsCredentials') }}
          </span>
        </p>
      </div>

      <!--
        滚动区外面套一层 `relative`：里面的「跳到最新」按钮要相对**滚动
        区**定位（不是相对面板），否则它在长答案里会停在面板的中间，而读
        者要的是「回到正在写的那一段」。
      -->
      <div class="relative flex-1 min-h-0 flex">
      <div
        ref="scrollerEl"
        class="flex-1 overflow-auto p-4 space-y-4"
        @scroll="onScrollerScroll"
      >
        <!--
          「还没配模型」是**状态**，不是错误。

          原来它是一条琥珀告警（role="alert"）：把「还没做」画成「出错了」，
          而凌晨三点的读者会以为是自己操作失败。而它是全新安装打开这个面板
          时看到的第一样东西 —— 按峰终定律，「并告诉你为什么」这句承诺的
          最后一次印象不该是一条配置警告。

          所以它现在是中性的，并说清配好之后能得到什么（PRODUCT.md 里写
          的那两种问题），然后只给一个动作。告警色只留给真出了错的时刻。
        -->
        <div
          v-if="providerLoadFailed"
          class="flex items-start gap-2 rounded-md border border-border bg-muted/40 px-3 py-2 text-xs"
          role="alert"
        >
          <Bot :size="14" :stroke-width="1.75" class="mt-px shrink-0 text-muted-foreground" />
          <span class="leading-relaxed">
            <span class="font-medium text-foreground">{{ t('ai.providerLoadFailed') }}</span>
            <span class="block mt-1 text-muted-foreground">{{ t('ai.providerLoadFailedHint') }}</span>
            <button
              type="button"
              data-reload-providers
              class="mt-1 inline-flex items-center min-h-6 underline underline-offset-2 text-foreground rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              @click="reloadProviders"
            >{{ t('ai.providerReload') }}</button>
          </span>
        </div>
        <div
          v-else-if="noProvider"
          class="flex items-start gap-2 rounded-md border border-border bg-muted/40 px-3 py-2 text-xs"
          role="status"
        >
          <Bot :size="14" :stroke-width="1.75" class="mt-px shrink-0 text-muted-foreground" />
          <span class="leading-relaxed">
            <span class="font-medium text-foreground">{{ t('ai.noProvider') }}</span>
            <span class="block mt-1 text-muted-foreground">{{ t('ai.noProviderHint') }}</span>
            <router-link to="/ai" class="mt-1 inline-block underline underline-offset-2 text-foreground">{{ t('ai.askConfigure') }}</router-link>
          </span>
        </div>

        <!--
          没权限读 provider：不是「还没配模型」，也不该把读者指向一个
          他同样进不去的设置页。
        -->
        <div
          v-else-if="providerPermission"
          class="flex items-start gap-2 rounded-md border border-warning-border bg-warning-bg px-3 py-2 text-xs text-warning"
          role="alert"
        >
          <AlertTriangle :size="14" :stroke-width="1.75" class="mt-px shrink-0" />
          <span>{{ t('ai.askAdmin', { permission: providerPermission }) }}</span>
        </div>

        <template v-if="ai.pod">
          <div
            v-if="ai.pod.previewError"
            class="flex items-start gap-2 rounded-md border border-warning-border bg-warning-bg px-3 py-2 text-xs text-warning"
            role="alert"
          >
            <AlertTriangle :size="14" :stroke-width="1.75" class="mt-px shrink-0" />
            <span>{{ ai.pod.previewError }}</span>
          </div>
          <!--
            没权限读这个 Pod 的日志：说「没权限」，不说「最近 0 行」。
            后者是关于这个 Pod 的一句假事实，而读者会据此去做别的检查。
          -->
          <div
            v-if="ai.pod.logPermission"
            class="flex items-start gap-2 rounded-md border border-warning-border bg-warning-bg px-3 py-2 text-xs text-warning"
            role="alert"
          >
            <AlertTriangle :size="14" :stroke-width="1.75" class="mt-px shrink-0" />
            <span>{{ t('ai.askAdmin', { permission: ai.pod.logPermission }) }}</span>
          </div>
          <div v-else-if="!isNodeTarget && !isEventTarget && !isResourceTarget && !isPodFactsTarget">
            <!--
              发出去多少 —— 读者自己选。

              这个面板的主打承诺是「内容发到哪里」，而「发出去多少」同样是读者
              的决定：日志里有敏感内容时他想少发，找三小时前那次 OOMKilled 时他
              想多发。三档，写进个人偏好。
            -->
            <div class="mb-2 flex items-center gap-2">
              <h3 class="text-xs font-semibold text-muted-foreground label-caps">
                {{ t(excerptLabelKey, { count: logExcerpt.chars, lines: logExcerpt.lines }) }}
              </h3>
              <div
                class="ml-auto inline-flex items-center rounded-md border border-border p-0.5"
                role="group"
                :aria-label="t('ai.excerptSizeLabel')"
              >
                <button
                  v-for="n in EXCERPT_OPTIONS"
                  :key="n"
                  type="button"
                  :aria-pressed="excerptLines === n"
                  :class="cn(
                    'inline-flex items-center justify-center min-h-6 px-2 rounded-sm text-xs tabular-nums transition-colors ease-app dur-fast',
                    'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 focus-visible:ring-offset-background',
                    excerptLines === n
                      ? 'bg-foreground text-background dark:bg-accent dark:text-accent-foreground'
                      : 'text-muted-foreground hover:text-foreground',
                  )"
                  @click="excerptLines = n"
                >{{ n }}</button>
              </div>
            </div>
            <p
              v-if="effectiveScope"
              class="mb-1.5 text-xs font-mono text-muted-foreground"
            >{{ t('ai.scopeLabel') }} {{ effectiveScope }}</p>
            <pre tabindex="0" class="text-xs font-mono leading-relaxed bg-muted p-3 rounded-md overflow-auto max-h-[240px] whitespace-pre focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">{{ logExcerpt.text }}</pre>
          </div>
          <!--
            非日志的证据（事件原文、节点快照）。

            **它不能塞进日志片段那一栏。** 事件记录带 reason/message/次数/
            时间，不是「一行一条日志」—— 塞进去会让模型按日志的读法去读它，
            把 `Warning OOMKilled` 当成一行应用输出。
          -->
          <div v-if="isPodFactsTarget">
            <!--
              这条路**没有可摆的预览**：证据在提交那一刻才由后端读集群组装
              （Pod 判定 / 每个容器的 state·reason·重启次数·started_at /
              conditions / 这个 Pod 的事件原文）。

              不摆一个「打开时的快照」：那份快照会与提交时的事实对不上，而
              「模型看到的与读者看到的是同一件事」正是这条路存在的理由。
            -->
            <h3 class="text-xs font-semibold text-muted-foreground mb-2 label-caps">
              {{ t('ai.podFactsLabel') }}
            </h3>
            <p class="text-base text-foreground mb-1.5">
              {{ t('ai.podFactsNoPreview') }}
            </p>
            <p v-if="effectiveScope" class="text-xs font-mono text-muted-foreground">
              {{ t('ai.scopeLabel') }} {{ effectiveScope }}
            </p>
          </div>
          <div v-else-if="isResourceTarget || isNodeTarget">
            <h3 class="text-xs font-semibold text-muted-foreground mb-2 label-caps">
              {{ isResourceTarget ? t('ai.resourceFactsLabel') : t('ai.nodeFactsLabel') }}
            </h3>
            <p v-if="contextSummary" class="text-base text-foreground mb-1.5">
              {{ contextSummary }}
            </p>
            <p
              v-if="contextTakenAt"
              class="text-xs text-muted-foreground tabular-nums mb-1.5"
              :title="contextTakenTitle"
            >{{ t('ai.contextAsOf', { time: dayjs(contextTakenAt).format('HH:mm:ss') }) }}</p>
            <pre tabindex="0" class="text-xs font-mono bg-muted p-3 rounded-md overflow-auto max-h-[240px] whitespace-pre-wrap focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">{{ ai.pod.context }}</pre>
          </div>
          <div v-else-if="ai.pod?.context">
            <h3 class="text-xs font-semibold text-muted-foreground mb-2 label-caps">
              {{ t('ai.contextEvidenceLabel') }}
            </h3>
            <p v-if="contextSummary" class="text-base text-foreground mb-1.5">
              {{ contextSummary }}
            </p>
            <p
              v-if="contextTakenAt"
              class="text-xs text-muted-foreground tabular-nums mb-1.5"
              :title="contextTakenTitle"
            >{{ t('ai.contextAsOf', { time: dayjs(contextTakenAt).format('HH:mm:ss') }) }}</p>
            <pre tabindex="0" class="text-xs font-mono bg-muted p-3 rounded-md overflow-auto max-h-[240px] whitespace-pre-wrap focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">{{ ai.pod.context }}</pre>
          </div>
          <!--
            服务端取证。

            **它是「证据从哪来」的第二条路**，与上面的日志片段并列：
            片段是「屏幕上这几行」（同一个 Pod 的），取证是「后端按我给的
            条件去集群取的」（可以是别的 Pod、别的时间段）。

            **默认关** —— 不打开它，请求与以前逐字不变。打开它之后，读者
            给的是**条件**，不是内容：模型不参与决定检索什么。
          -->
          <!--
            命名空间输入框**在** `canRetrieve` 那道门**外面**。

            节点与粘贴片段没有可推断的命名空间，而那道门恰恰要求有命名空间 ——
            把输入框放在门里面就是死锁：读者永远填不了，开关也永远不出现。
          -->
          <div v-if="retrievalNamespaceEditable" class="rounded-md border border-border bg-muted/30 p-2.5">
            <label
              for="ai-retrieval-namespace"
              class="text-xs text-muted-foreground mb-1 block"
            >{{ t('ai.retrievalNamespaceLabel') }}</label>
            <Input
              id="ai-retrieval-namespace"
              v-model="retrievalNamespaceOverride"
              :placeholder="t('ai.retrievalNamespacePlaceholder')"
              :aria-label="t('ai.retrievalNamespaceLabel')"
            />
            <p class="text-xs text-muted-foreground mt-1">
              {{ t('ai.retrievalNamespaceHint') }}
            </p>
          </div>
          <div
            v-if="canRetrieve"
            class="rounded-md border border-border bg-muted/30 p-2.5"
          >
            <button
              type="button"
              class="w-full flex items-center gap-2 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring rounded-sm"
              :aria-expanded="retrievalOn"
              aria-controls="ai-retrieval-fields"
              @click="retrievalOn = !retrievalOn"
            >
              <ChevronRight
                v-if="!retrievalOn"
                class="size-3.5 shrink-0 text-muted-foreground"
                :class="'transition-transform ease-app dur-fast'"
              />
              <ChevronDown
                v-else
                class="size-3.5 shrink-0 text-muted-foreground"
                :class="'transition-transform ease-app dur-fast'"
              />
              <span class="text-xs font-semibold text-foreground label-caps">
                {{ t('ai.retrievalLabel') }}
              </span>
              <span class="text-xs text-muted-foreground">
                {{ retrievalOn ? t('ai.retrievalOn') : t('ai.retrievalOff') }}
              </span>
            </button>

            <div
              v-if="retrievalOn"
              id="ai-retrieval-fields"
              class="mt-2.5 space-y-2"
            >
              <p class="text-xs text-muted-foreground">
                {{ t('ai.retrievalHint') }}
              </p>
              <div class="grid gap-2 sm:grid-cols-2">
                <div>
                  <label
                    for="ai-retrieval-query"
                    class="text-xs text-muted-foreground mb-1 block"
                  >{{ t('ai.retrievalQueryLabel') }}</label>
                  <Input
                    id="ai-retrieval-query"
                    v-model="retrievalQuery"
                    :placeholder="t('ai.retrievalQueryPlaceholder')"
                    :aria-label="t('ai.retrievalQueryLabel')"
                  />
                </div>
                <div>
                  <label
                    for="ai-retrieval-pod"
                    class="text-xs text-muted-foreground mb-1 block"
                  >{{ t('ai.retrievalPodLabel') }}</label>
                  <Input
                    id="ai-retrieval-pod"
                    v-model="retrievalPod"
                    :placeholder="t('ai.retrievalPodPlaceholder')"
                    :aria-label="t('ai.retrievalPodLabel')"
                  />
                </div>
              </div>
              <div class="grid gap-2 sm:grid-cols-2">
                <div>
                  <label
                    for="ai-retrieval-since"
                    class="text-xs text-muted-foreground mb-1 block"
                  >{{ t('ai.retrievalSinceLabel') }}</label>
                  <Input
                    id="ai-retrieval-since"
                    v-model="retrievalSince"
                    placeholder="5m / 2h / 24h"
                    :aria-label="t('ai.retrievalSinceLabel')"
                  />
                </div>
                <div>
                  <label
                    for="ai-retrieval-until"
                    class="text-xs text-muted-foreground mb-1 block"
                  >{{ t('ai.retrievalUntilLabel') }}</label>
                  <Input
                    id="ai-retrieval-until"
                    v-model="retrievalUntil"
                    :placeholder="t('ai.retrievalUntilPlaceholder')"
                    :aria-label="t('ai.retrievalUntilLabel')"
                  />
                </div>
              </div>
              <div class="grid gap-2 sm:grid-cols-2">
                <div>
                  <label
                    for="ai-retrieval-container"
                    class="text-xs text-muted-foreground mb-1 block"
                  >{{ t('ai.retrievalContainerLabel') }}</label>
                  <Input
                    id="ai-retrieval-container"
                    v-model="retrievalContainer"
                    :placeholder="t('ai.retrievalContainerPlaceholder')"
                    :aria-label="t('ai.retrievalContainerLabel')"
                  />
                </div>
                <div>
                  <label
                    for="ai-retrieval-tail-lines"
                    class="text-xs text-muted-foreground mb-1 block"
                  >{{ t('ai.retrievalTailLinesLabel') }}</label>
                  <Input
                    id="ai-retrieval-tail-lines"
                    v-model.number="retrievalTailLines"
                    type="number"
                    min="10"
                    max="5000"
                    :aria-label="t('ai.retrievalTailLinesLabel')"
                  />
                </div>
              </div>
              <div class="pt-1">
                <label class="flex items-center gap-2 min-h-6 cursor-pointer text-xs text-muted-foreground" for="ai-retrieval-previous">
                  <input
                    id="ai-retrieval-previous"
                    v-model="retrievalPrevious"
                    type="checkbox"
                    class="h-3.5 w-3.5 rounded-sm border-input accent-foreground"
                    aria-describedby="ai-retrieval-previous-hint"
                  >
                  <span>{{ t('ai.retrievalPreviousLabel') }}</span>
                </label>
                <p id="ai-retrieval-previous-hint" class="text-xs text-muted-foreground mt-1">
                  {{ t('ai.retrievalPreviousHint') }}
                </p>
              </div>
              <p class="text-xs text-muted-foreground font-mono">
                {{ t('ai.retrievalScopeLabel') }}
                <span class="text-foreground">{{ retrievalNamespace }}</span>
              </p>
            </div>
          </div>

          <!--
            分析什么 —— 读者也可以自己定。
            默认问题（根因/异常/建议）只是 placeholder：时间段、级别、
            trace 这些“分析任意片段”的另一半，最快就是先用问题表达
            （“只看 17:42 前后那段 OOMKilled”）。留空提交 = 默认分析。
          -->
          <div>
            <label for="ai-analyze-question" class="text-xs font-semibold text-muted-foreground mb-2 block label-caps">
              {{ t('ai.askQuestionLabel') }}
            </label>
            <Textarea
              id="ai-analyze-question"
              v-model="question"
              :rows="3"
              :placeholder="questionPlaceholder"
              :aria-label="t('ai.askQuestionLabel')"
              @keydown="onQuestionKeydown"
            />
            <p class="mt-1 text-xs text-muted-foreground">{{ questionHint }}</p>
            <p
              v-if="history.length || result"
              class="mt-1 text-xs text-muted-foreground"
            >{{ t('ai.followUpSent') }}</p>
          </div>
        </template>

        <section
          v-if="history.length"
          class="space-y-2"
          :aria-label="t('ai.historyLabel')"
        >
          <details
            v-for="(turn, idx) in history"
            :key="idx"
            class="rounded-md border border-border bg-muted/30"
          >
            <summary class="cursor-pointer select-none px-2.5 py-2 text-xs font-medium text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring rounded-md">
              {{ t('ai.historyTurn', { n: idx + 1, question: turn.question }) }}
            </summary>
            <div class="border-t border-border px-2.5 py-2 text-base">
              <MarkdownAnswer :text="turn.answer" :pods="linkablePods" />
            </div>
          </details>
        </section>

        <!--
          之前**没跑完**的尝试各自写出来的半截答案。

          它们**不是**当前答案的一部分：新答案从零开始写，所以两段绝不粘成
          一段（那样读者会读到一句模型从没说出来的话，导出报告也会带走它，
          而角标坐标系已经换了）。

          也不给角标：那些行号属于它们自己那一次发出去的片段，而那份坐标系
          已经不在屏上了 —— 一个指向错行的「证据」比没有证据更糟。

          折叠着放：读者要看的是现在这一次；旧段是他已经花钱等来的，不该丢，
          但也不该抢位置。
        -->
        <section
          v-if="previousAttempts.length"
          class="space-y-2"
          :aria-label="t('ai.previousAttemptsLabel')"
        >
          <details
            v-for="attempt in previousAttempts"
            :key="attempt.seq"
            class="rounded-md border border-border bg-muted/30"
          >
            <summary class="cursor-pointer select-none px-2.5 py-2 text-xs font-medium text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring rounded-md">
              {{ t('ai.previousAttempt', { n: attempt.seq }) }}
            </summary>
            <div class="border-t border-border px-2.5 py-2 text-base">
              <MarkdownAnswer :text="attempt.text" :pods="linkablePods" />
            </div>
          </details>
        </section>

        <div v-if="result">
          <!--
            还回来的上一条要说清它是上一条。
            实测：重开面板时上下文已经重新抓过（8 告警→7），所以上一条的依据
            可能已经过时 —— 不说清的话，读者会把一句关于旧问题的答案当成他
            现在这个问题的答案。
          -->
          <p
            v-if="restored"
            class="mb-2 rounded-md border border-warning-border bg-warning-bg px-2 py-1 text-xs text-warning"
            role="status"
          >
            {{ t('ai.restoredAnswer') }}
          </p>
          <div class="flex items-center gap-2 mb-2">
            <h3 class="text-xs font-semibold text-muted-foreground label-caps">{{ t('ai.answerLabel') }}</h3>
            <!--
              还回来的上一条要能看出来，并能主动丢掉。
              没有这个出口，读者就被锁在上一条里 —— 而他重开面板往往是因为
              想问别的。
            -->
            <button
              v-if="!loading"
              type="button"
              class="ml-auto text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background rounded-sm"
              @click="startNewQuestion"
            >
              {{ t('ai.newQuestion') }}
            </button>
          </div>
          <!--
            ponytail: 答案按 markdown 排版，但绝不走 v-html。
            LLM 的输出是不可信文本，所以这里渲染的是 @/utils/markdown 解析出来
            的树，由 MarkdownAnswer 变成元素 —— 整条路径上没有 HTML 字符串，
            注入是结构上不可能，而不是「大概没事」。
            之前是 {{ result }} 直接放在 whitespace-pre-wrap 的 div 里，模型写的
            **粗体**、- 列表、# 标题全是字符。这是产品最有说服力的那个功能，
            而答案却是整个界面上唯一像终端 dump 的地方。
          -->
          <div aria-live="polite" :aria-busy="loading">
            <MarkdownAnswer
              :text="result"
              :pods="linkablePods"
              :excerpt="citedExcerpt"
              :excerpt-origin="citedExcerptOrigin"
              :retrieval-lines="restored ? [] : retrievalLines"
              @cite="(quote) => ai.requestCite(originalLineFor(quote))"
              @cite-retrieval="onCiteRetrieval"
            />
            <span v-if="loading" class="animate-pulse" aria-hidden="true">▍</span>
          </div>
          <!--
            证据边界：答案里的 `L12` 指的是**哪一次**运行。

            一个重启 284 次的 Pod 只留最后一次运行的输出，而答案里的行号指向
            的就是那一次 —— 上一轮崩溃的行根本不在片段里。读者看到带行号的
            引用，很容易把「模型说这一行说明 X」当成「这一行说明 X」。

            只陈述我们自己有的事实（容器的 `started_at` + 重启次数），不加
            「AI 可能出错」之类的空话 —— 那是免责声明，不是证据边界。拿不到
            `started_at` 时整条不出现。
          -->
          <p
            v-if="!loading && result && ai.pod?.evidenceWindow"
            class="mt-2 text-xs text-muted-foreground"
          >
            {{ t('ai.evidenceWindow', { window: ai.pod.evidenceWindow }) }}
          </p>
          <div v-if="!loading" class="mt-2 flex items-center gap-3">
            <span v-if="answerMeta" class="text-xs text-muted-foreground tabular-nums">{{ answerMeta }}</span>
            <!--
              这次调用用了多少 token。**只在真的读到数时出现** —— provider
              不报时后端整帧不发 `usage`，界面就整项不出现，而不是显示 0。
            -->
            <span
              v-if="usageText"
              class="text-xs text-muted-foreground tabular-nums"
            >{{ usageText }}</span>
            <!--
              本次遮蔽了几处。只在真的蔽了的时候出现 —— 「已遮蔽 0 处」
              不提供任何信息，只是噪音。
            -->
            <span
              v-if="redactedCount > 0"
              class="text-xs text-muted-foreground tabular-nums"
            >{{ t('ai.redactedNotice', { count: redactedCount }) }}</span>
            <!--
              这次折掉了几行重复。与遮蔽数同一条纪律：读者可以核对的数。
              只在真的折了的时候出现。
            -->
            <span
              v-if="denoisedCount > 0"
              class="text-xs text-muted-foreground tabular-nums"
            >{{ t('ai.denoisedNotice', { count: denoisedCount }) }}</span>
            <span
              v-if="budgetDropped > 0"
              class="text-xs text-muted-foreground tabular-nums"
            >{{ t('ai.budgetNotice', { count: budgetDropped }) }}</span>
            <span
              v-if="lineTruncated"
              class="text-xs text-muted-foreground tabular-nums"
            >{{ t('ai.lineTruncatedNotice') }}</span>
            <!--
              服务端取证的覆盖事实：几个 Pod 读不到 / 几个被跳过 / 扫描与预算各裁了多少行。
              此前这些只在给模型的 prompt 里 —— 模型知道证据不全，读者不知道。
            -->
            <span
              v-if="retrievalUnreadablePods.length"
              class="text-xs text-warning tabular-nums"
              :title="retrievalUnreadablePods.join(', ')"
            >{{ t('ai.retrievalUnreadableNotice', { count: retrievalUnreadablePods.length }) }}</span>
            <span
              v-if="retrievalSkippedPods.length"
              class="text-xs text-muted-foreground tabular-nums"
              :title="retrievalSkippedPods.join(', ')"
            >{{ t('ai.retrievalSkippedNotice', { count: retrievalSkippedPods.length }) }}</span>
            <span
              v-if="retrievalScanDropped > 0"
              class="text-xs text-muted-foreground tabular-nums"
            >{{ t('ai.retrievalScanDroppedNotice', { count: retrievalScanDropped }) }}</span>
            <span
              v-if="retrievalBudgetDropped > 0"
              class="text-xs text-muted-foreground tabular-nums"
            >{{ t('ai.retrievalBudgetNotice', { count: retrievalBudgetDropped }) }}</span>
            <Button
              variant="ghost"
              size="xs"
              class="ml-auto"
              :aria-label="t('ai.answerCopy')"
              @click="copyAnswer"
            >
              <Check v-if="copied" :size="12" :stroke-width="2" />
              <Copy v-else :size="12" :stroke-width="2" />
              {{ copied ? t('ai.answerCopied') : t('ai.answerCopy') }}
            </Button>
          </div>
          <!--
            服务端取证的证据本身 —— 此前只存在于给模型的 prompt 里。

            读者看不到「模型究竟读了哪几行」，就无法核对一句关于集群的结论；
            模型逐字引用的取证行也匹配不到角标。含遮蔽后的内容（模型看到的
            就是这一份），并写明按什么条件、在哪个范围读的。

            点一行 → 跳到日志面板的那一行（同 Pod 直接钉住；不在当前 Pod 的
            跳到那个 Pod 的详情页）。
          -->
          <section
            v-if="!restored && retrievalLines.length"
            class="mt-3"
            :aria-label="t('ai.retrievalEvidenceLabel')"
          >
            <details open class="rounded-md border border-border bg-muted/30">
              <summary class="cursor-pointer select-none px-2.5 py-2 text-xs font-medium text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring rounded-md">
                {{ t('ai.retrievalEvidenceSummary', { count: retrievalLines.length }) }}
              </summary>
              <p class="px-2.5 pb-2 text-xs text-muted-foreground">
                {{ retrievalScopeText }}
              </p>
              <ol class="border-t border-border">
                <li
                  v-for="(line, i) in parsedRetrievalLines"
                  :key="i"
                  class="border-b border-border last:border-b-0"
                >
                  <button
                    type="button"
                    class="flex w-full items-start gap-2 px-2.5 py-1.5 text-left text-xs font-mono hover:bg-foreground/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    :title="t('ai.retrievalEvidenceJump')"
                    :aria-label="t('ai.retrievalEvidenceJumpLine', { line: i + 1 })"
                    @click="onCiteRetrieval(line.raw)"
                  >
                    <span class="shrink-0 text-muted-foreground tabular-nums">R{{ i + 1 }}</span>
                    <span v-if="line.severity" :class="severityAcuityClass(line.severity)" class="acuity-cell mt-0.5 shrink-0" aria-hidden="true" />
                    <span class="min-w-0 flex-1 break-words text-foreground">
                      <span v-if="line.pod || line.container" class="text-muted-foreground">[{{ line.pod ? `${line.pod}/${line.container}` : line.container }}] </span>{{ line.content }}
                    </span>
                  </button>
                </li>
              </ol>
            </details>
          </section>
        </div>

        <!--
          读者自己按了「停止」：与截断是同一种边界声明，不是新故障。

          原来这里什么都不说 —— `userStopped` 之后 `error` 是空的，于是屏幕
          上那半截答案和一段完整的答案长得一模一样。而它旁边的 `truncated`
          （流被代理掐断，同样只有一半）有琥珀色声明：同一个「答案可能不全」
          的事实，一个说、一个不说。

          「不是故障」不等于「不用说」：读者此刻要判断的是同一件事 ——
          下面这段是不是完整的。

          `role="status"` 与截断一致：答案还在屏上，这是对它的边界声明。
          **不给「重试」**：`canRetry` 读的是 `error`，而 `userStopped` 时它
          是空的 —— 读者主动停的，不该弹一个「再跑一次」。
        -->
        <p
          v-if="stoppedWithPartialAnswer"
          class="mt-2 text-base text-warning"
          role="status"
        >
          {{ t('ai.stoppedByReader') }}
        </p>

        <!--
          截断是「答案可能只有一半」的边界声明，不是新故障 —— role=status、
          琥珀语气；其余错误照旧 alert。
        -->
        <div
          v-if="error"
          :class="truncated ? 'text-base text-warning' : 'text-base text-error'"
          :role="truncated ? 'status' : 'alert'"
        >
          {{ error }}
          <span v-if="errorPermission" class="block mt-1 text-xs text-muted-foreground">
            {{ t('ai.askAdmin', { permission: errorPermission }) }}
          </span>
          <!--
            失败之后读者要能重试。ask 模式跑几十秒、花模型的钱，而他写好的
            问题还在框里 —— 没这个按钮他得自己重新按一次提交（或者更糟：
            以为问题出在提问上，去改写问题）。

            重试不清空已有答案：`runRequest` 不动 `result`，所以流式写到一半
            超时的那部分文字还在 —— `retry()` 把它挪进「未完成的尝试」那一块
            再发新的，两段在界面上分开，绝不粘成一段。

            权限拒绝不出这个按钮（`canRetry`）—— 重试不会授予权限。
          -->
          <div v-if="canRetry" class="mt-2">
            <Button variant="outline" size="xs" @click="retry">
              {{ t('ai.retry') }}
            </Button>
          </div>
        </div>

        <div v-if="loading && !result" class="relative overflow-hidden flex items-center justify-center py-8 text-muted-foreground">
          <!--
            请求在飞、第一个字还没到：用一条只走 transform 的扫描线表示
            「正在处理」，Motion Vue 在 prefers-reduced-motion: reduce 下
            直接不渲染这条线（文字与停止按钮仍说明状态）。
          -->
          <motion.span
            v-if="!shouldReduceMotion"
            class="pointer-events-none absolute left-0 top-1/2 h-px w-1/3 bg-foreground/20"
            :animate="{ x: ['-100%', '300%'] }"
            :transition="{ repeat: Infinity, ease: 'linear', duration: 1.5 }"
            aria-hidden="true"
          />
          <Bot :size="16" :stroke-width="1.75" class="mr-2" />
          {{ t('ai.analyzing') }}
        </div>
      </div>
      <!--
        「跳到最新」。

        读者自己往上滚了之后，跟随就断开了 —— 内容继续长，但不再抢他的位
        置（他在读上面某一段，把它拽到底下是抢他的注意力）。于是他需要一个
        出口回到正在写的那一段。

        只在**跟随已断开**时出现：还跟着的时候它没有用（已经在底部了），
        而一个点不动的控件占着位置是噪音。

        也只在**答案正在流**时出现：还回来的上一条答案不参与跟随（见
        `useAutoFollow` 的 `live`），那时这个按钮没有「最新」可跳 —— 它指
        的那一份内容已经不再长了。

        位置在滚动区的底部中央（与日志面板的「N 条新」同一处）—— 那是读者
        视线离开的方向。
      -->
      <button
        v-if="!followingAnswer && !restored"
        type="button"
        class="absolute bottom-2 left-1/2 -translate-x-1/2 z-10 inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-foreground text-background text-xs font-medium shadow-md hover:opacity-90 transition-opacity ease-app dur-fast"
        @click="jumpToLatestAnswer"
      >
        <ChevronDown :size="12" :stroke-width="2" />
        {{ t('ai.jumpToLatest') }}
      </button>
      </div>

      <div class="border-t border-border p-3">
        <p v-if="scopeStale" class="mb-2 text-xs text-warning" role="alert">
          {{ t('ai.scopeStale') }}
        </p>
        <!-- 在飞的时候给的是「停止」，不是「提问」—— 等待几十秒里唯一能做的
             有意义的事就是掐掉它。 -->
        <Button v-if="loading" variant="outline" class="w-full" @click="stop">
          {{ t('ai.stop') }}
        </Button>
        <Button v-else class="w-full" :disabled="!canSubmit" @click="submit">
          <template #icon>
            <Send :size="14" :stroke-width="1.75" />
          </template>
          {{ t('ai.analyze') }}
        </Button>
      </div>
    </SheetContent>
  </Sheet>
</template>
