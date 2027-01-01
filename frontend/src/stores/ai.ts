/**
 * State for the AI panel.
 *
 * One panel, one job: **带着证据问一个 Pod 的问题**。
 *
 * 以前还有第二种：「哪个 Pod 坏了」—— 那问的是仪表盘那份快照，而仪表盘
 * 自己就把「谁坏了、坏在哪、下一步做什么」说清楚了。让模型对着同一份
 * 数据再答一遍，只会在一个已经回答过的问题上多花一次钱、多给一个可能
 * 更差的答案。AI 真正不可替代的是**读非结构化文本**：日志、事件原文。
 *
 * 所以证据有两种形态，界面只有一条通路：
 *   - `logContent` —— 日志行（Pod 详情页的日志面板）
 *   - `context`   —— 事件原文等**非日志**的证据（Pod 详情页的事件页签）
 *
 * 两者不能混：事件记录不是日志行，让模型按日志的读法去读它，它会把
 * `Warning OOMKilled` 当成一行应用输出。
 *
 * 第三种形态是 `podFacts`：**服务端读出来的 Pod 事实**（判定 / 容器状态 /
 * conditions / 事件原文）。它与 `context` 里浏览器拼的那份事件原文的差别
 * 不只是来源：服务端那份是核实过的集群状态（`contextIsUserSupplied:
 * false`），而浏览器拼的那份在后端 prompt 里被写成「读者粘贴的文本」。
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'


/**
 * 面板在分析的**对象**。
 *
 * `pod` 是 Pod（日志/事件），`node` 是节点（结构化事实），`workload` 是
 * 一个工作负载的聚合日志（多个 Pod 的行）。
 *
 * 三者走**同一个面板**，但证据形态不同：Pod 与工作负载的是**非结构化文本**
 * （日志行、事件原文），节点的是**结构化事实**（状态、原因、余量）。
 * 把节点事实塞进 `logContent` 会让模型按日志的读法去读它；把日志塞进
 * 节点的事实清单里也一样会错。
 *
 * 工作负载那一档的日志是**多个 Pod** 的行（每行带 `[pod/container]` 归属），
 * 而 Pod 那一档是同一个进程的输出 —— 后端据此选提示头（`# Workload:` vs
 * `# Pod:`），所以这里是三个取值，不是一个加布尔标志的 Pod。
 */
export type AiTargetKind = 'pod' | 'node' | 'workload' | 'resource' | 'snippet' | 'podFacts'

