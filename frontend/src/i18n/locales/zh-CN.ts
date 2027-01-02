export default {
  login: {
    username: '用户名',
    usernamePlaceholder: '用户名',
    passwordPlaceholder: '密码',
    bearerOnly: '这台机器设了 API_TOKEN，但没有开启页面登录。',
    bearerOnlyCli: '调接口时请带上这个请求头：',
    openHint: '这台机器没开登录，直接进来就能看到服务器上的集群。',
    openEnter: '直接进入',
    unconfigured: '这台服务器还没有配置登录方式。',
    unconfiguredHint: '请设置 AUTH_PROVIDER 或 API_TOKEN；本地开发可以设 ALLOW_OPEN_MODE=true 来免登录运行。',
    chooseMethod: '登录方式',
    providerLabel: {
      teleport: 'Teleport',
      credentials: '集群凭据',
      jumpserver: 'JumpServer',
    },
    preflight: {
      ready: '登录前置检查通过',
      blockedCount: '还有 {n} 项前置准备未完成',
      recheck: '重新检查',
      checking: '检查中…',
      prepare: '一键完成前置准备',
      preparing: '正在准备…',
      prepareFailed: '准备失败，请稍后再试',
      passedSummary: '已通过 {n} 项：{labels}',
      proxyLabel: 'Teleport 代理地址',
      proxyPlaceholder: 'proxy.example.com:443',
      accountNote: '还需要：你的 Teleport 账号密码；如果账号开了 MFA，再准备认证器里的 6 位验证码。',
      credentialsNote: '还需要：一份能访问集群的 kubeconfig，或 API Server 地址加 Token / 账号密码。',
    },

    credMode: {
      kubeconfig: '粘贴 kubeconfig',
      server: '用 API 地址和 Token',
    },
    kubeconfigLabel: 'kubeconfig',
    kubeconfigRequired: '请粘贴 kubeconfig 内容',
    serverRequired: '请填写 API Server 地址',
    serverInvalid: 'API Server 地址不完整或格式不对（示例 https://10.0.0.5:6443）',
    tokenRequired: '请填写 Token',
    basicRequired: '请填写集群账号和密码',
    kubeconfigPlaceholder: '把 kubeconfig 内容粘贴到这里',
    serverLabel: 'API Server 地址',
    serverPlaceholder: 'https://10.0.0.5:6443',
    tokenLabel: 'Token',
    tokenPlaceholder: '集群 Token',
    bearerTokenPlaceholder: 'Token',
    basicUserLabel: '集群账号',
    basicPasswordLabel: '集群密码',
    basicUserPlaceholder: '集群用户名',
    basicPasswordPlaceholder: '集群密码',
    useBasicAuth: '改用账号密码',
    useTokenAuth: '改用 Token',
    tlsInsecureLabel: '自签证书（跳过校验）',
    moreOptions: '更多选项',
    advancedSettings: '高级设置',
    mfaLabel: '验证码（MFA）',
    mfaPlaceholder: '6 位数字',
    mfaLink: '账号开了两步验证？填验证码',
    mfaHint: '这台机器要求两步验证，请输入认证器里的 6 位码',
    jumpserverUrlLabel: 'JumpServer 地址',
    jumpserverUrlPlaceholder: 'https://jms.example.com',
    orgLabel: '组织',
    orgPlaceholder: '留空用默认组织',
    kokoHostLabel: 'SSH 主机',
    kokoPortLabel: 'SSH 端口',
    knownHostsLabel: '主机指纹（known_hosts）',
    insecureHostKeyLabel: '跳过主机密钥校验',
    reasonLabel: '连接理由',
    k8sTokenLabel: 'Kubernetes Token',
    clustersUnavailable: '连上了，但没能拿到你能访问的集群列表。',
    clustersUnavailableHint: '这通常是临时故障，稍后再试一次；不要直接进去看服务器自己的集群。',
    retryClusters: '重试',
    optional: '(可选)',
    otpPlaceholder: '6 位数字',
    submitting: '登录中…',
    submit: '登录',
    verifiedAs: '已通过 {user} 验证身份',
    clusterLabel: '选择集群',
    clusterCount: '({count} 个可选)',
    clusterPlaceholder: '选一个集群',
    connecting: '连接中…',
    connect: '进入',
    relogin: '换个账号登录',
    failed: '登录失败',
    clusterFailed: '连接集群失败',
    statusUnavailable: '无法从服务端读取登录状态。',
    retryStatus: '重试',
    noClusters: '登录成功，但没有可用的 Kubernetes 集群。',
    noClustersHint: '请检查服务端 kubeconfig 或账号权限，然后退出并重新登录。',
    logoutFailed: '退出登录失败 —— 服务端会话可能仍然有效。',
    placeholder: {
      jumpserver_org: '留空用默认组织',
      koko_host: '默认同上方地址',
      koko_port: '默认 2222',
      known_hosts: '可选，ssh-keyscan 的输出',
      reason: '可选，写进审计',
      k8s_token: '仅手动输入账号时需要',
    },
    field: {
      token: '访问令牌',
      password: '密码',
      otp: '验证码',
      kubeconfig: 'kubeconfig',
      server: 'API Server 地址',
      bearer_token: 'Token',
      cluster_user: '集群账号',
      cluster_password: '集群密码',
      insecure: '跳过证书校验',
    },
  },
  dashboard: {
    // ponytail: 可见的是绝对时刻，相对时间做 title。
    // 相对时间是一句关于「现在」的话，读者要信浏览器的时钟；绝对时刻是
    // 一个能复述的事实 —— 凌晨三点跟人确认「你看到的是哪一版」的时候，
    // 要的是后者。
    updatedAt: '更新于 {time}',
    updatedTitle: '{stamp} · {rel}',
    // ponytail: 只留规模，不留结论。
    // 原来这一行是「287 个 Pod · 258 运行中 · 0 失败 · 3/3 节点 · 25 警告」，
    // 而这五个数字在下面各出现一次（阶段图例、行动卡）。首屏 22 个数字里
    // 有 8 个是重复的，重复的那部分全在这一行。
    compactStats: '{total} 个 Pod · {nodes}',
    nodesReadyCount: '{ready}/{total} 节点就绪',
    nodesUnreadable: '节点信息不可读',
    refresh: '刷新',
    refreshFailed: '刷新失败，仍是上一次的数据',
    // ponytail: 换命名空间时旧快照留在屏幕上（见 staleScope），而它不属于
    // 当前范围 —— 不说出来的话，读者会把上一个 namespace 的数字当成这个的。
    switchingScope: '正在切换范围，下面仍是 {scope} 的数据',
    actionRequired: '其他待处理',
    actionHint: '点链接去查',
    // 判定桶的名字，不是 phase 的名字。`pods.filterBroken` / `pods.filterWatch`
    // 用的就是这两个词，一个事实一个说法。
    actionBrokenPods: '{count} 个 Pod 坏了',
    actionBrokenPodsDetail: 'Pods 页已自动过滤「坏了」',
    actionWarningEvents: '{count} 个 Warning 事件',
    actionWarningEventsDetail: 'Events 页已自动过滤 Warning',
    actionWarningEventsRepeated: '同一告警已重复 {count} 次',
    actionNodesNotReady: '{count} 个 Node 未就绪',
    actionNodesNotReadyDetail: '节点就绪 {ready}/{total}',
    actionNeedsAttention: '{count} 个 Pod 需要人看一眼',
    actionNeedsAttentionReadyDetail: 'Pods 页已自动过滤「需要人看一眼」，按未就绪容器数排序',
    // 副行点名那个最该看的对象。
    //
    // 行动行给的是「有多少」，不是「是谁」：主位上那个 284 是**单个** Pod
    // 的重启次数，可这一行没有任何地方说这是谁的 —— 读者第一眼会读成
    // 「284 个 Pod」。而这一屏是「先看谁」的板，给了量却省了身份，等于把
    // 这个问题又推回给读者。真正的答案在同一页往下 300px 的清单第一行。
    //
    // 两句分开：点名的部分是**内容**（谁），跳转说明是**导航契约**（点了
    // 会看到什么）。之前副行只有后者，把内容的位子占了。
    culpritPlain: '{name}',
    statHealth: '健康',
    statPods: 'Pod 总数',
    statPodsRunning: '运行中 {count}',
    statAlerts: '告警',
    statAlertsHint: '5min 内最近',
    statNodes: '节点',
    nodesReady: '就绪',
    heroEyebrow: '最该管的一件事',
    heroAllClear: '一切正常',
    heroAllClearHint: '没有需要你处理的事',
    heroRunningFact: '{running} / {total} 个 Pod 处于 Running',
    heroOpen: '去看看',
    // 分诊板上的「问 AI」入口。预填的问题必须是这一条行动项自己的话 ——
    // 「发生了什么」这种空话等于把工作推回给读者。
    askAi: '问 AI',
    askAiAbout: '问 AI：{topic}',
    askAiQuestionWhy: '{topic}，为什么？',
    askAiQuestionWhat: '{topic}，这是什么意思？',
    phaseDistribution: 'Pod 阶段分布',
    // ponytail: 那张表原来是一张条形图，每根条的长度是 restarts/max ——
    // 真实集群上的前三名是 21,302 / 21,320 / 21,320，画出来是三条一样长
    // 的满格线。条形图的全部意义是相对大小，相对大小恒等于 1 的时候它
    // 什么也没说。现在它是一份名次表，比较的那句话写在这里。
    restartLeadGap: '比第 2 名多 {count} 次',
    restartLeadTie: '与第 2 名持平',
    // ponytail: 主位（`text-2xl md:text-3xl` = 24/30px）放的是数字，后面跟一个单位。
    unitBrokenPods: '个坏掉的 Pod',
    unitNotReadyNodes: '个节点未就绪',
    // 「最高」不是装饰：这一行说的是「N 个 Pod 需要人看一眼」（条目计数），
    // 而主位上那个数字是**单个 Pod 的最高重启次数**，不是这 N 个的
    // 总和。不标出来，一行里就是两种度量语义。
    unitRestarts: '次重启 · 最高',
    unitNotReadyContainers: '个未就绪容器',
    unitWarningEvents: '个告警事件',
    recentActivity: '最近活动',
    recentActivityWindow: '最近 1h',
    recentActivityEmpty: '安静 — 1 小时内没有事件',
    recentActivityUnreadable: '事件不可读 — 没有权限或读取失败',
    frequentRestarts: '频繁重启',
    // 和左边卡同一款安静语：空态是一行，不是一个大空盒（左卡注释里批评过
    // 共享 EmptyState 的 py-16 大块，这里以前漏改）。
    frequentRestartsEmpty: '安静 — 没有频繁重启的 Pod',
    nowRunning: '现在在跑',
    nowRunningEmpty: '这个范围里没有 Pod',
    nowRunningAll: '在 Pod 列表看全部 {count} 个',
    // 零集群是「读不到」，不是「没有东西」—— 也不该整页空白或永远转圈。
    noCluster: '当前会话没有可访问的集群',
    noClusterHint: '让管理员在 kubeconfig 或 Teleport 里授予至少一个集群，然后重新登录',
  },
  // ponytail: 判定的词汇只住在这里，一个事实一个说法。
  //
  // 「频繁重启」这个判断原来只在 dashboard 的名次表标题上，于是同一个
  // 事实在详情页说不出口——只能拿字段（「运行中 Running」）代替判定。
  // 现在两个地方都从这里取字，它们不可能写岔。
  verdict: {
    frequentRestarts: '频繁重启',
    // 重启轴的判定芯片的读屏名：光说「频繁重启」不说是多少次。
    frequentRestartsLabel: '频繁重启：已重启 {count} 次，需要人看一眼',
    // 「频繁重启」是这个产品的造词，不在 lib/k8sTerms 的 K8s 词典里 ——
    // 而只读账号分发给应用开发后，恰恰是这种词最需要点开看。走
    // ReasonChip 的显式解释，和 K8s 术语同一个入口。
    frequentRestartsWhat: '重启一过 10 次就标成「需要人看一眼」。这条阶梯是 10 / 100 / 1000，它只决定值不值得提，不判断好坏 —— 一个重启了 21,320 次的 Pod 仍然是 Running，它没失败，它需要人。',
    frequentRestartsNext: '先看日志底栏那个「当前实例自」的时刻：重启会换掉一次运行，日志只覆盖那之后的输出，更早的崩溃现场不在这块屏幕里。再看容器的 reason 和事件页。',
    // 容器轴的 WARNING 也有两条来路（`pod_tone` 折叠的），此前没有芯片：
    // `verdictLabel` 只认 error 容器的 reason，于是「运行中但没就绪」和
    // 「状态读不到」只剩一颗琥珀色的「运行中 Running」，读者看不出为什么。
    containerNotReady: '未就绪',
    containerNotReadyWhat: '容器在运行，但就绪探针未通过 —— 它起来了，却不提供服务。',
    containerNotReadyNext: '看这个容器的就绪探针配置，再看事件页，以及它最近几次重启的 reason。',
    containerStateUnreadable: '状态读不到',
    containerStateUnreadableWhat: '读取这个容器的运行时状态时没拿到结果（apiserver 没给 state）。读不到不是正常，是无法判断。',
    containerStateUnreadableNext: '刷新这一页；如果仍然是「状态读不到」，再确认 kubelet 与 apiserver 是否都在正常响应。',
    // 证据窗口：只陈述自己的事实（容器的 started_at + 重启次数），
    // 不替 k8s 的行为下结论。
    evidenceWindow: '当前实例：{detail}',
  },
  // ponytail: phase 是 K8s API 的字段值，kubectl 的 STATUS 列写的就是
  // Running / Pending / Failed / Succeeded。值班的人同时盯着 kubectl 面板和
  // Culprit 面板，术语对不上是真实的认知成本；但全中文又让他在 kubectl
  // 里找不到对应词。所以首次出现的地方并列一次，之后一律用中文。
  phase: {
    Running: '运行中 Running',
    Pending: '等待中 Pending',
    Failed: '失败 Failed',
    Succeeded: '已成功 Succeeded',
    Unknown: '未知 Unknown',
  },
  // ponytail: 事件类型和 phase 是同一类东西 —— K8s API 的字段值，kubectl
  // 打印的就是 Warning / Normal。术语首次出现的地方并列一次。
  eventType: {
    Warning: '告警 Warning',
    Normal: '正常 Normal',
  },
  pods: {
    // 没权限读的时候，副标题不能说「0 个」——那是关于集群的假事实。
    subtitleDenied: 'Pod 列表不可读',
    subject: 'Pod 列表',
    subtitle: '{count} 个 · {namespace}',
    // 筛过之后两个数并排：表里是筛后的 N，集群里一共 M。
    subtitleFiltered: '筛后 {shown} / 共 {total} 个 · {namespace}',
    filterAll: '全部',
    filterBroken: '坏了',
    filterWatch: '需要人看一眼',
    filterOk: '正常',
    attentionOnly: '只看待处理',
    attentionOnlyCount: '只看待处理：{count} 个需要人看一眼的 Pod',
    filtersLabel: 'Pod 列表筛选',
    filterByStatus: '按状态筛选',
    searchPlaceholder: '搜索 pod / container / node',
    searchLabel: '搜索',
    filteringLabel: '过滤:',
    resultCount: '{count} 个结果',
    empty: '没有匹配的 Pod',
    emptySearch: '没有匹配「{query}」的 Pod',
    emptyStatus: '没有「{status}」的 Pod',
    emptyHint: '调整搜索词或切换 namespace / 状态过滤',
    emptyActiveFilters: '当前过滤：{filters}',
    filterSearch: '搜索「{query}」',
    filterStatus: '状态「{status}」',
    clearFilters: '清除过滤',
    refresh: '刷新',
    colName: '名称',
    colNamespace: '命名空间',
    colStatus: '状态',
    colContainers: '容器',
    colRestarts: '重启',
    colNode: '节点',
    colAge: '存在时间',
    densityCompact: '紧凑',
    densityStandard: '标准',
    densityLoose: '宽松',
    densityLabel: '行密度',
    largeListHint: '本次拉取了 {count} 个 Pod（当前是前端全量加载，排序和筛选都在本地完成）',
    viewDetail: '查看 {name} 详情',
    // 判定进可访问名：列表里 20 个按钮都念「查看 X 详情」的话，读屏用户分不出
    // 哪个需要人看一眼（07-P2-21）。
    viewDetailWithVerdict: '查看 {name} 详情，{verdict}',
    containersReady: '{total} 个容器中 {ready} 个就绪',
    containersUnreadable: '状态读不到',
    containersUnreadableHint: '这个 Pod 的 status.containerStatuses 没读到 —— 不是「没有容器」，是没读到。',
    containerNotReady: '在跑，但没就绪',
    containerReady: 'ready',
    restartsCount: '{count} 次重启',
    loading: '加载 Pod 列表…',
    pageRange: '第 {from}–{to} 条 / 共 {total} 条',
    perPage: '每页',
    perPageCount: '每页条数',
    pageOf: '第 {page} / {total} 页',
    prevPage: '上一页',
    nextPage: '下一页',
  },
  nodes: {
    subtitle: '{total} 个节点 · {ready} Ready · {pods} 个 Pod · {pct}% 在线',
    subtitleEmpty: '尚无节点',
    subtitleDenied: '节点列表不可读',
    refresh: '刷新',
    issueNotReady: 'NotReady · 节点离线',
    issueCpuHeadroom: 'CPU 预留过高 · 可分配仅 {pct}%',
    issueMemoryHeadroom: '内存预留过高 · 可分配仅 {pct}%',
    // 节点判定的其余维度（2026-12：节点级 AI 通路）。
    issueResourcePressure: '资源压力 · {which}',
    issueNetwork: '节点网络不可用',
    issuePodOverCapacity: 'Pod 密度超出上限 {count} 个',
    issueNotReadyPods: '{count} 个 Pod 没就绪',
    pressureMemory: '内存',
    pressureDisk: '磁盘',
    pressurePid: 'PID',
    pressureUnknown: '未知维度',
    // 没就绪的**原因** —— kubelet 给的原话。判定只看 Ready condition 时
    // 这一句是没有的，而它恰恰是读者最想知道的。
    notReadyReason: '原因：{reason}',
    notReadyMessage: '{message}',
    // 读不到的维度。这些**不是**「健康的维度」—— 界面必须说清楚。
    unreadableDims: '{count} 项读不到',
    unreadableDimsTitle: '这些维度读不到（权限或 apiserver 未提供）：{dims}',
    // 节点级提问（2026-12：节点级 AI 通路）。
    askAiAbout: '问 AI：{name} 怎么了',
    aiQuestionNotReady: '这个节点出了什么问题？集群里有 {count} 个节点没就绪。',
    aiQuestionGeneral: '这个节点的状态如何？有哪些需要注意的地方？',
    aiSummary: '{total} 个节点 · {ready} 就绪 · {notReady} 未就绪',
    aiUnavailable: '节点事实读不到 —— 没有证据就没法问 AI。',
    statTotal: '节点总数',
    statReady: '就绪 Ready',
    statReadyHint: '{count} 未就绪',
    statPods: 'Pod 总数',
    podsRunning: '当前运行',
    podCapTitle: '节点上限 {max} 个 Pod（kubelet --max-pods，取自 allocatable.pods）',
    podCap: '上限',
    podCountUnreadable: '读不到',
    podOverCap: '超出节点上限 {count} 个，调度器会拒绝新 Pod',
    memory: '内存',
    loading: '加载节点…',
    emptyTitle: '没有节点',
    emptyDescription: '当前集群尚未注册任何 Node',
    // 50 个节点的集群里找那个 NotReady 的以前只能滚 —— 而顶部那张卡已经写着
    // 「2 个未就绪」，却没有任何动作能直接看到它们。
    filtersLabel: '筛选节点',
    filterByStatus: '按状态筛选',
    filterAll: '全部',
    filterReady: '就绪',
    filterNotReady: '未就绪',
    searchPlaceholder: '搜索节点名、角色、系统…',
    searchLabel: '搜索节点',
    clearSearch: '清空搜索',
    clearFilters: '清空筛选',
    // 筛选无匹配**不是**「集群里没有节点」—— 后者是关于集群的一句假事实。
    emptyFilteredTitle: '没有匹配的节点',
    emptyFilteredDescription: '当前筛选在 {total} 个节点里没有匹配。',
    // 节点列表被裁剪 ≠ 集群没有节点。前者要有专门的文案和出口，
    // 否则读者会把权限问题当成事实。
    permissionTitle: '没有权限查看节点',
    permissionDescription:
      '集群拒绝了这次读取。这不是「集群没有节点」—— 集群里的 Pod 正在某些节点上运行，但节点资源被访问控制裁掉了。能不能读由集群的 kubeconfig 凭证或 Teleport 角色决定，Culprit 这边不设门禁。',
    permissionHint: '节点信息仍可从 Pod 详情页查看',
  },
  // 资源用量（metrics.k8s.io）。三处页面共用同一套词 —— 同一个数在两个
  // 页面上印成两种说法，读者会以为那是两份不同的数据。
  metrics: {
    title: '资源用量',
    // 「读不到」是一句事实，不是空态。metrics-server 没装 / 被裁 / 权限
    // 不足时就是这个状态，页面必须说出来，不能画一根空的图。
    unreadableTitle: '读不到资源用量',
    // 图表的类目名后面的标记（短形式 —— 类目轴的位置不宽）。
    unreadableShort: '读不到',
    unreadableHint: '{reason}。这不是「没有用量」—— 是没读到。',
    // 请求本身失败（网络、后端 500）与「读不到」是两件事：前者能重试，
    // 后者重试也没用。
    failedTitle: '用量读取失败',
    failedHint: '请求没能完成（HTTP {status}）。可以重试。',
    // 图表的 aria 描述。
    chartLabel: '资源用量：{reporting}/{total} 个节点上报',
    chartLabelUnknown: '资源用量',
    // 两个维度。
    cpu: 'CPU',
    memory: '内存',
    // 节点页的卡片。
    nodeUsage: '用量',
    nodeUsageUnreadable: '用量读不到',
    // Pod 详情页。
    containerUsage: '容器资源用量',
    containerUsageUnreadable: '容器用量读不到',
    // Overview 的区块。
    clusterUsage: '集群资源用量',
    // 上报的节点数 —— 「3/4 个节点上报」比一句「有些节点没数据」有用。
    nodesReporting: '{reporting}/{total} 个节点上报',
    nodesReportingUnknown: '节点数读不到',
    // 没有节点上报（API 活着但没有数据）—— 与「读不到」不同。
    noReporting: '没有节点上报用量',
    noReportingHint: 'metrics API 可以访问，但这个集群里没有节点在上报用量。',
  },
  // 事件正文的句式解释。lib/eventExplain.ts 只列收录了哪些句式，文案在
  // 这里 —— 界面语言跟着浏览器走，英文界面弹出来的解释也必须是英文。
  eventExplain: {
    readinessProbeFailed: {
      what: '就绪探针没过：容器起来了，但健康检查不通过，还不接流量。',
      next: '看探针检查的地址和端口在容器里通不通；它依赖的服务没就绪也会让探针失败。',
    },
    livenessProbeFailed: {
      what: '存活探针没过：kubelet 认为容器已经不健康，会把它重启。',
      next: '看应用是不是卡死或假死；探针超时设得太短也会误杀慢启动的服务。',
    },
    startupProbeFailed: {
      what: '启动探针没过：容器还在起步阶段，kubelet 还没开始给它做存活和就绪检查。',
      next: '先确认探针检查的地址和端口在容器里通不通；应用启动得比探针的容忍时间还慢时，要调大 failureThreshold 或 periodSeconds，而不是去查存活探针。',
    },
    imagePullSecret: {
      what: '镜像拉取凭据（imagePullSecret）读不到，接下来拉镜像很可能失败。',
      next: '检查 secret 的名字和命名空间，确认它存在且装着仓库凭据。',
    },
    backoffRestart: {
      what: '容器反复崩溃，kubelet 正按退避间隔一轮轮重启它。',
      next: '看容器日志最后几行找崩溃原因：启动命令写错、配置缺失、依赖没就绪最常见。',
    },
    oomKilled: {
      what: '容器内存超过上限，被内核杀掉了。',
      next: '调高 resources.limits.memory，或者查应用的内存泄漏和缓存配置。',
    },
    imagePullFailed: {
      what: '拉镜像失败：镜像名、标签或仓库地址有问题。',
      next: '核对镜像引用；私有仓库还要检查拉取凭据和网络连通。',
    },
    volumeMountFailed: {
      what: '存储卷挂载失败，容器起不来。',
      next: '检查 PVC 是否已绑定、StorageClass 是否存在，以及存储插件（CSI）的报错。',
    },
    schedulingFailed: {
      what: '没有节点放得下这个 Pod：调度器把资源数了一圈都不够。',
      next: '看括号里缺的是哪种资源（CPU、内存、端口还是污点），再决定加节点还是调低 requests。',
    },
    evicted: {
      what: '节点资源紧张，kubelet 驱逐了这个 Pod。',
      next: '驱逐后控制器会重建它；根治要看节点压力来源（内存/磁盘）和 Pod 的资源上限。',
    },
    createContainerFailed: {
      what: '容器没建起来：配置有问题，kubelet 创建容器时就失败了。',
      next: '常见原因是启动命令、环境变量或挂载配置写错，对照 Deployment 的容器配置查一遍。',
    },
    clickToExplain: '点击看这句话的解释',
  },
  services: {
    subtitle: '{total} 个 Service',
    subtitleWithIssues: '{total} 个 Service · {count} 个不通',
    subtitleFiltered: '筛后 {shown} / 共 {total} 个 Service',
    subtitleFilteredWithIssues: '筛后 {shown} / 共 {total} 个 Service · {count} 个不通',
    subtitleEmpty: '尚无 Service',
    subtitleDenied: 'Service 列表不可读',
    refresh: '刷新',
    loading: '正在读取 Service…',
    healthy: '没事可说',
    // 判定文案。带上具体的数字 —— 「后面没有就绪地址」时读者想知道有几个没就绪。
    issueNoEndpoints: '后面没有就绪地址',
    issueNoEndpointsWithNotReady: '后面没有就绪地址（{count} 个未就绪）',
    issueNoPorts: '没有声明端口',
    issueEndpointsUnreadable: '读不到就绪地址',
    issueSingleEndpoint: '只有一个就绪地址 · 无冗余',
    endpointsUnreadable: '读不到',
    endpointsUnreadableNotice: '这一页里有的 Service 读不到 Endpoints 的地址数 —— 那不是「后面没有地址」，是没读到。',
    unreadableDims: '读不到：{dims}',
    // 统计卡
    statTotal: '总数',
    statUnreachable: '不通',
    statUnreachableHint: 'selector 选了但一个就绪地址都没有',
    statNoRedundancy: '需留意',
    statNoRedundancyHint: '单个就绪地址，或读不到地址数',
    // 筛选
    filtersLabel: '筛选 Service',
    filterByStatus: '按状态筛选',
    filterAll: '全部',
    filterError: '不通',
    filterWarning: '需留意',
    filterOk: '正常',
    searchPlaceholder: '搜名字、命名空间、selector…',
    searchLabel: '搜索 Service',
    clearSearch: '清空搜索',
    clearFilters: '清空筛选',
    // 列
    colName: '名字',
    colNamespace: '命名空间',
    colType: '类型',
    colClusterIp: 'Cluster IP',
    colEndpoints: '就绪地址',
    colPorts: '端口',
    colAge: '年龄',
    // 空态
    emptyTitle: '尚无 Service',
    emptyDescription: '这个命名空间里没有 Service。',
    emptyFilteredTitle: '没有符合条件的 Service',
    emptyFilteredDescription: '当前筛选下 0 行，共 {total} 个 Service。',
    // 权限
    permissionTitle: '没有权限查看 Service',
    permissionDescription: '集群拒绝了这次读取 —— 这是集群侧的限制。',
    permissionHint: '能不能读由集群的 kubeconfig 凭证或 Teleport 角色决定，Culprit 这边不设门禁。',
  },
  workloads: {
    subtitle: '{total} 个 {kind}',
    subtitleWithIssues: '{total} 个 {kind} · {count} 个有问题',
    subtitleFiltered: '筛后 {shown} / 共 {total} 个 {kind}',
    subtitleFilteredWithIssues: '筛后 {shown} / 共 {total} 个 {kind} · {count} 个有问题',
    subtitleEmpty: '尚无 {kind}',
    subtitleDenied: '工作负载列表不可读',
    refresh: '刷新',
    loading: '正在读取工作负载…',
    healthy: '没事可说',
    // 判定文案。带上具体的数字 —— 「部分就绪」时读者想知道几个对几个。
    issueNoneReady: '一个就绪的都没有',
    issuePartialReady: '就绪 {ready}/{desired}',
    issueUpdateStalled: '滚动更新未完成',
    // controller 自己宣告：过了 progressDeadlineSeconds 还没成功。
    issueProgressDeadlineExceeded: '发布超时（过了进度期限）',
    issueReplicasUnreadable: '读不到副本数',
    replicasUnreadable: '读不到',
    replicasUnreadableNotice: '这一页里有的工作负载读不到副本数 —— 那不是说「一个就绪的都没有」，是没读到。',
    unreadableDims: '读不到：{dims}',
    // 统计卡
    statTotal: '总数',
    statUnavailable: '不可用',
    statUnavailableHint: '一个就绪的副本都没有',
    statPartial: '需留意',
    statPartialHint: '部分就绪、更新未完成或读不到副本数',
    // kind 切页
    kindsLabel: '工作负载类型',
    kindDeployment: 'Deployment',
    kindStatefulSet: 'StatefulSet',
    kindDaemonSet: 'DaemonSet',
    kindReplicaSet: 'ReplicaSet',
    // 筛选
    filtersLabel: '筛选工作负载',
    filterByStatus: '按状态筛选',
    filterAll: '全部',
    filterError: '不可用',
    filterWarning: '需留意',
    filterOk: '正常',
    searchPlaceholder: '搜名字、命名空间、镜像…',
    searchLabel: '搜索工作负载',
    clearSearch: '清空搜索',
    clearFilters: '清空筛选',
    // 列
    colName: '名字',
    colNamespace: '命名空间',
    colDesired: '期望',
    colReady: '就绪',
    colImages: '镜像',
    colAge: '年龄',
    colLogs: '日志',
    viewLogs: '查看 {name} 的聚合日志',
    // 空态
    emptyTitle: '尚无 {kind}',
    emptyDescription: '这个命名空间里没有 {kind}。',
    emptyFilteredTitle: '没有符合条件的 {kind}',
    emptyFilteredDescription: '当前筛选下 0 行，共 {total} 个 {kind}。',
    // 权限
    permissionTitle: '没有权限查看工作负载',
    permissionDescription: '集群拒绝了这次读取 —— 这是集群侧的限制。',
    permissionHint: '能不能读由集群的 kubeconfig 凭证或 Teleport 角色决定，Culprit 这边不设门禁。',
  },
  aggregatedLogs: {
    title: '{name} · 聚合日志',
    subtitlePods: '{read}/{total} 个 Pod 有日志',
    // 「筛后剩几行 / 轴上一共几行」。缺了它，一个筛选后的子集就会被读成整
    // 条轴（同「只读了 2 个副本」那一类谎）。
    subtitleLines: '显示 {shown} / {total} 行',
    // 有查询时补一句：分母说的是「符合条件的行数」，不是「轴上一共多少行」。
    subtitleFiltered: '按「{query}」筛过',
    subtitleUnreadable: '{n} 个读不到',
    subtitleSkipped: '{n} 个被跳过',
    subtitleTruncated: '只显示最近 {shown} 行',
    // 「不限」时不出现：没切窗口就不需说一句「时间窗：不限」（与副标题的
    // 纪律一致：不占着说一件没发生的事）。
    subtitleWindow: '时间窗 {window}',
    // 看的是上一轮（崩溃前）的日志 —— 必须说出来，否则读者会把死掉的进程
    // 的输出当成现在的状态。
    subtitlePrevious: '上一轮（崩溃前）的日志',
    noPreviousTitle: '{n} 个 Pod 从未重启过 —— 没有上一轮可读',
    windowUntil: '截至 {until}',
    windowBetween: '{from} 至 {to}',
    untilLabel: '截止时间',
    untilTitle: '只读到这个时间为止',
    untilInputLabel: '截止时间（本地时间）',
    untilLatest: '至今',
    untilApply: '应用',
    untilInvalid: '选一个有效的本地时间',
    subtitleDenied: '日志不可读',
    back: '回工作负载',
    refresh: '刷新',
    loading: '正在读取聚合日志…',
    // 实时跟读（`GET /logs/aggregate/stream`）：默认关，读者要的时候才开。
    live: '实时',
    liveOn: '实时中',
    pauseLive: '暂停实时',
    resumeLive: '开启实时跟读',
    pauseLiveTitle: '关掉这条流，屏幕上的行留在原地',
    resumeLiveTitle: '持续跟读这个工作负载的新日志',
    liveDisconnected: '实时连接已断开 —— 点刷新重读这条轴',
    liveForbidden: '集群拒绝了这个工作负载的日志读取',
    liveUnsupported: '这个环境里开不了实时流（浏览器不支持 EventSource）',
    unreadableTitle: '{n} 个 Pod 的日志读不到',
    skippedTitle: '{n} 个 Pod 超过上限被跳过',
    selectorUnreadable: '没读到这个工作负载的 selector —— 无从得知它有哪些 Pod，不能说它没有 Pod。',
    redactedNotice: '已遮蔽 {count} 处疑似凭据',
    // 顶部动作：把当前筛选后的这几行发给 AI 分析。与 Pod 详情页同一个叫法。
    aiAnalyze: 'AI 分析',
    // 没有可发的行时按钮禁用，理由写在 title 上 —— 一个点不动的按钮
    // 不说为什么，读起来像坏了。
    aiAnalyzeEmpty: '当前筛选没有留下可分析的行',
    // 导出/复制当前筛选后的可见行。与实时面板同一个叫法、同一种文件格式。
    download: '下载',
    downloadEmpty: '当前筛选没有留下可导出的行',
    copyAll: '复制全部',
    copyEmpty: '当前筛选没有留下可复制的行',
    emptyTitle: '没有日志',
    emptyDescription: '这个工作负载的 Pod 没有可读的日志行。',
    // 切了时间窗之后就不能说「这个工作负载没有日志」—— 窗外可能有。
    // 这两条是一句关于**窗内**的断言，并给一个看全部时间的出口。
    emptyWindowTitle: '这段时间窗内没有读到日志',
    emptyWindowDescription: '这个工作负载的 Pod 在{window}没有读到日志行 —— 窗外可能有，不代表没有日志。',
    emptyWindowAction: '看全部时间',
    // 筛选无匹配 ≠ 这个工作负载没有日志。后者是关于工作负载的一句断言，前者
    // 只关于读者刚敲的条件 —— 用词不能共用。
    noMatchTitle: '没有符合当前筛选的日志行',
    // 筛选由服务端做时，未筛的轴就没回来过 —— 不能说「当前 N 行里 0 行」。
    noMatchServerDescription: '服务端按「{query}」筛过之后 0 行。',
    // 分母是手上这批行（截断时是保留的那部分），不是整条轴：说「轴上 N 行」
    // 在截断时会是一句关于轴假事实（真实的轴上总行数在副标题的「只显示最近」里）。
    noMatchDescription: '当前 {total} 行里一行都没被当前筛选留住。',
    // 筛选栏
    filterSearchPlaceholder: '过滤（level:err、container:app、pod:xxx、trace:…、key=value）',
    filterSearchLabel: '过滤聚合日志',
    filterByPod: '按 Pod 筛选',
    podAll: '所有 Pod',
    podLabel: 'Pod',
    permissionTitle: '没有权限查看日志',
    permissionDescription: '集群拒绝了这次读取 —— 这是集群侧的限制。',
    permissionHint: '能不能读由集群的 kubeconfig 凭证或 Teleport 角色决定，Culprit 这边不设门禁。',
    needsTargetTitle: '没有选定工作负载',
    needsTarget: '这一页聚合一个工作负载的日志。从工作负载列表进去 —— 或者点那一行里的聚合日志。',
    pickerTitle: '选择一个工作负载看聚合日志',
    pickerDescription: '多个副本的日志会合成为同一条时间轴，每行标明来自哪个 Pod 和容器。',
    pickerSearchPlaceholder: '按名称搜索工作负载…',
    pickerKindLabel: '工作负载类型',
    stageHint: '⌘/Ctrl 点选行，Shift 连选；点左侧色条或顶部 trace 可只看同一条链路。',
    tracePanelTitle: '链路与错误分布',
    tracePanelEmpty: '当前筛选范围内还没有跨行共享的 trace。',
    // 模式聚类（Patterns）。
    patternPanelTitle: '日志模式',
    patternPanelEmpty: '筛选范围内没有可聚类的日志行。',
    patternCount: '{count} 行',
    patternErrors: '其中错误 {count}',
    patternJumpTitle: '跳到这一类的第一行',
    patternInclude: '只看这一类',
    patternIncludeLabel: '只看这一类：{template}',
    patternExclude: '排除这一类',
    patternExcludeLabel: '排除这一类：{template}',
    patternTruncated: '共 {total} 类，显示前 {shown} 类',
    tracePanelShowAll: '收起',
    tracePanelShow: '展开',
    traceCountLabel: '{n} 条链路',
    jumpNextError: '下一个错误',
    jumpPrevError: '上一个错误',
    errorPosition: '错误 {index}/{total}',
    noErrorInView: '当前筛选里没有错误行',
    selectedSummary: '已选 {n} 行（跨筛选保留）',
    clearSelection: '取消选择',
    aiAnalyzeSelected: 'AI 分析选中行',
    selectionScope: 'selection={n}',
    detailTitle: '选中日志详情',
    detailClose: '关闭详情',
    detailFullContent: '完整内容（含归属与未折叠字段）',
    copyLine: '复制该行',
    copiedOk: '已复制',
    timeColumn: '时间',
    contentColumn: '日志内容',
    stageRegionLabel: '聚合日志舞台',
    traceJumpGroup: '错误跳转',
    filterByThisPod: '只看这个 Pod 的这个容器',
    // 行详情里的字段级加/减条件。
    detailFields: '字段',
    detailContext: '上下文',
    detailFilterInclude: '只看 {key}={value}',
    detailFilterExclude: '排除 {key}={value}',
  },
  timeline: {
    subtitleTotal: '{total} 条变更',
    subtitleTruncated: '只显示最近 {shown} 条',
    subtitleUndated: '{n} 条无时间戳',
    subtitleDenied: '时间线不可读',
    refresh: '刷新',
    loading: '正在读取时间线…',
    unreadableTitle: '有一部分读不到',
    unreadableHint: '那一类事件不是「没有」，而是没读到（权限或接口失败）。请不要在缺失的那一段上做「就是那一刻」的推论。',
    sources: {
      events: '事件',
      workloads: '发布记录',
      pods: '容器启动时间',
    },
    kinds: {
      event: '事件',
      rollout: '发布',
      container_start: '容器',
    },
    emptyTitle: '没有变更',
    emptyDescription: '当前集群与命名空间里，最近没有事件、发布或容器启动。',
    // 「发布记录」只覆盖 Deployment 的滚动（ReplicaSet 的 revision 注解）——
    // StatefulSet / DaemonSet 的滚动不进这条轴。不说清，读者会以为一整页
    // 「没有变更」等于「没人发过版」。
    rolloutsScopeNote: '发布记录只含 Deployment 的滚动（ReplicaSet 版本），不含 StatefulSet / DaemonSet 的更新。',
    density: {
      empty: '这段时间里没有可分桶的事实。',
      summary: '变更时间密度：从 {from} 到 {to}，共 {total} 条事实，峰值 {peak} 条。显示的是最近 {shown} 条。',
      bucket: '这一段 {count} 条',
      peak: '峰值 {count} 条',
    },
    permissionTitle: '没有权限查看时间线',
    permissionDescription: '集群拒绝了这次读取 —— 这是集群侧的限制。',
    permissionHint: '能不能读由集群的 kubeconfig 凭证或 Teleport 角色决定，Culprit 这边不设门禁。',
  },
  checks: {
    subtitle: '{scope} 个已检查对象 · {total} 条发现',
    subtitleWithErrors: '{scope} 个已检查对象 · {total} 条发现 · {bad} 条故障级',
    topRules: '按规则',
    pageRange: '第 {from}–{to} 条，共 {total} 条',
    pageOf: '第 {page} / {total} 页',
    prevPage: '上一页',
    nextPage: '下一页',
    subtitleClean: '查了 {scope} 个对象，没有发现',
    subtitleCleanSkipped: '查了 {scope} 个对象，没有发现（其中 {n} 条规则因数据读不到没有执行）',
    skippedTitle: '{n} 条规则没有执行',
    skippedHint: '它们依赖的数据这次读不到（读不到不是没有）—— 所以「没有发现」不代表它们通过了。',
    subtitleNothingChecked: '没有可检查的对象',
    subtitleDenied: '检查器不可读',
    refresh: '刷新',
    loading: '正在检查…',
    filtersLabel: '筛选',
    filterByStatus: '按严重度筛选',
    filterAll: '全部',
    filterError: '故障',
    filterWarning: '警告',
    filterInfo: '提示',
    searchPlaceholder: '搜规则、资源名、消息…',
    searchLabel: '搜索',
    clearSearch: '清空搜索',
    clearFilters: '清空筛选',
    statChecked: '已检查对象',
    statError: '故障级',
    statErrorHint: '确实坏了：特权容器、没有 endpoint、PVC 未绑、HPA 无指标',
    statWarning: '警告',
    statInfo: '提示',
    colSeverity: '严重度',
    colRule: '规则',
    colResource: '资源',
    colMessage: '说明',
    sev_error: '故障',
    sev_warning: '警告',
    sev_info: '提示',
    emptyTitle: '没有可检查的对象',
    emptyDescription: '当前集群与命名空间里没有任何可检查的资源。',
    cleanTitle: '没有发现问题',
    cleanDescription: '查了 {scope} 个对象，38 条规则全部通过。',
    cleanTitlePartial: '没有发现问题（部分规则未执行）',
    cleanDescriptionPartial: '查了 {scope} 个对象，没有发现；但有 {n} 条规则因为数据读不到没有执行。',
    emptyFilteredTitle: '没有符合条件的发现',
    emptyFilteredDescription: '当前筛选下 0 条，共 {total} 条。',
    permissionTitle: '没有权限运行检查器',
    permissionDescription: '集群拒绝了这次读取 —— 这是集群侧的限制。',
    permissionHint: '能不能读由集群的 kubeconfig 凭证或 Teleport 角色决定，Culprit 这边不设门禁。',
    catalogueTitle: '规则目录（共 {n} 条）',
    rules: {
      'workload_no_readiness_probe': '容器没有 readinessProbe',
      'workload_no_liveness_probe': '容器没有 livenessProbe',
      'workload_no_cpu_request': '容器没写 CPU request',
      'workload_no_memory_request': '容器没写 memory request',
      'workload_no_cpu_limit': '容器没写 CPU limit',
      'workload_no_memory_limit': '容器没写 memory limit',
      'workload_image_latest_tag': '镜像用 latest 或没写 tag',
      'workload_privileged_container': '特权容器',
      'workload_privilege_escalation_allowed': '允许提权',
      'workload_root_user': '容器以 root 运行',
      'workload_writable_root_fs': '根文件系统可写',
      'workload_host_network': '用了 hostNetwork',
      'workload_host_pid': '用了 hostPID',
      'workload_host_ipc': '用了 hostIPC',
      'workload_automount_sa_token': '挂了默认 ServiceAccount token',
      'workload_single_replica_no_pdb': '单副本且没有 PDB',
      'service_selector_empty': 'Service selector 为空',
      'service_selector_matches_nothing': 'Service selector 匹配不到 Pod',
      'service_no_ready_endpoints': 'Service 没有就绪 endpoint',
      'service_external_ips': 'ClusterIP Service 带了 externalIPs',
      'ingress_no_load_balancer': 'Ingress 没有入口地址',
      'ingress_no_class': 'Ingress 没写 ingressClassName',
      'ingress_missing_backend': 'Ingress 后端 Service 不存在',
      'ingress_no_tls': 'Ingress 没配 TLS',
      'pvc_pending': 'PVC 一直 Pending',
      'pvc_lost': 'PVC 丢了',
      'pvc_no_storage_class': 'PVC 没写 storageClassName',
      'hpa_metrics_unavailable': 'HPA 读不到指标',
      'hpa_at_max_replicas': 'HPA 已顶到最大副本数',
      'hpa_cannot_scale': 'HPA 扩不动（控制器条件为 False）',
      'hpa_min_equals_max': 'HPA 最小等于最大',
      'cluster_namespace_without_netpol': '命名空间没有 NetworkPolicy',
      'cluster_netpol_selects_nothing': 'NetworkPolicy 匹配不到 Pod',
      'cluster_netpol_deny_all': 'NetworkPolicy 拒绝了全部流量',
      'cluster_pdb_selects_nothing': 'PDB 保护不到任何 Pod',
      'cluster_pdb_blocks_eviction': 'PDB 会挡住 drain',
      'cluster_deprecated_api_served': '仍在 serve 已废弃的 API',
      'node_not_ready': '节点未就绪',
      'node_pressure': '节点有资源压力',
    },
    ruleHelp: {
      'workload_no_readiness_probe': '没有 readinessProbe 的容器在还没准备好时就会被送流量。',
      'workload_no_liveness_probe': '没有 livenessProbe 的容器卡死时不会被重启。',
      'workload_no_cpu_request': '没写 request 时调度器无法为它预留 CPU，节点上会挤成一团。',
      'workload_no_memory_request': '没写 request 的 Pod 在内存紧张时最先被驱逐。',
      'workload_no_cpu_limit': '没写 limit 时一个死循环就能饿死整个节点。',
      'workload_no_memory_limit': '没写 limit 时一个内存泄漏能拖垮整个节点。',
      'workload_image_latest_tag': 'tag 是 latest 或没写时，每次重启都可能跑到不同的镜像。用 digest 钉死是最稳的。',
      'workload_privileged_container': '特权容器几乎等于节点 root —— 它能看到并改主机上的任何东西。',
      'workload_privilege_escalation_allowed': 'allowPrivilegeEscalation 为 true 时容器里的进程能拿到比父进程更多的权限。',
      'workload_root_user': 'runAsUser 为 0 时容器以 root 跑，容器逃逸的代价就大得多。',
      'workload_writable_root_fs': '根文件系统可写时被攻陷的进程能改镜像里的任何东西。',
      'workload_host_network': 'hostNetwork 让 Pod 直接用节点的网络命名空间。',
      'workload_host_pid': 'hostPID 让 Pod 能看到节点上的所有进程。',
      'workload_host_ipc': 'hostIPC 让 Pod 与节点共享 IPC 命名空间。',
      'workload_automount_sa_token': '默认 ServiceAccount 的 token 被挂进容器时，每个被攻陷的 Pod 都拿到一张能问 apiserver 的票。',
      'workload_single_replica_no_pdb': '单副本本来就没有冗余，没有 PDB 时一次节点 drain 就会让它彻底不可用。',
      'service_selector_empty': 'selector 为空且没有就绪地址的 Service（ExternalName 与手写 Endpoints 除外）。',
      'service_selector_matches_nothing': 'selector 有值但集群里没有任何 Pod 带着这些 label —— 流量到不了任何地方。',
      'service_no_ready_endpoints': 'Service 后面没有就绪的地址，请求打进来会直接连不上。',
      'service_external_ips': 'ClusterIP Service 带了 externalIPs 会绕过云 LB，把节点 IP 直接暴露出去。',
      'ingress_no_load_balancer': 'Ingress 自己不处理流量，要有一个 controller 认领它并分配地址。没有地址是「域名打不开」第一个要看的东西。',
      'ingress_no_class': '没写 ingressClassName 时它依赖集群配了默认 class。',
      'ingress_missing_backend': 'Ingress 指向的后端 Service 在这个命名空间里不存在。',
      'ingress_no_tls': 'Ingress 有域名规则但没配 TLS，流量走的是明文 http。',
      'pvc_pending': 'Pending 的 PVC 会让所有挂它的 Pod 一起 Pending —— 而 kubectl 只会说「未调度」。',
      'pvc_lost': '底层卷丢了，PVC 里的数据已经不在。',
      'pvc_no_storage_class': '没写 storageClassName 时它依赖集群配了默认 StorageClass。',
      'hpa_metrics_unavailable': '一个指标都读不到时 HPA 什么也不做 —— 最常见的原因是 metrics-server 没装。',
      'hpa_at_max_replicas': '已经顶到 maxReplicas，扩不动了，这时该看的是它为什么这么忙。',
      'hpa_min_equals_max': 'min 与 max 相等时这个 HPA 永远扩不上去也缩不下来。',
      'cluster_namespace_without_netpol': 'K8s 的默认是所有 Pod 互相可达。没有 NetworkPolicy 的命名空间就是平的。',
      'cluster_netpol_selects_nothing': 'NetworkPolicy 的 podSelector 匹配不到任何 Pod，它谁也不保护。',
      'cluster_netpol_deny_all': 'policyTypes 声明了 Ingress/Egress 但一条规则都没给 —— 那是全部拒绝，绝大多数时候是抄模板忘了填。',
      'cluster_pdb_selects_nothing': 'PDB 的 selector 匹配不到任何 Pod，它什么也不保护。',
      'cluster_pdb_blocks_eviction': 'currentHealthy 已经 <= minAvailable，现在连一个节点都不许 drain。',
      'cluster_deprecated_api_served': '集群还在 serve 已废弃的 API 组版本，未来升级会把它拿掉。',
      'node_not_ready': '节点未就绪，上面的 Pod 随时可能被驱逐。',
      'node_pressure': '节点报了内存/磁盘/PID 压力。',
    },
  },
  access: {
    subtitle: '{total} 个 {kind}',
    subtitleWithIssues: '{total} 个 {kind} · {count} 个有问题',
    subtitleFiltered: '筛后 {shown} / 共 {total} 个 {kind}',
    subtitleFilteredWithIssues: '筛后 {shown} / 共 {total} 个 {kind} · {count} 个有问题',
    subtitleEmpty: '尚无 {kind}',
    subtitleDenied: '这组资源不可读',
    refresh: '刷新',
    loading: '正在读取…',
    healthy: '没事可说',
    unreadableValue: '读不到',
    unreadableDims: '读不到：{dims}',
    noAddress: '没有入口地址',
    tabsLabel: '资源类型',
    tabIngresses: 'Ingress',
    tabPvcs: 'PVC',
    tabHpas: 'HPA',
    statTotal: '总数',
    statError: '有故障',
    statErrorHint: '确实坏了（没有入口地址 / 未绑定 / 读不到指标）',
    statWarning: '需留意',
    statWarningHint: '可能有问题，或读不到关键字段',
    filtersLabel: '筛选',
    filterByStatus: '按状态筛选',
    filterAll: '全部',
    filterError: '有故障',
    filterWarning: '需留意',
    filterOk: '正常',
    searchPlaceholder: '搜名字、命名空间…',
    searchLabel: '搜索',
    clearSearch: '清空搜索',
    clearFilters: '清空筛选',
    colName: '名字',
    colNamespace: '命名空间',
    colHosts: '域名',
    colIngressClass: 'Class',
    colLoadBalancer: '入口地址',
    colPhase: '状态',
    colCapacity: '容量',
    colStorageClass: 'StorageClass',
    colVolume: '绑定卷',
    colTarget: '目标',
    colReplicas: '当前副本',
    colRange: '范围',
    colAge: '年龄',
    sortByName: '按名称排序',
    sortByNamespace: '按命名空间排序',
    sortByAge: '按年龄排序',
    emptyTitle: '尚无资源',
    emptyDescription: '这个命名空间里没有这一类的对象。',
    emptyFilteredTitle: '没有符合条件的行',
    emptyFilteredDescription: '当前筛选下 0 行，共 {total} 个。',
    permissionTitle: '没有权限查看',
    permissionDescription: '集群拒绝了这次读取 —— 这是集群侧的限制。',
    permissionHint: '能不能读由集群的 kubeconfig 凭证或 Teleport 角色决定，Culprit 这边不设门禁。',
    issues: {
      no_load_balancer: '没有入口地址（没被 controller 接住）',
      no_class: '没写 IngressClass',
      no_hosts: '没有域名规则',
      pending: '未绑定',
      lost: '底层卷丢失',
      unknown_phase: '读不到状态',
      metrics_unavailable: '读不到任何指标',
      at_max_replicas: '已顶到最大副本数',
      no_target_replicas: '目标副本数为 0',
      replicas_unreadable: '读不到副本数',
      cannot_scale: '控制器说它扩不动',
    },
  },
  events: {
    subtitleDenied: '事件列表不可读',
    permissionTitle: '没有权限查看事件列表',
    subtitle: '{namespace} · {filtered} / {total} 条事件',
    refresh: '刷新',
    filterByType: '按类型过滤',
    filterAll: '全部',
    // 一次拉回来最多 1000 条，而以前只能按类型筛 —— 想找「那个
    // ImagePullBackOff 的 Pod」只能 Ctrl+F 或者滚。
    searchPlaceholder: '搜索原因、消息、对象…',
    searchLabel: '搜索事件',
    clearSearch: '清空搜索',
    // 搜不到**不是**「该命名空间下没有事件」—— 后者是关于集群的一句假事实。
    emptySearchTitle: '没有匹配的事件',
    emptySearchDescription: '「{query}」在最近 {total} 条事件里没有匹配。事件保留时间有限，更早的已经清理。',
    showingLatest: '仅显示最近 {count} 条事件',
    // 侧边栏徽标数的是「最近 5 分钟」，这一页列的是全部 Warning。两个数字
    // 并排说出来，读者不用猜哪个是真的（实测：徽标 7 / 页面 8）。
    recentWarnings: '其中最近 {minutes} 分钟 {count} 条事件',
    nsCurrent: '当前筛选 namespace: {namespace} · 切换到',
    nsAllHint: '查看全集群事件',
    emptyTitle: '该命名空间下没有事件',
    emptyFilteredTitle: '没有 {type} 事件',
    emptyDescription: '集群在该命名空间内未报告事件。事件保留时间有限，过期后会自动清理。',
    emptyFilteredDescription: '当前过滤：{type}。点上方「全部」切回完整列表，或切换到更宽松的 namespace。',
    viewAll: '查看全部',
    times: '次',
    accumulated: '累计',
    filterCount: '{count} 条',
    groupedEvents: '{count} 条事件',
    repeatTitle: 'Kubernetes 记录的累计触发次数，不是事件条数；同一事件每重试一次就加 1',
    collapse: '收起',
    expand: '展开',
    viewDetail: '查看详情',
    // 列表里一排链接都念「查看详情」，读屏用户不知道各自指向谁。
    viewDetailOf: '查看 {name} 详情',
    andMore: '等 {count} 个',
    folded: '{events} 条事件合并为 {rows} 行',
    // 事件级的 AI 入口：证据由后端读集群组装（Pod 事实 + 事件原文）。
    askAi: '问 AI',
    askAiTitle: '问 AI：这个 Pod 怎么了（证据由后端读集群）',
    askAiAbout: '问 AI：{name} 怎么了',
    aiQuestion: '{name} 为什么会出现 {reason} 事件？请结合这个 Pod 的状态、容器事实和事件原文给出根因、影响和下一步建议。',
  },
  favorites: {
    subtitle: '{count} 个收藏',
    emptyTitle: '还没有收藏',
    emptyDescription: '在 Pod 详情页点击星标即可添加收藏',
    open: '打开 {name}',
    // 带目标：一屏 N 个「删除」读屏用户分不出删谁（05-P3-1）。
    delete: '删除 {name}',
    deleteFailed: '删除失败，收藏还在',
    deleteTitle: '删除收藏？',
    deleteDescription: '将删除 {name}。重加需要回到 Pod 详情再点星标，此操作不可撤销。',
    confirmDelete: '删除',
    cancel: '取消',
    deleting: '删除中…',
  },
  // 「没权限读」是它自己的一种状态，不是「加载失败」，也不是「这里是空的」。
  // 三个界面共用这一套说法（Pod 列表 / 事件 / 节点）。
  permission: {
    title: '没有权限查看这份数据',
    titleWith: '没有权限查看 {subject}',
    description: '当前身份无权读取这份数据 —— 它不是空的，是访问控制把它裁掉了。',
    hint: '这次读取被集群拒绝了 —— 重试不会改变集群的决定。',
    hintGeneric: '这次读取被集群拒绝了 —— 重试不会改变集群的决定。',
  },
  term: {
    // 术语解释的入口在「那个词的芯片」上，而不是另加一个图标：
    // Pod 详情页的标题区只剩 111px 宽，加图标就没地方放标题了。
    clickToExplain: '点击看这个术语的含义',
    // 每个词的解释：是什么 + 怎么办。只解释「是什么」不够——
    // 读者知道了还是不知道该看哪儿。
    explain: {
      CrashLoopBackOff: {
        what: "容器反复启动失败，kubelet 每次重试之间把间隔拉长，所以叫「退避」。",
        next: "看容器日志最后几行：通常是启动命令写错、配置缺失，或依赖的服务还没就绪。",
      },
      ImagePullBackOff: {
        what: "拉不到容器镜像，kubelet 在退避后重试。",
        next: "检查镜像名和标签、私有仓库的拉取凭据，以及节点到仓库的网络。",
      },
      ErrImagePull: {
        what: "拉镜像时直接报错，还没进入退避重试——所以它比 ImagePullBackOff 更具体。",
        next: "凭据、镜像名或仓库地址有问题。kubelet 随后会退避重试，所以紧接着你会看到 ImagePullBackOff。",
      },
      CreateContainerConfigError: {
        what: "容器起不来，因为它的配置不对（引用的 ConfigMap / Secret 找不到，或环境变量缺失）。",
        next: "检查这个 Pod 引用的 ConfigMap 和 Secret 是否存在、名字是否对得上。",
      },
      CreateContainerError: {
        what: "容器进程创建失败，通常是启动命令不存在。",
        next: "检查容器的 command / args，以及镜像里那个路径真的存在吗。",
      },
      OOMKilled: {
        what: "容器超出了内存限制，被内核杀掉。",
        next: "先看它是不是在泄漏；确认不是之后再调高 limit。",
      },
      Error: {
        what: "容器以非零退出码结束了。",
        next: "日志里找退出前的最后几行，通常有具体原因。",
      },
      Completed: {
        what: "容器正常跑完并退出了。",
        next: "这一般不是故障——初始化容器和一次性任务就是这样。",
      },
      RunContainerError: {
        what: "容器运行时（不是应用自己）报错。",
        next: "看事件里的具体消息，多半是挂载或运行时插件的问题。",
      },
      BackOff: {
        what: "事件层的说法：容器在反复重启，退避间隔在拉长。",
        next: "和 CrashLoopBackOff 是同一件事的两种视角——去看容器的日志。",
      },
      Failed: {
        what: "某个动作失败了。具体是什么，看这条事件的消息。",
        next: "消息里写着细节（Failed to pull image / Failed to create pod sandbox…），按那行字查。",
      },
      FailedScheduling: {
        what: "调度器放不下这个 Pod：资源不够、亲和性不匹配、节点有污点，或者卷还没准备好。",
        next: "事件消息里会写缺什么，按它说的找。",
      },
      FailedMount: {
        what: "卷挂载失败。",
        next: "看 PVC 是不是还 Pending，以及节点上有没有挂载失败的残留。",
      },
      FailedAttachVolume: {
        what: "卷没能挂到节点上（和 FailedMount 不同：这一步是节点侧的挂载动作）。",
        next: "看节点的磁盘和挂载点状态，以及那条卷在节点上的残留。",
      },
      FailedToRetrieveImagePullSecret: {
        what: "取不到拉镜像要用的那个 Secret。",
        next: "检查 ServiceAccount 引着的 imagePullSecrets 是否存在。",
      },
      FailedCreatePodSandBox: {
        what: "给 Pod 准备运行环境（网络命名空间、挂载）失败了。",
        next: "常见于 CNI 插件或磁盘压力；先看节点状态。",
      },
      InvalidImageName: {
        what: "镜像名非法——写法不对，kubelet 连试都不用试。",
        next: "检查镜像名的格式（仓库地址 / 标签 / 大小写）。",
      },
      InspectFailed: {
        what: "kubelet 去读容器状态时失败了。",
        next: "多半是容器运行时的问题：看节点状态和该节点的 kubelet 日志。",
      },
      NetworkNotReady: {
        what: "Pod 的网络还没准备好（CNI 插件还没把它接进网络）。",
        next: "看节点的网络插件状态；节点正常的话，过一会儿它自己会好。",
      },
      Unhealthy: {
        what: "存活或就绪探针失败了。探针每失败一次，kubelet 就发一条这样的事件。",
        next: "liveness 探针失败会重启容器，readiness 失败会把 Pod 标成未就绪。先确认探针配置对不对（路径、端口），再看应用是不是真的卡住了。",
      },
      Evicted: {
        what: "Pod 被节点驱逐了，通常是节点内存压力。",
        next: "看节点上的事件；需要的话调高 Pod 的内存 request 或加 QoS 保障。",
      },
      NodeNotReady: {
        what: "节点自己没准备好——kubelet 或网络有问题。",
        next: "这不是 Pod 的问题，先修节点。",
      },
      KubeletNotReady: {
        what: "节点的 kubelet 没能及时汇报状态。",
        next: "先修节点：kubelet 停了、证书过期、或者节点网络断了。",
      },
      NodeHasDiskPressure: {
        what: "节点磁盘满了，kubelet 开始驱逐 Pod。",
        next: "清磁盘（镜像、日志、临时文件）；需要的话给节点加容量。",
      },
      NodeHasMemoryPressure: {
        what: "节点内存吃紧，kubelet 开始驱逐 Pod。",
        next: "看节点上谁占着内存；调度时把 request 调准，别让 Pod 挤在一起。",
      },
      Preempted: {
        what: "Pod 被更高优先级的 Pod 抢走了位置。",
        next: "调整优先级或资源 request，让它别被抢。",
      },
      Terminating: {
        what: "Pod 正在被删除。",
        next: "如果卡住不动，看节点上有没有残留的挂载。",
      },
      Killing: {
        what: "容器正在被终止——多半是 Pod 要更新或删除，也可能是 liveness 探针失败后要重启它。",
        next: "看这条事件前后的消息：更新/delete 会先发 Killing，探针重启也会。",
      },
      ContainersNotReady: {
        what: "Pod 已经创建，但它的容器还没就绪——kubelet 把它们拉起来了，容器却还没通过就绪探针。",
        next: "去「详情」页看是哪个容器没就绪，以及它卡在哪一步。",
      },
      PodCompleted: {
        what: "这个 Pod 的所有容器都正常跑完并退出了。",
        next: "这一般不是故障——Job 和一次性任务就是这样。要看输出看日志。",
      },
      Scheduled: {
        what: "调度器把 Pod 排到了某个节点上。",
        next: "这只是开始。容器起来之前还可能卡在拉镜像、准备卷或者启动本身。",
      },
      SuccessfulCreate: {
        what: "Pod 的沙箱（网络、挂载用的运行环境）创建成功了。",
        next: "这说明节点接受了它；接着看 Started 有没有来。",
      },
      Pulling: {
        what: "正在拉容器镜像。",
        next: "这一步慢或者失败都很常见。ImagePullBackOff 就是它没拉下来。",
      },
      Pulled: {
        what: "容器镜像拉好了。",
        next: "下一步是创建和启动容器。",
      },
      Created: {
        what: "容器创建成功了（还没启动）。",
        next: "看 Started 有没有跟着来。",
      },
      Started: {
        what: "容器已经启动。",
        next: "启动了不等于健康——去看就绪状态和日志。",
      },
      SuccessfulUpdate: {
        what: "一次更新成功了——通常指 Deployment 滚动更新时新副本起来了。",
        next: "想知道更新了什么，去看这个对象最近的变更。",
      },
      SuccessfulDelete: {
        what: "一次删除成功了。",
        next: "如果不是你删的，去看这个对象的审计记录。",
      },
      SawCompletedJob: {
        what: "控制器看到了一个已经完成的 Job（通常是这个 Pod 的父 Job）。",
        next: "这一般不是故障——是控制器在做收尾。",
      },
      ScalingReplicaSet: {
        what: "副本集被扩/缩容了，通常是 HPA 按指标触发的。",
        next: "想知道为什么缩容，去看 HPA 的指标和事件。",
      },
      FindingPod: {
        what: "备份任务找不到它要备份的那个 Pod（CloudNativePG 的 Backup 对象发的，不是 K8s 核心事件）。",
        next: "先看正文里点名的那个 Pod 还在不在：它被删了、重建了、或者名字改了，备份就会一直重试。确认目标 Pod 存在后，再看备份对象自己有没有写对目标。",
      },
    },
  },
  pod: {
    exportEvidence: '导出证据包',
    evidenceExported: '证据包已导出',
    evidenceFailed: '导出证据包失败',
    evidenceNeedsPermission: '没有权限：{permission}',
    backToPods: '返回 Pod 列表',
    notFoundTitle: 'Pod 不存在或已被删除',
    notFoundMessage: '它可能已经被删掉，或者被重建了 —— ReplicaSet 滚动会换掉名字里的哈希后缀。',
    notFoundSearch: '按名字找',
    refresh: '刷新',
    favorite: '收藏',
    unfavorite: '取消收藏',
    unscheduled: '未调度',
    meta: '元数据',
    expandMeta: '展开元数据',
    collapseMeta: '收起元数据',
    expandMetaTitle: '展开 Pod 元数据',
    collapseMetaTitle: '收起 Pod 元数据',
    metaRestarts: '重启',
    metaAge: '存在时间',
    metaOwner: '属主',
    metaIp: 'Pod IP',
    metaNode: '节点',
    metaNamespace: '命名空间',
    metaContainers: '容器',
    containersUnreadable: '状态读不到',
    containersUnreadableHint: '这个 Pod 的 status.containerStatuses 没读到 —— 不是「没有容器」，是没读到。',
    tabLogs: '日志',
    tabEvents: '事件',
    tabHistory: '历史',
    tabDetails: '详情',
    containers: '容器 ({count})',
    containerLogs: '容器日志',
    aiAnalyze: 'AI 分析',
    traceAiQuestion: '分析这条 trace（{traceId}）里的日志：这次请求发生了什么、卡在哪、下一步查什么',
    traceAiQuestionAny: '分析这个 trace 过滤下的日志：这次请求发生了什么、卡在哪、下一步查什么',
    aiAnalyzeSelected: '分析选中 {count} 行',
    askAiEvents: '问 AI：这些事件',
    eventsAiQuestion: '这些事件说明了什么？请给出根因、影响和下一步建议。',
    eventsAiSummary: '{pod} · {count} 条事件',
    eventsAiSummaryTruncated: '{pod} · {shown}/{total} 条事件（其余超出发送范围）',
    loadingEvents: '加载事件…',
    noEventsTitle: '该 Pod 无相关事件',
    noEventsDescription: 'Kubernetes 集群里没有报告与该 Pod 相关的事件。事件保留时间有限，短暂的事件（如调度成功）可能已过期。',
    logsLoadFailed: '日志加载失败',
    logsDisconnected: '日志连接中断',
  },
  ai: {
    subtitle: '通过 LiteLLM 统一适配 OpenAI / Anthropic / Azure / Gemini / Ollama / DeepSeek 等',
    addTitle: '添加 Provider',
    editTitle: '编辑 Provider',
    oneEnabledHint: '可以配置多个模型，但同时只启用一个。启用新的会接管当前启用的那个。',
    sharedConfigNote: '这份配置由本实例的所有登录者共享：能进这台机器的人都会看到并可用同一个模型，改动也是共享的。',
    emptyTitle: '没有 Provider',
    emptyDescription: '点击右上角添加',
    enabled: '已启用',
    isDefault: '默认',
    setDefault: '设为默认',
    enable: '启用',
    disable: '停用',
    enableTitle: '启用这个模型',
    disableTitle: '停用这个模型',
    enabledToast: '已启用 {name}',
    disabledToast: '已停用 {name}',
    edit: '编辑',
    delete: '删除',
    deleting: '删除中…',
    deleteTitle: '删除 Provider？',
    deleteDescription: '将删除 {name}。删除后新的分析将无法选择它，此操作不可撤销。',
    cancel: '取消',
    save: '保存',
    fieldName: '名称',
    fieldNamePlaceholder: '默认',
    fieldProvider: '服务商',
    fieldModel: '模型',
    fieldApiKey: 'API 密钥',
    fieldApiKeyKeepPlaceholder: '留空表示沿用已保存的密钥',
    fieldBaseUrl: 'Base URL（可选）',
    customProvider: '自定义服务商（任意 LiteLLM provider 名）',
    customProviderHint: '选不到的服务商在这里填 LiteLLM 的 provider 前缀，例如 openrouter / groq / bedrock / mistral。',
    customOpenaiCompat: '自定义 OpenAI 兼容端点（企业网关 / vLLM / LiteLLM Proxy）',
    customOpenaiCompatHint: '勾选后以 OpenAI 兼容协议（provider=openai）连接你的网关，Base URL 必填，模型名原样发送。',
    formSetDefault: '设为默认 provider',
    formEnabled: '启用这个模型',
    formEnableTakesOver: '启用它会停用现在正在用的那个模型（同时只能启用一个）。',
    fieldTemperature: '温度 Temperature（0–2）',
    fieldMaxTokens: '最大输出 Token（1–8192）',
    fieldContextWindow: '上下文窗口（token，可留空）',
    fieldContextWindowPlaceholder: '留空 = 按模型自动探测',
    fieldContextWindowHint: '决定每次最多能发多少日志证据。留空让服务端按模型目录探测（探测不到按 8192 算）；填了永远以填的为准。',
    contextWindowSummary: '上下文窗口 {tokens} token（{source}）',
    contextWindowSourceManual: '手动填写',
    contextWindowSourceAuto: '自动探测',
    contextWindowSourceFallback: '兜底值，探测不到这个模型',
    validation: {
      nameRequired: '名称不能为空',
      modelRequired: '模型不能为空',
      providerRequired: '服务商不能为空',
      apiKeyRequired: '非 Ollama 服务商需要 API 密钥',
      temperatureRange: '温度必须在 0–2 之间',
      maxTokensPositive: '最大输出 Token 必须是正数',
      maxTokensCeiling: '最大输出 Token 不能超过 {max}',
      contextWindowRange: '上下文窗口必须是 2048–2,000,000 之间的整数，或留空自动探测',
      apiBaseInvalid: 'Base URL 必须是完整的 https:// 地址',
      apiBaseHttps: 'Base URL 必须用 https://（http:// 仅允许 127.0.0.1 / localhost / ::1）',
      providerNotFound: '这个 Provider 已不存在（可能已被删除）',
    },
    fieldExtra: '高级参数（JSON，原样透传给模型）',
    // 注意：占位符在组件里拼（`extraPlaceholder`）—— 消息编译器把 `{…}` 当插值
    // 占位符，仓库里也没有字面花括号的先例。
    fieldExtraPlaceholder: '例如：',
    fieldExtraHint: '模型专属参数：top_p / seed / num_ctx（Ollama）/ thinking（Anthropic）等。留空 = 不发任何额外参数。',
    fieldExtraInvalid: '这不是合法的 JSON —— 没有保存，请改正后再存。',
    fieldExtraNotObject: '这里要的是一个 JSON 对象（花括号包起来的那种），不是数组或标量 —— 没有保存。',
    testConnection: '测试连接',
    testing: '测试中…',
    testPassed: '连接成功 — {model} 在 {ms} ms 内响应',
    // 数据流向告知。模型部署位置没有硬约束（内网自托管或外部 SaaS 都可能），
    // 所以这三句必须按当前配置选，不能写死。
    subject: 'AI 模型配置',
    askAdmin: '集群拒绝了这次读取 —— 这是集群侧的限制。',
    sendsLogsTo: '这会把 Pod 的日志片段发给',
    // 工作负载的聚合日志：不是一个 Pod 的输出，而是这个工作负载几个 Pod 的
    // 行 —— 每行带 `[pod/container]` 归属。不改措辞的话，披露说的是「Pod 的
    // 日志片段」，而实际发出去的是几个副本混在一起的行 —— 关于数据流向的假话。
    //
    // 说「可能」而不是「多个」：单副本的 Deployment、或被读者筛到只剩一个
    // Pod 的轴，发出去的就只有一个 Pod 的行 —— 后端 prompt 里也是「may
    // come from several Pods」，两处说的是同一件事。
    sendsWorkloadLogsTo: '这会把该工作负载可能来自多个 Pod 的日志行（每行带 [pod/container] 归属）发给',
    // 集群级提问已下线 —— 不再有「集群概况」这一档披露。
    // 剩下的两档：日志片段 / 事件原文（外加节点事实，第 3 片）。
    sendsEventsTo: '这会把这条 Pod 的事件原文（reason、message、次数、时间）发给',
    eventsDescription: '就这条 Pod 的事件提问',
    // 节点级提问（2026-12：节点级 AI 通路）。
    //
    // 发出去的是**节点事实清单**：状态、没就绪的原因、资源压力、CPU/内存
    // 余量、Pod 密度。里面**没有日志**—— 节点的事实是结构化的。
    //
    // 清单里可能有集群内部的对象名（节点名、Pod 名），敏感度介于日志与
    // 集群概览之间，所以单独一档措辞，不复用「日志片段」那一档。
    sendsNodeFactsTo: '这会把这个节点的事实清单（状态、原因、资源余量、Pod 密度）发给',
    sendsResourceFactsTo: '这会把提交时由后端实时读取的这个资源事实清单（含关联 Pod、后端服务与近期事件）发给',
    // 两份证据都在时（后端支持，界面目前不造这个状态）—— 披露必须按
    // **实际发出去的东西**走。说一种而实发两种，是关于数据流向的假话。
    sendsBothTo: '这会把日志片段和这段内容一起发给',
    // 兜底一档：既没有日志、也没有节点事实时发的是 context。
    // 集群级提问已下线，但这一档仍然存在（自带的 context）。
    sendsContextTo: '这会把这段内容发给',
    nodeAnalysisTitle: 'AI 节点分析',
    nodeAnalysisDescription: '把节点的事实清单发给 AI 模型分析问题所在',
    nodeFactsLabel: '节点事实清单',
    resourceFactsLabel: '资源事实清单（下方为打开时的实时快照；提交时后端会重新读取最新事实）',
    resourceAnalysisTitle: 'AI 资源诊断',
    resourceAnalysisDescription: '由后端读取集群状态、判定与关联证据，回答这个资源为什么异常',
    resourceAnalyzePrompt: '请分析这个资源当前的状态、可能根因、影响范围与下一步排查建议',
    resourceQuestionHint: '留空则默认诊断状态与根因。也可以具体问——为什么没就绪、哪个后端挂了、下一步查什么。',
    loadingResourceFacts: '正在读取集群实时事实…',
    resourceFactsUnreadable: '部分事实读不到，面板与提示中已如实标注：',
    askAiResource: '问 AI',
    nodeAnalyzePrompt: '请分析这个节点的问题所在、影响与下一步',
    // 判定的是地址的形状，不是事实：split-horizon DNS、跨网段的私网 IP
    // 都是反例。所以措辞是「看起来」，不是断言。
    endpointLocal: '。{host} 看起来是你自己网络里的地址，内容不会发到你的网络之外。',
    // 没有 api_base 时（Ollama 这类本地 provider 的默认端点）没有地址可印。
    endpointLocalNoAddress: '。它走本机默认端点，内容不会发到你的网络之外。',
    endpointDefaultRoute: '。它走 LiteLLM 的默认路由（按 provider 名选厂商端点，通常是外部的公开 API）。',
    endpointExternal: '。{host} 看起来在你的网络之外，内容会发到它上面。',
    // 事前说：读者按「分析」前要知道系统会做什么。
    //
    // 只说「会遮蔽」而不说蔽什么，就是一句无法核对的承诺 —— 所以它把
    // 规则的边界写出来（已知前缀的凭据、口令、token），而具体蔽了几处
    // 在答案旁边报数（答案回来之后才能报）。
    redactsCredentials: '发出去之前，已知前缀的凭据、口令与 token 会被替成 ***。',
    askQuestionLabel: '问题',
    askConfigure: '去配置模型',
    answerLabel: '回答',
    answerMeta: '{model} · {seconds} 秒',
    // 这次调用用了多少 token。
    //
    // **只在真的读到数时出现**：provider 不报时后端整帧不发 `usage`，界面
    // 就整项不出现 —— 「0 tokens」是一个我们没有依据的断言。
    usageNotice: '输入 {input} / 输出 {output} tokens',
    usageUnknown: '未报告',
    // 之前没跑完的尝试写出来的半截答案。
    //
    // 它们不是当前答案的一部分（新答案从零开始写），也不给角标（那些行号
    // 属于它们自己那一次发出去的片段，而坐标系已经换了）。
    previousAttemptsLabel: '之前未完成的尝试',
    previousAttempt: '第 {n} 次未完成的尝试（只写到一半）',
    // 本次遮蔽了几处疑似凭据。
    //
    // 读者问的从来不是「你有没有遮蔽」，而是「你遮蔽了什么」——这个数要能
    // 当场核对。措辞用「疑似」：规则是窄的，没蔽的不一定干净，蔽了的也不
    // 一定是真凭据。
    redactedNotice: '已遮蔽 {count} 处疑似凭据',
    denoisedNotice: '已折叠 {count} 行重复日志',
    budgetNotice: '已按证据预算裁掉前面 {count} 行',
    lineTruncatedNotice: '有一行超出证据预算，被截断后发送（标记 …[truncated] 是服务端加的，不是日志原文）',
    // 服务端取证的覆盖事实 —— 与给模型那份 prompt 里的头同一组事实。
    retrievalUnreadableNotice: '{count} 个 Pod 的日志读不到（不是没有日志）',
    retrievalSkippedNotice: '{count} 个 Pod 超过上限没读',
    retrievalScanDroppedNotice: '取证时有 {count} 行根本没扫描（到了扫描上限）',
    retrievalBudgetNotice: '取证段按证据预算裁掉前面 {count} 行',
    // 取证证据本身（服务端读回来的那几行）—— 读者要能核对模型究竟读了哪几行。
    retrievalEvidenceLabel: '服务端取证的证据',
    retrievalEvidenceSummary: '服务端取证读到的行（{count} 行，模型看到的就是这一份）',
    retrievalEvidenceJump: '跳到日志里这一行',
    retrievalEvidenceJumpLine: '跳到日志里取证的 R{line} 行',
    citeRetrievalBadgeTitle: '服务端取证的 R{line} 行',
    citeRetrievalBadgeLabel: '跳到日志里取证的 R{line} 行（与浏览器片段不是同一套行号）',
    snippetTitle: 'AI 粘贴片段分析',
    snippetDescription: '分析一段粘贴进来的日志或文本 —— 它不属于任何 Pod，也不来自本集群',
    snippetQuestionHint: '留空则默认分析根因、异常点与建议。也可以就这段文本提问——某个时间段、某个错误、某个 trace。',
    sendsSnippetTo: '这会把这段粘贴的日志片段发给',
    pasteEntry: '分析粘贴的日志',
    pasteEntryHint: '把一段日志或文本粘贴进来直接交给 AI 分析 —— 不需要先找到它对应的 Pod；发给模型前同样会遮蔽疑似凭据。',
    pastePlaceholder: '把日志片段粘贴到这里…',
    pasteSubmit: '分析这段',
    pasteLines: '{count} 行',
    answerCopy: '复制',
    answerCopied: '已复制',
    // 读者自己往上滚了之后，跟随断开了 —— 内容继续长但不再抢他的位置。
    // 这个按钮是回到正在写的那一段的出口。
    //
    // 不用「N 条新」那套：那边的尾部是**新日志到达**（另一批数据），这边
    // 的尾部是同一段流的增量 —— 内容一直在屏上，读者知道还有多少，只是
    // 位置被拉上去了。所以这里只说「最新」，不说数量。
    jumpToLatest: '跳到最新',
    // 还回来的上一条答案旁边那个出口。误触 Esc 之后答案还在，但读者需要
    // 一个能主动丢掉它的动作 —— 否则他就被锁在上一条里了。
    newQuestion: '新问题',
    // 还回来的上一条答案上面那行。上一条的依据可能已经过时（重开时上下文
    // 会重新抓），不说清的话读者会把它当成对当前问题的回答。
    restoredAnswer: '这是上一次提问的答案，重开面板时保留下来的。上下文可能已经变了。',
    historyLabel: '之前的问答',
    historyTurn: '第 {n} 轮：{question}',
    followUpSent: '继续追问时，之前的问题与回答也会一并发给模型。',
    // 答案下面那行：引用里的行号指的是哪一次运行。重启过的 Pod 只留最后一次
    // 的输出 —— 不说清，读者会把「模型说这一行说明 X」当成「这一行说明 X」，
    // 而上一轮崩溃的行根本不在片段里。只陈述我们自己的 started_at。
    evidenceWindow: '引用的行号来自这一段输出：{window}。更早的运行不在片段里。',
    analyzePrompt: '请分析这些日志的根因、异常点和建议',
    analyzeQuestionHint: '留空则默认分析根因、异常点与建议。也可以就这些行提问——某个时间段、某个错误、某个 trace。',
    // 提问框的话要对着**实际发出去的那份证据**说。
    //
    // 日志的措辞（“这些行”“某个错误”“某个 trace”）说的是日志行。节点分析
    // 发的是事实清单，事件分析发的是事件原文 —— 两者都没有“行”，而让读者
    // 去问“某个 trace”，描述的是一个并不存在的控件。
    nodeQuestionHint: '留空则默认分析节点。也可以就这些事实提问——某个维度、Pod 数量、该盯什么。',
    eventsAnalyzePrompt: '这些事件说明了什么，该怎么处理',
    eventsQuestionHint: '留空则默认分析事件。也可以就这些事件提问——某个 reason、某条 message、某种规律。',
    scopeLabel: '范围：',
    // 服务端取证 —— 让后端自己去集群取证据。
    retrievalLabel: '服务端取证',
    retrievalOn: '已开启 —— 后端会自己去集群取证据',
    retrievalOff: '关闭 —— 只用屏幕上的日志',
    retrievalHint: '给出条件，后端自己去集群取。查询语法与日志面板相同（level:err、container:app、trace:…）。',
    retrievalQueryLabel: '查询',
    retrievalQueryPlaceholder: 'level:err',
    retrievalPodLabel: '限定 Pod',
    retrievalPodPlaceholder: '留空 = 该命名空间的全部 Pod',
    retrievalSinceLabel: '时间窗起点',
    retrievalUntilLabel: '时间窗终点',
    retrievalUntilPlaceholder: '留空 = 读到最新',
    retrievalContainerLabel: '限定容器',
    retrievalContainerPlaceholder: '留空 = 全部容器',
    retrievalTailLinesLabel: '每个 Pod 取多少行',

    askRejected: '这次请求被服务端拒绝了（校验未通过）。原样重试不会成功 —— 请点「新问题」重新开始，或减少要发送的内容。',

    retrievalPreviousLabel: '读上一轮（崩溃前那个实例）',
    retrievalPreviousHint: '重启过的容器，根因在上一轮的输出里 —— 当前实例只带「进程起来了」。',
    retrievalPreviousDesc: '上一轮：',

    retrievalScopeLabel: '命名空间：',
    retrievalNamespaceLabel: '命名空间',
    retrievalNamespacePlaceholder: '例如 prod',
    retrievalNamespaceHint: '这个对象不属于任何命名空间 —— 告诉后端去哪个命名空间取证。',
    analyzeFailed: '分析失败',
    // 流被代理干净掐断（无 done 帧）：答案在屏上，但可能只写了一半。
    streamTruncated: '连接在答案写完之前断开 —— 下面的答案可能不完整',
    // 连接还开着，但一个字节都不来了（空闲看门狗掐的）：答案同样只写了一半。
    streamStalled: '模型停止返回数据 —— 下面的答案可能不完整',
    streamTruncatedByLength: '答案在输出长度上限处被截断 —— 下面的结论并不完整',
    // 读者自己按了「停止」：不是故障，但答案同样只写了一半。
    // 与 streamTruncated 是同一种边界声明 —— 差别只在成因（他按的 / 工具断的），
    // 而读者此刻要判断的是同一件事：下面这段是不是完整的。
    stoppedByReader: '已停止 —— 下面的答案只写到一半',
    // 引用角标（发给模型的第 N 行）。
    citeBadgeTitle: '发给模型的第 {line} 行',
    citeBadgeLabel: '跳到日志里这一行（发给模型的第 {line} 行）',
    noProvider: '请先在「AI 设置」中配置并启用一个模型',
    providerLoadFailed: '读取模型列表失败',
    providerLoadFailedHint: '这是服务端或网络的问题，不是「还没配模型」。稍后重试，或查后端日志。',
    providerReload: '重新加载',
    askTimeoutWithRetrieval: '请求超时 —— 还没有收到模型的第一个字。开着服务端取证时，这一步后端要先读集群日志，卡住的可能是集群读取而不是模型。',

    // 配好之后能得到什么 —— 这两种问题的上下文来源不同（PRODUCT.md）：
    // 集群级的发集群快照，Pod 日志级的发日志片段。写在这里，让「去配置」
    // 这个动作值不值得做一眼可见。
    // 不带主语：面板可能是为 Pod 开的，也可能是为工作负载或节点开的 ——
    // 写死「这条 Pod」在另外两档就是一句不对的话。
    noProviderHint: '配好之后，这里能带日志片段回答「它为什么起不来」，或带事件原文回答「发生了什么」。',
    askTimeout: '请求超时，模型没有在时限内返回',
    logAnalysisTitle: 'AI 日志分析',
    logAnalysisDescription: '把日志片段发给 AI 模型分析根因',
    // 工作负载的聚合日志：标题不能说成「日志分析」，读者问的是一个工作负载
    // 的多个副本（证据是多 Pod 的轴，不是一个进程的输出）。
    workloadAnalysisTitle: 'AI 工作负载日志分析',
    workloadAnalysisDescription: '把这个工作负载的聚合日志片段发给 AI 模型分析根因',
    // 事件入口的标题/说明 —— 证据形态不同，标题不能还说「日志分析」。
    eventsTitle: 'AI 事件分析',
    // Pod 级**服务端事实**那条路：证据在提交那一刻才由后端读集群组装
    // （判定 / 容器状态与重启 / conditions / 事件原文），前端一个字节的
    // 证据都不发。所以面板上**没有预览**可摆 —— 不摆一个「打开时的快照」，
    // 那份快照会与提交时的事实对不上。
    podFactsTitle: 'AI Pod 状态诊断',
    podFactsDescription: '由后端读取这个 Pod 的判定、容器状态与事件原文，回答它怎么了',
    podFactsLabel: 'Pod 事实（提交时由后端实时读取）',
    podFactsNoPreview: '这份证据在提问那一刻才由后端从集群读取，所以这里没有可预览的快照。',
    sendsPodFactsTo: '这会把提交时由后端实时读取的这个 Pod 的事实（判定、容器状态与重启、事件原文）发给',
    podFactsAnalyzePrompt: '请分析这个 Pod 现在的状态、可能根因与下一步排查建议',
    podFactsQuestionHint: '留空则默认诊断状态与根因。也可以具体问——为什么在重启、哪个容器坏了、下一步查什么。',
    askAiPod: '问 AI：这个 Pod 怎么了',
    // 非日志的证据（事件原文、节点事实）在面板上单开一栏：它是「一条条
    // 记录」，不是「一行行输出」，混进日志片段会让模型按日志的读法去读它。
    contextEvidenceLabel: '证据',
    logExcerpt: '日志片段（最近 {lines} 行 / {count} 字符）',
    logExcerptSelected: '日志片段（选中 {lines} 行 / {count} 字符）',
    contextAsOf: '事实读于 {time}',
    contextAsOfTitle: '{stamp} · {rel}',
    // 「发出去多少」是读者的决定：日志里有敏感内容时想少发，找三小时前那次
    // OOMKilled 时想多发。
    excerptSizeLabel: '选择发给模型的日志行数',
    aiAnalyze: 'AI 分析',
    analyzing: 'AI 正在分析…',
    analyze: '分析',
    stop: '停止',
    retry: '重试',
    // 面板开着时换了集群/命名空间：快照是按旧范围取的，还照着它提问就是
    // 拿旧证据回答新范围。所以停掉提交，并说清为什么停。
    scopeStale: '集群或命名空间已切换，这份上下文已经失效。重新打开面板再问。',
    close: '关闭',
  },
  // 跨 Pod 的历史日志检索（**可选**能力）。
  history: {
    title: '历史日志',
    description: '在整个命名空间里检索日志 —— 包括早就跑完的 Pod 与更早的运行',
    namespace: '命名空间',
    pod: 'Pod',
    podPlaceholder: '留空 = 全部 Pod',
    container: '容器',
    containerPlaceholder: '留空 = 全部容器',
    keyword: '关键词',
    keywordPlaceholder: '全文匹配',
    since: '起始时间',
    sincePlaceholder: '如 24h 或 7d',
    until: '截止时间',
    untilPlaceholder: '如 3h 或 ISO 时间',
    query: '查询语法',
    queryPlaceholder: 'level:err container:app -healthz "connection refused"',
    search: '检索',
    sort: '排序',
    sortDesc: '最新在前',
    sortAsc: '最早在前',
    traceMessageFallback: '当前未配置 trace 字段：trace 查询按日志正文子串匹配，而不是精确字段匹配',
    // `level:` 在历史后端侧是**近似**（多候选字段 OR + 正文级别词 + OTel
    // 数值区间），不是 Culprit 的分类器级别 —— 所以带级别条件时后端会在读
    // 回来之后用分类器再筛一遍。这条常驻说明让读者知道那是怎么回事。
    levelExactNote: '级别条件先由后端粗筛、再由 Culprit 的级别分类器精确判定：读入 {read} 行，筛掉 {dropped} 行',
    levelExactNoteWhy:
      '级别是 Culprit 的分类器算出来的，不是集群或日志后端里的字段 —— 历史后端只能按候选字段名、正文里的级别词和 OTel 严重度数值做近似粗筛。带级别条件时后端会把粗筛结果读回来，再用分类器精确判定一遍，所以「读入 N 行、筛掉 M 行」是两个阶段的真实数目。',
    searchFailed: '历史检索失败',
    narrowed: '时间窗超过上限（30 天），已收窄到最近一段；原始起点：{from}',
    pageOffset: '已跳过 {offset} 行',
    prevPage: '上一页',
    nextPage: '下一页',
    analyzeWithAi: '交给 AI 分析',
    // 级别芯片 / 字段芯片 / 导出 —— 与实时面板同一套。
    filterAll: '全部',
    // 级别芯片上的数字是**这一页**的计数，不是整个范围 —— 后端不给总数，
    // 而编一个数就是编一句关于集群的假事实。筛选本身是在整个范围上做的，
    // 所以读者必须知道这两个数字的范围不同。
    //
    // 只对**级别**芯片成立：字段芯片上的数字是「值的种类数」（读者点开它
    // 是为了选一个值，他要知道的正是「这个字段有几种值」）。
    //
    // 两句都要说：数字数的是**这一页**，而筛选做的是**整个范围**。实时
    // 面板的芯片数是「点这枚会看到几行」（筛选在前端，所以那个承诺做得到）；
    // 历史检索的筛选在后端、覆盖整个时间范围，后端又不给总数 —— 所以这里
    // 只能把两个范围都摆出来，不能承诺一个做不到的数。
    levelChipCountScope: '芯片上的数字是这一页的计数；筛选在整个范围上做',
    levelChipTitle: '这一页 {count} 行',
    field: '字段',
    filterField: '筛选含 {field} 字段的行',
    pickFieldValue: '选择 {field} 的一个取值',
    // 字段值芯片上的行数是**这一页**的计数 —— 点下去是**整个范围**上的
    // 后端条件，后端不给总数。所以这一行说清范围（「实时」那一份不用说：
    // 它的筛选在前端，「3 行」就是点下去会看到的行数）。
    filterByFieldValue: '{field} = {value}（这一页 {count} 行）',
    clearFieldFilter: '清除字段条件',
    regexHint: '把裸词与短语当正则（RE2 方言）',
    caseSensitiveHint: '区分大小写',
    invalidRegex: '这个正则后端编不过（反向引用与环视在 RE2 下不支持），会按字面量匹配',
    patternPanelTitle: '日志模式',
    patternPanelEmpty: '这一页没有可聚类的日志行。',
    pageNote: '直方图说的是**整个范围**（后端按时间分桶统计）；模式说的是**这一页**的行（后端只给一页）。',
    hitsWindowFloor: '没给起始时间：分布统计最近 30 天（{from} 起）',
    hitsUnavailable: '读不到日志量分布',
    // 直方图的级别口径：它是**近似**的。
    //
    // 分布是后端在对齐到等宽时间桶时数出来的 —— 要用 Culprit 的分类器精确
    // 判定就得把整个范围读回来逐行分类，那正是「廉价统计整个范围」要避
    // 开的。所以带级别条件时图按后端近似口径统计，与下面列表的精确判定可
    // 能不一致。不说出来的话，读者会拿图上的峰与列表里的行数对账，对不上
    // 却不知道差在哪 —— 那是「数据有问题」的样子，不是「口径有差别」的样子。
    hitsLevelApproximate:
      '这张图与它的总数按后端的近似口径统计（整个范围的分桶统计无法逐行精筛），与下面列表的精确判定可能有出入。',
    hitsTotal: '{total} 行（整个范围）',
    download: '下载',
    // **「不可用」与「零条」是两件事。**
    //
    // 「不可用」说的是我们与后端之间那条链路；「零条」说的是集群。后端没
    // 配或连不上时如果显示一个空列表，读者会读成「这个命名空间从来没出
    // 过事」—— 而值班的人会据此认定「没问题」。
    unavailable: '历史检索不可用',
    empty: '查过了，这个范围内没有匹配的日志',
    resultCount: '{count} 行（来自 {backend}）',
    notConfigured: '没有配置历史日志后端',
  },
  settings: {
    subtitle: '配置 Culprit 集群驾驶舱',
    aiDesc: '配置 OpenAI / Anthropic / 自定义端点，用于日志智能分析',
    configHeading: '配置',
    contextHeading: '当前集群上下文',
    clusterLabel: '集群',
    notSelected: '未选择',
    switchHint: '切换集群 / namespace 用顶栏的 combobox。',
    accountHeading: '账号',
    logout: '登出',
    logoutDesc: '清除本地会话，回到登录页',
    aboutHeading: '关于',
    aboutApp: '应用',
    aboutTheme: '模式',
    aboutStorage: '存储',
    aboutStorageValue: '主题 / 语言 / 当前集群 / namespace / 行密度（localStorage）',
    logoutConfirmTitle: '确认登出？',
    logoutConfirmBody: '登出后会回到登录页，本地会话将被清除。',
    cancel: '取消',
  },
  nav: {
    dashboard: '总览',
    // ponytail: 中文界面里不夹英文。
    //
    // 「总览 / Pods / Nodes / Events / 收藏夹」—— 三个英文夹在两个中文
    // 中间，读起来像翻译没做完。
    //
    // 规则定成：**一律中文**（Kubernetes 官方的中文文档也这么叫：Pod 是
    // 「容器组」，Service 是「服务」）。原来留了 Pod / Service 原样，是个
    // 折中 —— 但那个折中的代价是排版上的：菜单的字体是一副只含拉丁字形的
    // didone，中文落到宋体回落。于是同一列里，「容器组」是宋体、「Pod」是
    // didone —— 两副脸。而 didone 的拉丁字形和宋体的中文差得最远，所以
    // 夹在中间的那两个英文反而最扎眼。
    //
    // 全译之后，一列标签同一种文字、同一副脸，这才叫「统一」。
    pods: '容器组',
    nodes: '节点',
    services: '服务',
    workloads: '工作负载',
    access: '入口与容量',
    checks: '检查器',
    timeline: '变更时间线',
    aggregatedLogs: '聚合日志',
    events: '事件',
    favorites: '收藏夹',
    ai: 'AI 模型',
    settings: '设置',
    main: '主导航',
    tagline: '集群驾驶舱',
    // 侧栏轨态里那枚语言按钮的名字。它是**动作**（点了切到另一门语言），
    // 不是一组选项 —— 所以名字是「语言」而不是「语言选择器」。
    language: '语言',
    skipToContent: '跳到主内容',
    skipToNav: '跳到导航',
    openMenu: '打开菜单',
    home: 'Culprit 首页',
    drawerTitle: '导航菜单',
    // 徽标数的是最近 5 分钟的告警，不说窗口的话，「2」读起来像总数。
    warningBadgeHint: '最近 5 分钟的告警（{count} 条）',
    // 按钮用动作名，面板标题用产品名 —— 同名的话读屏用户会听到两个
    // 「问 Culprit」，分不清是按钮还是刚打开的面板。
    askAi: '问 AI',
    // 抽屉里的命令面板入口。⌘K 是键盘和弦，触屏上没有它 —— 而资源搜索
    // （搜 Pod 名直接跳详情）是这个产品最快的导航路径，不能在手机上结构性
    // 不可达。叫「搜索」而不叫「命令面板」：读者要的是那个能力，不是那个名字。
    search: '搜索 / 跳转',
  },
  route: {
    login: '登录',
    dashboard: '总览',
    // 页面标题跟侧栏同一套叫法 —— 一个词在一个产品里只能有一个名字。
    // 侧栏已经全译（容器组 / 服务），这里也译：标题和导航说的是同一个
    // 东西，读者不该在「容器组」和「Pod」之间做一次翻译。
    pods: '容器组',
    podDetail: '容器组详情',
    nodes: '节点',
    services: '服务',
    workloads: '工作负载',
    access: '入口与容量',
    checks: '检查器',
    timeline: '变更时间线',
    aggregatedLogs: '聚合日志',
    events: '事件',
    favorites: '收藏夹',
    ai: 'AI 模型',
    settings: '设置',
  },
  notFound: {
    title: '页面不存在',
    description: '这个地址没有对应的页面。',
    backHome: '回到总览',
  },
  state: {
    empty: '暂无数据',
    error: '加载失败',
    // 跟「加载失败」分开：请求没到后端，读者该去查网络或后端进程，
    // 而不是去猜后端返回了什么。
    networkError: '连不上后端（网络中断或超时）',
    loading: '加载中…',
    retry: '重试',
  },
  // 浏览器报告离线时的提示条。不整页降级：旧快照仍然能看，但要说清它多旧。
  offline: {
    banner: '你已离线，屏幕上是断网前的数据',
    bannerSeconds: '{seconds} 秒前',
    bannerMinutes: '{minutes} 分钟前',
  },
  // 「屏幕上的数据有多旧」——列表页断网后以前什么都不说，读者会把自己看到的
  // 那一版当成现在的真相（总览页早就有这句话）。
  stale: {
    seconds: '数据更新于 {seconds} 秒前',
    minutes: '数据更新于 {minutes} 分钟前',
    refreshFailed: '刷新失败，屏幕上是上一次的数据',
  },
  // 渲染出错（error boundary 接住）时的降级界面。
  // 「出错了」三个字不够：读者要知道自己能做什么 —— 重新载入，或者点侧栏离开。
  fatal: {
    title: '这个页面出了点问题',
    body: '这是界面的错误，不是集群的。重新载入通常能恢复。',
    reload: '重新载入',
    navStillWorks: '侧边栏还能用，可以先去看别的页面。',
    unhandled: '后台有一个操作没完成。界面其余部分不受影响。',
  },
  cluster: {
    select: '选择集群',
    search: '搜索集群…',
    empty: '没有匹配的集群',
    hintCurrent: '当前',
  },
  namespace: {
    select: '选择命名空间',
    search: '搜索命名空间…',
    empty: '没有匹配的命名空间',
    all: '所有命名空间',
    lockedOnDetail: 'Pod 详情页的命名空间由地址决定，这里改不了这一页',
    // 控件变灰的理由（无权限 / 加载失败）。不配「重试」：重试不会授予权限。
    unavailable: '命名空间列表读不到（无权限或加载失败）',
  },
  // ponytail: vue-sonner 早就装好并挂载了 Toaster，但全项目 0 次调用 toast() ——
  // 删除 Provider、删除收藏、复制日志、清空日志全靠页面重渲染表达结果，
  // 用户拿不到任何确认。toast 段把「操作结果」和「界面语言」绑在一起。
  toast: {
    providerDeleted: '已删除 Provider「{name}」',
    providerSaved: '已保存 Provider「{name}」',
    providerDefault: '已把「{name}」设为默认',
    favoriteDeleted: '已删除收藏',
    favoriteAdded: '已收藏 {name}',
    providerActionFailed: '操作失败，请重试',
    logsCopied: '已复制 {count} 行日志到剪贴板',
    logsCopyFailed: '复制失败，请检查剪贴板权限',
    logsDownloaded: '已下载 {count} 行日志',
    logsCleared: '已清空日志视图',
    aiAnswerCopied: '已复制回答',
    aiAnswerCopyFailed: '复制失败，请检查剪贴板权限',
  },
  theme: {
    label: '主题',
    light: '亮色',
    dark: '暗色',
    system: '跟随系统',
  },
  select: {
    placeholder: '请选择',
    search: '搜索 {label}…',
    empty: '没有匹配项',
  },
  log: {
    filterAll: '全部',
    severityLines: '{bucket} · {count} 行',
    // ponytail: 分类器认不出来的行单独一档。它们以前被算进 INFO，
    // 于是「INFO+ 513」说的是 513 行都没被读懂。
    severityUnknown: '未识别',
    severityUnknownLines: '未识别 · {count} 行',
    severityUnknownRow: '这一行没有可识别的级别',
    severityMapLabel: '日志位置与严重度分布',
    severityMapTitle: '严重度分布 · 点击或拖动跳转，方向键滚动',
    // `aria-valuetext`：滑块的值是像素（读屏会念「滑块 43314」），换成能听懂的
    // 说法 —— 第几行 / 共几行。
    severityMapValue: '第 {line} 行，共 {total} 行',
    // 时间直方图（按时间分桶的日志量）—— 「尖峰在哪一分钟」。
    histogramLabel: '日志量',
    histogramEmpty: '没有可按时间分桶的日志行',
    histogramSummary: '日志量随时间分布：最高一桶 {peak} 行，共 {total} 行（其中错误 {errors} 行）',
    // 后端分桶统计**数不出错误数** —— 级别字段名没有统一约定，按级别分组
    // 就得知道写在哪个字段里。这种图一个字都不提错误数：报「错误 0 行」是
    // 说谎（那不是「没有错误」，是「没算」）。
    histogramSummaryNoErrors: '日志量随时间分布：最高一桶 {peak} 行，共 {total} 行',
    histogramSummaryUnparsed: '日志量随时间分布：最高一桶 {peak} 行，共 {total} 行（其中错误 {errors} 行）；{unparsed} 行没有可解析的时间戳',
    histogramJump: '跳到第 {n} 个时间桶',
    // 查询框自动补全。
    suggestListLabel: '查询候选',
    suggestKindField: '字段',
    suggestKindValue: '取值',
    suggestKindLevel: '级别',
    suggestKindContainer: '容器',
    suggestKindPod: '副本',
    suggestKindTrace: 'trace',
    // trace 筛选生效时的可见指示（搜索框里那串 `trace:<uuid>` 不是自解释的）。
    traceFilterActive: '只看这条 trace',
    traceFilterTitle: '点一下清除 trace 筛选',
    traceAi: '分析这条 trace',
    traceAiTitle: '把这条 trace 的日志发给 AI 分析',
    // 引用跳转找不到那一行时说的话。它可能已经从缓冲里滚出去了（超出
    // 10000 行的上限），也可能已经不在了 —— 两种都是「你点的那一行不在这
    // 里」，而读者需要知道自己的引用不是假的。
    citeLineGone: '那一行已经不在当前的日志里了',
    // ponytail: 容器这一行是筛选器，不是页签。
    //
    // 它原来用 role="tablist" / role="tab" —— 没有 tabpanel，没有
    // 方向键导航，可读器却会把它念成「页签」。现在是一个按钮组，按钮
    // 用 aria-pressed 表达「选中了哪个容器」。
    containerFilterLabel: '按容器筛选',
    container: '容器',
    // 级别那一行已经有一个「全部」，这一行得说清楚自己筛的是什么。
    containerAll: '所有容器',
    searchPlaceholder: '过滤（内容 / 容器 / 级别） · / 聚焦搜索',
    selectedCount: '已选 {count} 行',
    selectionHint: '⌘/Ctrl+点击选中一行 · Shift+点击选区',
    clearSelection: '清除选择',
    regexToggle: '正则',
    caseToggle: '区分大小写',
    invalidRegex: '正则不合法 —— 按字面匹配',
    hitCounter: '命中 {n}/{total}',
    hitPrev: '上一处命中',
    hitNext: '下一处命中',
    timeRangeLabel: '时间范围',
    timeRangeAll: '不限',
    timeRange5m: '最近 5 分钟',
    timeRange15m: '最近 15 分钟',
    timeRange1h: '最近 1 小时',
    timeRange6h: '最近 6 小时',
    timeRange24h: '最近 24 小时',
    traceListLabel: 'Trace 列表',
    traceListTitle: '当前窗口的 Trace',
    traceListHint: '每行一个请求；点一条 trace 只看它的行。',
    traceListEmpty: '当前缓冲里没有带 trace 的行。',
    // 模式聚类（与聚合页 / 历史检索同一套 `LogPatterns` 组件与 `aggregatedLogs.pattern*` 文案）
    patternListLabel: '日志模式',
    patternListTitle: '这一屏的日志模式',
    patternListHint: '把当前可见的行压成十几条模板，每条带次数、错误数与样例。',
    patternListEmpty: '当前筛选范围里没有可聚类的行。',
    traceLines: '{count} 行',
    traceErrors: '{count} 个错误',
    searchLabel: '过滤日志',
    clearFilterLabel: '清除过滤',
    searchHistoryLabel: '搜索历史',
    searchHistoryClearAll: '清除全部',
    pauseLabel: '暂停 (P)',
    resumeLabel: '继续 (K)',
    followOffLabel: '关闭自动跟随',
    followOnLabel: '开启自动跟随',
    clearLabel: '清空',
    copyAllLabel: '复制全部 (C)',
    downloadLabel: '下载日志',
    shortcutsHelpLabel: '快捷键帮助 (?)',
    shortcutsTitle: '快捷键 (?)',
    shortcutsHeading: '快捷键',
    field: '字段',
    filterField: '过滤含 {field} 字段的行',
    pickFieldValue: '选 {field} 的值',
    filterByFieldValue: '{field} = {value}（{count} 行）',
    clearFieldFilter: '清除字段过滤',
    outputLabel: '日志输出（最新在下）',
    newLines: '{count} 条新 · 跳转',
    emptyTitle: '暂无日志',
    // ponytail: 读取失败和「暂无日志」是两件事。之前它们同时出现，
    // 互相矛盾：上面一条红条说读取失败，下面说等待容器输出。
    emptyWaiting: '等待容器输出…',
    emptyPaused: '日志已暂停',
    emptyFilteredTitle: '当前过滤无匹配',
    filteredOut: '{count} 行被过滤掉，',
    currentFilter: '当前条件：',
    filterQuery: '「{query}」',
    clearFilters: '清空过滤',
    filterTraceTitle: '按 trace_id 过滤: {traceId}',
    filterTraceLabel: '按 trace_id {traceId} 过滤',
    collapseJson: '折叠 JSON',
    expandJson: '展开 JSON',
    toggleJsonLabel: '切换 JSON 展开',
    collapse: '收起',
    expandRemaining: '展开剩余 {count} 字',
    moreChars: '+{count} 字',
    moreActions: '更多',
    menuToggleWrap: '切换自动换行',
    menuClear: '清空当前屏幕',
    clearConfirmTitle: '清空当前日志？',
    clearConfirmBody: '这一屏的内容会被清掉，集群里的日志不受影响。',
    clearConfirmOk: '清空',
    clearConfirmCancel: '取消',
    wrapStateOn: '已开启',
    wrapStateOff: '已关闭',
    foldTooltip: '本组 ×{count}（点击展开全部）',
    foldMore: '… 共 {count} 条',
    foldTitle: '本组 {count} 条相同的日志 · 点击展开',
    linesUnit: '行',
    localTime: '本地时间 {tz}',
    localTimeHint: '时间列显示的是本机时区的时间',
    windowFull: '窗口只装最近 {lines} 行',
    // ponytail: 写清会拉多少。
    //
    // 这个动作把回填窗口从 500 行放大到后端上限 5000 行，而且**只给一次**
    // —— 再点没有更多可拿，按钮直接消失。读者点下去之前不知道它要拉 10 倍
    // 的数据（内网 apiserver 也会真的去读那 5000 行），所以写进按钮里。
    loadEarlier: '加载更早（最多 5000 行）',
    // 上一个实例（崩溃前那一轮）。只在容器重启过时才有意义。
    previousInstanceLabel: '上一轮',
    previousInstanceOff: '查看崩溃前的日志（上一个实例）',
    previousInstanceOn: '正在看崩溃前的日志（上一个实例）',
    previousInstanceBadge: '上一个实例的日志',
    // 「它没崩过」不是「读失败了」—— 读者该做的动作完全不同。
    noPreviousInstance: '这个容器从未重启过，没有崩溃前的日志可看',
    noPreviousInstanceBadge: '没有上一轮',
    live: '实时',
    paused: '已暂停',
    disconnected: '连接已断开',
    // 403：既不是暂停也不是断开。重试不会授予权限，而「连接已断开」会把
    // 读者引去查网络 —— 方向是错的。
    denied: '没有权限读取',
    scrollHint: '滚动到底部查看最新',
    autoFollow: '自动跟随',
    help: {
      focusSearch: '聚焦搜索',
      errorsOnly: '仅显示 error（再按取消）',
      pause: '暂停 / 继续',
      clear: '清空日志',
      jumpError: '下一条 / 上一条 error',
      jumpHit: '下一处 / 上一处搜索命中',
      querySyntax:
        '直接输关键词就行（内容 / 容器 / 级别都会匹配）。可选语法：level:err · container:app · -排除 · "精确短语"。两个开关：.* 把词当正则，Aa 区分大小写。',
      scroll: '向下 / 向上滚动 5 行',
      toggle: '显示 / 隐藏快捷键说明',
    },
  },
  palette: {
    placeholder: '输入命令、页面或操作…',
    // 屏读器的名字和说明。视觉上不给它们位置：面板的标题就是搜索框的
    // placeholder，说明是底下那排页脚提示。
    dialogTitle: '命令面板',
    dialogDescription: '输入以搜索页面、操作和 Pod；方向键选择，回车打开。',
    noResults: '未找到结果。',
    navGroup: '导航',
    resourcesGroup: '资源',
    resourcesEmpty: '没有匹配的 Pod',
    resourcesTypeToSearch: '输入至少 2 个字符以搜索 Pod',
    actionsGroup: '操作',
    shortcutsTitle: '快捷键',
    footer: {
      select: '选择',
      open: '打开',
      close: '关闭',
      allShortcuts: '全部快捷键',
    },
    shortcuts: {
      openPalette: '打开命令面板',
      quickNav: '快速跳转：先按 g，再按 d 总览 / p Pod / l 聚合日志 / n 节点 / e 事件 / f 收藏夹',
      showPanel: '显示快捷键面板',
      searchNative: 'LogViewer 搜索（保留原生行为）',
      logPanelScope: '仅在日志面板内生效',
    },
    actions: {
      refresh: '刷新当前页面',
      jumpToPod: '跳到 Pod',
      shortcuts: '显示快捷键面板',
      pasteLogs: '分析粘贴的日志…',
    },
  },
}