export interface AiPodRequest {
  /**
   * 分析对象是 Pod 还是节点。
 *
   * 缺省是 `pod` —— 之前只有 Pod，而绝大多数调用点不需要改。
   */
  kind?: AiTargetKind
  /**
   * 工作负载的 K8s 类型（`Deployment` / `StatefulSet` / `DaemonSet` /
   * `ReplicaSet`）—— 只在 `kind === 'workload'` 时有意义。
   *
   * 必须是**单独一个字段**：请求路径是 `/ai/analyze/{namespace}/{name}`，
   * `name` 是工作负载名；没有这个 kind，后端造出来的 `ResourceRef` 会落在
   * Pod 那一档，prompt 头写成 `# Pod: ns/web` —— 把一个 Deployment 的几
   * 个副本说成同一个进程。
   */
  workloadKind?: string
  /** 当 `kind === 'resource'` 时的具体资源类型（Service / Ingress / Deployment / …）。 */
  resourceKind?: string
  namespace: string
  name: string
  /**
   * 时间正序（最早在前）的日志正文。
   *
   * 面板取「最后 200 行」当片段，prompt 也告诉模型 most recent last ——
   * 两件事都建立在正序上。日志数组本身是最新在前，调用方负责反转。
   */
  /**
   * 打开时预填进提问框的那个问题。
   *
   * 「为什么」不该由读者自己起头。分诊板已经知道这个 Pod 的判定是什么
   * （「频繁重启」/「坏了」），那就把它写成问题带进来，读者可以改。
   * 空话（「发生了什么」）等于把工作推回给读者。
   */
  question?: string
  logContent: string
  /**
   * 范围声明：这些行是怎么筛出来的（`level>=error · container=app · trace=…`）。
   * 面板展示它，prompt 头也带上它 —— 不说清范围，模型会把「只有 error 行」
   * 误当成「日志只有 error」，根因判断建立在错的前提上。
   */
  scope?: string
  /**
   * 这些行是读者**逐行选中**的（或特意粘贴的一段），不是筛出来的尾部窗口。
   *
   * 选中行的根因在**前面**：框选 800 行是为了让模型看从首次报错开始的那一段。
   * 面板的摘录档位（100/200/500）与服务端的 500 行闸都是**保尾**的 —— 不区分
   * 的话，根因行在客户端就被丢掉，模型只看到一串连锁症状的尾巴，而 `scope`
   * 还把 `selection=800` 改写成实发行数，读者连少了 600 行都看不出来。
   *
   * 选中模式下两端都不按行数裁，只受字符预算约束（裁了多少会如实报出）。
   */
  explicitSelection?: boolean
  /**
   * 读不到这个 Pod 的日志时缺的权限（`pods.logs`）。
   *
   * 没有它，面板会把「没权限读」显示成「最近 0 行 / 0 字符」并静默禁用
   * 按钮 —— 那是关于这个 Pod 的一句假事实。
   */
  logPermission?: string | null
  /**
   * 一段**非日志**的证据：Pod 事件原文、节点快照等。
   *
   * 它和 logContent 是两条不同的证据形态，所以分成两个字段而不是塞进
   * logContent：logContent 是「一行一条日志」，而事件原文是带
   * reason/message/次数/时间的记录，塞进去会被当成日志行解析，模型会
   * 按日志的读法去读它。
   */
  context?: string
  /**
   * 给人看的证据摘要（面板上显示的那一句）。
   *
   * 与发给模型的原文分开：摘要是给读者的一句话，原文是模型的证据。
   */
  contextSummary?: string
  /**
   * 这段 context 是调用者自己带的（事件原文）还是后端读出来的（节点快照）。
   *
   * 自带的那段是**数据**，不是核实过的集群状态 —— 提示里要说清，否则
   * 读者写一句「这个集群昨天 OOM 了」，模型会当成事实顺着编。
   */
  contextIsUserSupplied?: boolean
  /**
   * 这份 context 是什么时候取的（UTC ISO）。
   *
   * 面板停着半小时再问，读者和模型看到的都是旧事实：答案开头的 `# As of:`
   * 由后端快照写上（节点/资源），前端带的（事件原文）在这里盖一次时间戳，
   * 界面把它摆出来（08-P3-3）。
   */
  contextTakenAt?: string
  /**
   * 节点级提问时**不要**日志片段控件。
   *
   * 节点的事实是结构化的，没有「发多少行」这个决定要做 —— 显示一个空的
   * 摘录器只会让读者以为节点上没有日志。
   */
  /**
   * 证据窗口：这些日志来自哪个实例（容器的 `started_at` + 重启次数）。
   *
   * 一个重启 284 次的 Pod 只留着最后一次运行的输出，而答案里的 `L12` 指向的
   * 是**那一次**运行。读者看到带行号的引用，很容易把「模型说这一行说明 X」
   * 当成「这一行说明 X」—— 而上一轮崩溃的行根本不在片段里。
   *
   * 面板只把它当事实陈述出来（它来自我们自己的 `started_at`，不是模型的话），
   * 不替模型加「可能不对」之类的空话。
   */
  evidenceWindow?: string | null
  /** Client-side notice when the resource facts preview could not be read. */
  previewError?: string | null
}

export const useAiStore = defineStore('ai', () => {
  const open = ref(false)
  const pod = ref<AiPodRequest | null>(null)
  /**
   * 这一次打开是不是键盘唤起的 —— 键盘唤起时不播滑入动画。
   *
   * 键盘动作每天要重复上百次，动画让动作显得慢、跟手断开（Raycast 的命令面板
   * 零动画就是这个原因）。鼠标 / 触屏点「问 AI」照旧滑入 —— 那是偶尔一次的
   * 抽屉，200ms 的滑入在那里读作「它从哪来」。
   *
   * 每次 open* 都显式写它，所以不会留上一轮的旧值。
   */
  const instant = ref(false)
  /**
   * Bumped on every open. The panel watches this instead of `open`, because
   * opening a different pod's question while the panel is already open does
   * not change `open` — and the panel has to swap its evidence.
   */
  const requestId = ref(0)
  /**
   * 预填进提问框的问题。
   *
   * 分诊板上的「问 AI」入口带着一个已经写好的问题（“为什么这 3 个 Pod 在频繁
   * 重启？”）—— 那是读者看着屏幕已经知道的东西，让他再打一遍是在把工作推回
   * 给他。主动性就是这种形状：不是 AI 自己跳出来，而是入口出现在他正在看的
   * 那一行旁边，而且已经知道该问什么。
   *
   * 面板重置时读它一次就清掉 —— 预填只属于**这一次**打开，否则下次从 ⌘J
   * 进来提问框里还留着一句别人的问题。
   */
  const prefill = ref<string | null>(null)

  /**
   * 读者点了答案里的引用角标 —— 请日志面板跳到那一行。
   *
   * 面板渲染在 `App.vue`（不是 `PodDetailView` 的子组件），所以这条请求要经过
   * store 才能到日志面板。两个字段：原文 + 一个递增的序号 —— 序号是必需的，
   * 因为同一个 Pod 的两次引用可能指向同一行（同一份原文），只靠值变化就丢
   * 了第二次。
   */
  const citeLine = ref<string | null>(null)
  const citeSeq = ref(0)
  /**
   * 这次引用属于哪个 Pod（`<namespace>/<name>`），空 = 当前页的那个。
   *
   * 取证证据可能来自**另一个 Pod**：面板先 `requestCite` 再路由过去，但
   * 旧页面的 watcher 会立刻抢走它（在旧缓冲里找不到 → toast）。带上目标
   * Pod 之后，只有 `namespace/name` 对得上的页面才消费这条引用。
   */
  const citeTarget = ref<string>('')

  /**
   * 面板上那份答案与它的模型名 —— 给「导出证据包」带上。
   *
   * 不放在面板自己身上：导出按钮在 Pod 详情页的工具栏，面板是 App.vue 里
   * 的兄弟组件（同一开始提到的理由）。答案放在 store 里，两处读的是同
   * 一份，而 **导出报告里写的「AI 结论」就是屏幕上看的那一段** —— 不是
   * 另一份重新生成的。
   *
   * 面板关掉时清空：上一问的答案不该被下一次导出当成本次的结论。
   */
  const lastAnswer = ref('')
  const lastAnswerModel = ref('')
  /** 这条答案属于哪个模型端点 —— 导出报告的数据流信息要它。 */
  const lastAnswerEndpoint = ref('')
  /**
   * 这条答案属于哪个目标（`<kind>|<cluster>|<ns>|<name>`）。
   *
   * `close()` **不再**清空答案（那让读者关掉面板去读日志后，导出的报告里
   * AI 结论凭空消失）。取而代之：答案带着它的目标 —— 换 Pod / 换命名空间
   * 时 `App.vue` 也会调 `close()`，那时候这条答案属于**另一个对象**，
   * 不能被下一次导出当成本次的结论。
   */
  const lastAnswerTarget = ref('')

  function setLastAnswer(answer: string, model: string) {
    lastAnswer.value = answer
    lastAnswerModel.value = model
  }

  function setLastAnswerEndpoint(endpoint: string) {
    lastAnswerEndpoint.value = endpoint
  }

  /**
   * 把答案标记为属于某个目标。答案换了目标之前的那条要被丢掉 ——
   * 否则换 Pod 之后导出会把上一个 Pod 的结论写进这个 Pod 的报告。
   */
  function bindLastAnswerTo(target: string) {
    // **面板关闭时目标为空**（`close()` 把 `pod` 置 null）—— 那不代表
    // 「换了一个对象」，只代表面板没在分析任何东西。当作换目标会立刻把答案
    // 清掉，正好抵消「关掉面板后导出仍带着结论」这条修复。
    if (!target) return
    if (lastAnswerTarget.value !== target) {
      lastAnswer.value = ''
      lastAnswerModel.value = ''
      lastAnswerEndpoint.value = ''
    }
    lastAnswerTarget.value = target
  }

  /** Ask the log viewer to reveal a quoted line. */
  function requestCite(text: string, target = '') {
    const q = text.trim()
    if (!q) return
    citeLine.value = q
    citeTarget.value = target
    citeSeq.value++
  }

  /** 日志面板处理完了（或找不到那一行）。 */
  function clearCite() {
    citeLine.value = null
    citeTarget.value = ''
  }

  /**
   * 打开面板，问一个 Pod 的问题。
   *
   * 证据有两种：`request.logContent`（日志行）与 `request.context`（事件
   * 原文等非日志证据）。至少要有一份 —— 没有证据的提问只会让模型编。
   *
   * `request.contextSummary` 是给人看的那一句摘要（面板上显示），与发给
   * 模型的原文分开：摘要是给读者的一句话，原文是模型的证据。
   */
  function openAnalyze(request: AiPodRequest, opts?: { instant?: boolean }) {
    // 带 context 的请求补一个取样时刻（已有就沿用，例如后端快照的 as_of）。
    pod.value = request.context && !request.contextTakenAt
      ? { ...request, contextTakenAt: new Date().toISOString() }
      : request
    // 预填判定问出来的那个问题，读者可以改（AIPanel 把它放进提问框然后
    // 清掉）。
    prefill.value = request.question?.trim() ? request.question.trim() : null
    requestId.value++
    instant.value = opts?.instant === true
    open.value = true
  }

  /**
   * 面板开着时日志过滤变了 —— 片段跟着屏幕走。
   *
   * 最常见的排错流程是「过滤出错误行 → 问 AI → 再过滤 → 再问」；以前第二问
   * 发的还是打开面板那一瞬间的旧快照，读者屏幕上明明是新的七行。片段与范围
   * 都更新，但只在「正在分析的就是这个 Pod」时 —— 别处的刷新不串台。
   */
  function refreshAnalyzeSource(
    namespace: string,
    name: string,
    logContent: string,
    scope: string,
    /**
     * 调用方这次刷新的是哪个工作负载 —— Pod 日志页的刷新不传。
     *
     * 一个叫 `web` 的 Deployment 和一个叫 `web` 的 Pod 在同一个命名空间
     * 里可以同时存在（kubectl 允许）。只比 namespace+name 的话，Pod 页的
     * 一次筛选刷新就会把工作负载那份多副本片段覆成一个进程的行 —— 反过来
     * 也一样。所以两档要各自认准自己的类型。
     */
    workloadKind?: string | null,
  ) {
    const p = pod.value
    if (!open.value || !p) return
    if (p.namespace !== namespace || p.name !== name) return
    // 工作负载那一档只由同一个工作负载的刷新覆盖；Pod 那一档不接受带着
    // 工作负载 kind 的刷新。
    if (p.kind === 'workload') {
      if (!workloadKind || workloadKind !== p.workloadKind) return
    } else if (workloadKind) return
    // **节点那条路不能被日志覆盖。** 节点的事实是后端组装的，证据形态
    // 与日志完全不同 —— 把日志塞进去会让模型按日志的读法去读结构化事实。
    // 节点与资源的事实都由后端实时组装，不能被日志面板的刷新覆盖。
    if (p.kind === 'node' || p.kind === 'resource' || p.kind === 'podFacts') return
    // 粘贴片段不属于任何 Pod：日志面板的刷新不该把它覆盖掉。
    if (p.kind === 'snippet') return
    // 事件那条路也不能被日志覆盖。
    //
    // 事件提问的证据是**事件原文**（context），不是日志行。日志筛选一变
    // 就把它换成日志，于是发出去的变成「日志 + 事件原文」两份证据 ——
    // 而面板上的披露只说了一种，读者不知道自己发出去的是两份。
    //
    // 而且那不是读者要的：他是**看着事件**问的。
    if (p.context && !p.logContent) return
    p.logContent = logContent
    p.scope = scope
  }

  /**
   * 打开面板，问一个**节点**的问题。
   *
   * 证据由**后端**组装（节点事实清单），前端不拼 —— 拼出来的那份会与
   * 节点页看到的判定对不上，而那正是这次改动要消除的东西。
   *
   * `request.context` 是后端读出来的事实清单（`/ai/nodes/context` 的
   * `prompt` 字段），它**不是**调用者自带的证据 —— 所以
   * `contextIsUserSupplied` 必须是 false：那是核实过的集群状态，不是
   * 一段待验证的文本。
   */
  function openNode(request: AiPodRequest, opts?: { instant?: boolean }) {
    openAnalyze({ ...request, kind: 'node' }, opts)
  }

  /**
   * 打开面板，就一个 Pod 的**服务端事实**提问。
   *
   * 证据（判定 / 容器状态与重启 / conditions / 事件原文）由后端在**提交那一刻**
   * 读集群组装 —— 与 `/ai/nodes/{name}`、`/ai/resources/…` 同一条纪律。所以
   * 这里不带 `context`：浏览器拼的那份事件原文在后端 prompt 里被写成「读者
   * 粘贴的文本」，而事件明明来自本产品的 API。
   *
   * 面板上这条路的证据形态是**结构化事实**（与日志行、事件记录都不同），所以
   * 它不显示日志摘录控件，也没有可摆的预览 —— 见 `usePodFactsTarget`。
   */
  function openPodFacts(request: {
    namespace: string
    name: string
    question?: string
    scope?: string
  }, opts?: { instant?: boolean }) {
    openAnalyze({
      kind: 'podFacts',
      namespace: request.namespace,
      name: request.name,
      logContent: '',
      question: request.question,
      scope: request.scope,
      contextIsUserSupplied: false,
    }, opts)
  }

  /**
   * 打开面板，分析一段**粘贴**进来的日志 / 文本 —— 不挂在任何 Pod 上。
   *
   * 读者从工单、聊天记录、或历史检索的结果里拷来一段内容，想直接分析。
   * 与 Pod 分析走同一条遮蔽 / 降噪 / 预算链路，只是 prompt 头说清来源是
   * 粘贴的（不是集群里某个 Pod 的输出）。
   */
  function openSnippet(request: {
    logContent: string
    question?: string
    scope?: string
    name?: string
    explicitSelection?: boolean
  }, opts?: { instant?: boolean }) {
    openAnalyze({
      kind: 'snippet',
      namespace: '',
      name: request.name ?? 'snippet',
      logContent: request.logContent,
      question: request.question,
      scope: request.scope,
      // 粘贴的是读者**特意选出来**的一段 —— 与选中行同一条纪律：不按尾部
      // 窗口裁（对话框显示「2000 行」而面板默认只发最后 200 行，读者无从知道）。
      explicitSelection: request.explicitSelection ?? true,
    }, opts)
  }

  function close() {
    open.value = false
    // The excerpt can be hundreds of lines; it does not outlive the panel.
    pod.value = null
    prefill.value = null
    // **答案留在这里。** 导出按钮在 Pod 详情页的工具栏，读者拿到答案后关掉
    // 面板去读日志、再导出 —— 清空会让报告里 AI 结论那一节凭空消失。
    // 「上一问的答案不该被当成本次的结论」由 `bindLastAnswerTo` 保证：换到
    // 另一个对象时它清掉属于旧对象的那条。
  }

  return {
    open, pod, requestId, prefill, instant,
    lastAnswer, lastAnswerModel, lastAnswerEndpoint, lastAnswerTarget,
    setLastAnswer, setLastAnswerEndpoint, bindLastAnswerTo,
    citeLine, citeSeq, citeTarget, requestCite, clearCite,
    openAnalyze, openNode, openPodFacts, openSnippet, close, refreshAnalyzeSource,
  }
})
