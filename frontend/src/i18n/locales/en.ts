export default {
  login: {
    username: 'Username',
    usernamePlaceholder: 'Username',
    passwordPlaceholder: 'Password',
    bearerOnly: 'This server sets API_TOKEN and has no browser sign-in enabled.',
    bearerOnlyCli: 'Send this header when calling the API:',
    openHint: 'This server has no sign-in. Step right in to see its clusters.',
    openEnter: 'Continue',
    unconfigured: 'This server has no sign-in method configured.',
    unconfiguredHint: 'Set AUTH_PROVIDER or API_TOKEN; for local development set ALLOW_OPEN_MODE=true to run without sign-in.',
    chooseMethod: 'Sign-in method',
    providerLabel: {
      teleport: 'Teleport',
      credentials: 'Cluster credentials',
      jumpserver: 'JumpServer',
    },
    preflight: {
      ready: 'Preconditions look good',
      blockedCount: '{n} preparation item(s) left',
      recheck: 'Check again',
      checking: 'Checking…',
      prepare: 'Finish preparation for me',
      preparing: 'Preparing…',
      prepareFailed: 'Preparation failed — try again',
      passedSummary: '{n} passed: {labels}',
      proxyLabel: 'Teleport proxy address',
      proxyPlaceholder: 'proxy.example.com:443',
      accountNote: 'You also need your Teleport username and password (plus the 6-digit code if MFA is enabled).',
      credentialsNote: 'You also need a kubeconfig that can reach the cluster, or the API Server URL plus a token / username and password.',
    },

    credMode: {
      kubeconfig: 'Paste kubeconfig',
      server: 'API URL + token',
    },
    kubeconfigLabel: 'kubeconfig',
    kubeconfigRequired: 'Paste your kubeconfig first',
    serverRequired: 'Enter the API Server URL',
    serverInvalid: 'The API Server URL is incomplete or malformed (e.g. https://10.0.0.5:6443)',
    tokenRequired: 'Enter a token',
    basicRequired: 'Enter the cluster username and password',
    kubeconfigPlaceholder: 'Paste your kubeconfig here',
    serverLabel: 'API Server URL',
    serverPlaceholder: 'https://10.0.0.5:6443',
    tokenLabel: 'Token',
    tokenPlaceholder: 'Cluster token',
    bearerTokenPlaceholder: 'Token',
    basicUserLabel: 'Cluster username',
    basicPasswordLabel: 'Cluster password',
    basicUserPlaceholder: 'Cluster username',
    basicPasswordPlaceholder: 'Cluster password',
    useBasicAuth: 'Use username and password',
    useTokenAuth: 'Use a token',
    tlsInsecureLabel: 'Self-signed certificate (skip check)',
    moreOptions: 'More options',
    advancedSettings: 'Advanced settings',
    mfaLabel: 'Verification code (MFA)',
    mfaPlaceholder: '6 digits',
    mfaLink: 'Using two-factor auth? Enter a code',
    mfaHint: 'This server asks for a second factor. Enter the 6-digit code from your authenticator.',
    jumpserverUrlLabel: 'JumpServer URL',
    jumpserverUrlPlaceholder: 'https://jms.example.com',
    orgLabel: 'Organization',
    orgPlaceholder: 'Blank for default org',
    kokoHostLabel: 'SSH host',
    kokoPortLabel: 'SSH port',
    knownHostsLabel: 'Host key (known_hosts)',
    insecureHostKeyLabel: 'Skip host key check',
    reasonLabel: 'Reason',
    k8sTokenLabel: 'Kubernetes token',
    clustersUnavailable: 'Signed in, but could not list your clusters.',
    clustersUnavailableHint: 'Usually temporary — try again in a moment rather than opening the server\'s own cluster.',
    retryClusters: 'Try again',
    optional: '(optional)',
    otpPlaceholder: '6 digits',
    submitting: 'Signing in…',
    submit: 'Sign in',
    verifiedAs: 'Authenticated as {user}',
    clusterLabel: 'Cluster',
    clusterCount: '({count} available)',
    clusterPlaceholder: 'Pick a cluster',
    connecting: 'Connecting…',
    connect: 'Continue',
    relogin: 'Sign in with another account',
    failed: 'Sign-in failed',
    clusterFailed: 'Could not connect to cluster',
    statusUnavailable: 'Could not read the sign-in status from the server.',
    retryStatus: 'Try again',
    noClusters: 'Signed in, but no Kubernetes clusters are available.',
    noClustersHint: 'Check the server kubeconfig or your account permissions, then sign out and back in.',
    logoutFailed: 'Sign-out failed — the server session may still be active.',
    placeholder: {
      jumpserver_org: 'Blank for default org',
      koko_host: 'Same as host above',
      koko_port: 'Default 2222',
      known_hosts: 'Optional ssh-keyscan output',
      reason: 'Optional audit reason',
      k8s_token: 'Only for manual-input accounts',
    },
    field: {
      token: 'Access token',
      password: 'Password',
      otp: 'Verification code',
      kubeconfig: 'kubeconfig',
      server: 'API Server URL',
      bearer_token: 'Token',
      cluster_user: 'Cluster username',
      cluster_password: 'Cluster password',
      insecure: 'Skip TLS check',
    },
  },
  dashboard: {
    updatedAt: 'Updated {time}',
    updatedTitle: '{stamp} · {rel}',
    // ponytail: scale only — see the zh-CN note. Every number in this line
    // used to be repeated further down the same screen.
    compactStats: '{total} pods · {nodes}',
    nodesReadyCount: '{ready}/{total} nodes ready',
    nodesUnreadable: 'node info not readable',
    refresh: 'Refresh',
    refreshFailed: 'Refresh failed — still showing the last snapshot',
    // The old snapshot stays on screen across a namespace switch (see
    // staleScope) but no longer describes the current scope — say so.
    switchingScope: 'Switching scope — still showing {scope}',
    actionRequired: 'More to handle',
    actionHint: 'Follow a link to investigate',
    // Verdict-bucket names, not phase names — the same words as
    // `pods.filterBroken` (Broken) and `pods.filterWatch` (Needs a look).
    actionBrokenPods: 'Broken pods: {count}',
    actionBrokenPodsDetail: 'The Pods page is already filtered to Broken',
    actionWarningEvents: 'Warning events: {count}',
    actionWarningEventsDetail: 'The Events page is already filtered to Warning',
    actionWarningEventsRepeated: 'the same alert has repeated {count} times',
    actionNodesNotReady: 'Nodes not ready: {count}',
    actionNodesNotReadyDetail: 'Node Ready {ready}/{total}',
    actionNeedsAttention: 'Pods needing a look: {count}',
    actionNeedsAttentionReadyDetail: 'The pods page is filtered to pods needing a look, sorted by not-ready containers',
    // The sub-line names the one to look at.
    //
    // The action row says "how many", not "who": the big number is **one**
    // pod's restart count, and nothing on the line says whose it is — a
    // reader takes it for "284 pods". This screen answers "who first", and
    // giving the count while dropping the identity pushes that question
    // back at the reader.
    //
    // Two parts: the name is **content** (who), the rest is a **navigation
    // contract** (what clicking shows). The sub-line used to carry only the
    // latter, taking the content's place.
    culpritPlain: '{name}',
    statHealth: 'Health',
    statPods: 'Total pods',
    statPodsRunning: 'Running {count}',
    statAlerts: 'Alerts',
    statAlertsHint: 'Last 5 min',
    statNodes: 'Nodes',
    nodesReady: 'Ready',
    heroEyebrow: 'The one thing to handle',
    heroAllClear: 'All good',
    heroAllClearHint: 'Nothing needs your attention',
    heroRunningFact: '{running} / {total} pods are Running',
    heroOpen: 'Take a look',
    // The "Ask AI" entry on the triage board. The prefilled question has to be
    // this action item's own words — "what happened" hands the work back.
    askAi: 'Ask AI',
    askAiAbout: 'Ask AI: {topic}',
    askAiQuestionWhy: '{topic} — why?',
    askAiQuestionWhat: '{topic} — what does that mean?',
    phaseDistribution: 'Pod phase distribution',
    restartLeadGap: '{count} more than 2nd place',
    restartLeadTie: 'Level with 2nd place',
    unitBrokenPods: 'broken pods',
    unitNotReadyNodes: 'nodes not ready',
    // 「最高」的对照：这一行的标签是条目计数（N pods），主位上的大数字是
    // 单个 Pod 的最高重启次数。不标出来就是一行两种度量语义。
    unitRestarts: 'restarts · worst',
    unitNotReadyContainers: 'containers not ready',
    unitWarningEvents: 'warning events',
    recentActivity: 'Recent activity',
    recentActivityWindow: 'Last 1h',
    recentActivityEmpty: 'Quiet — no events in the last hour',
    recentActivityUnreadable: 'Events not readable — no permission or the read failed',
    frequentRestarts: 'Frequent restarts',
    // Same quiet line as the left card: the empty state is one line, not a
    // big empty box.
    frequentRestartsEmpty: 'Quiet — no pods restarting frequently',
    nowRunning: 'Running now',
    nowRunningEmpty: 'No pods in this scope',
    nowRunningAll: 'See all {count} in the pod list',
    // Zero clusters is 'cannot read', not 'nothing here' — and never a blank
    // page or an endless spinner.
    noCluster: 'No clusters available in this session',
    noClusterHint: 'Ask an admin to grant at least one cluster in kubeconfig or Teleport, then sign in again',
  },
  // ponytail: verdict vocabulary lives here only — one fact, one wording.
  // See zh-CN.ts. These are the interface's own judgements, not K8s field
  // values, so the English locale says them in English.
  verdict: {
    frequentRestarts: 'Frequent restarts',
    frequentRestartsLabel: 'Frequent restarts: restarted {count} times, needs a look',
    // 「频繁重启」 is this product's own coinage, not a K8s field value, so it
    // is not in the lib/k8sTerms dictionary — and the read-only `viewer` is
    // exactly the reader who needs it explained. Same entry point as the K8s
    // terms, via ReasonChip's explicit explanation.
    frequentRestartsWhat: 'Anything past 10 restarts is marked "needs a look". The ladder is 10 / 100 / 1000 and it only decides whether a pod is worth mentioning, not whether it is well — a pod that restarted 21,320 times is still Running. It has not failed. It needs a person.',
    frequentRestartsNext: 'Start from the "current instance since" line in the log status bar: a restart replaces a run, so the log only covers what came after it, and the earlier crashes are not on this screen. Then read the container reason and the events tab.',
    // The container axis has its own WARNING drivers (running but not ready /
    // state unreadable). Before, only an error container got a chip.
    containerNotReady: 'Not ready',
    containerNotReadyWhat: 'The container is running, but its readiness probe is failing — it started, yet it does not serve.',
    containerNotReadyNext: 'Check the readiness probe, then the events tab and the reason on its last restarts.',
    containerStateUnreadable: 'State unreadable',
    containerStateUnreadableWhat: 'Reading this container\'s runtime state returned nothing (the apiserver gave no state). Unreadable is not healthy — it is unknown.',
    containerStateUnreadableNext: 'Reload the page; if it still says unreadable, confirm kubelet and the apiserver are both responding.',
    evidenceWindow: 'Current instance: {detail}',
  },
  // ponytail: see zh-CN.ts. The phase names are K8s API field values — the
  // same words kubectl prints — so the English locale keeps them verbatim.
  phase: {
    Running: 'Running',
    Pending: 'Pending',
    Failed: 'Failed',
    Succeeded: 'Succeeded',
    Unknown: 'Unknown',
  },
  // ponytail: see zh-CN.ts. Event types are K8s API field values too.
  eventType: {
    Warning: 'Warning',
    Normal: 'Normal',
  },
  pods: {
    // When the list is not readable, the subtitle must not say "0" \u2014
    // that is a false fact about the cluster.
    subtitleDenied: 'Pod list not readable',
    subject: 'the pod list',
    subtitle: '{count} · {namespace}',
    // Filtered: the table shows {shown}, the cluster holds {total}.
    subtitleFiltered: '{shown} of {total} after filtering · {namespace}',
    filterAll: 'All',
    filterBroken: 'Broken',
    filterWatch: 'Needs a look',
    filterOk: 'Healthy',
    attentionOnly: 'needs attention',
    attentionOnlyCount: 'needs attention: {count} pod(s) need a look',
    filtersLabel: 'Pod list filters',
    filterByStatus: 'Filter by status',
    searchPlaceholder: 'Search pod / container / node',
    searchLabel: 'Search',
    filteringLabel: 'Filter:',
    resultCount: '{count} results',
    empty: 'No matching pods',
    emptySearch: 'No pods match “{query}”',
    emptyStatus: 'No pods match “{status}”',
    emptyHint: 'Adjust the search term, or switch the namespace / status filter',
    emptyActiveFilters: 'Current filters: {filters}',
    filterSearch: 'search “{query}”',
    filterStatus: 'status “{status}”',
    clearFilters: 'Clear filters',
    refresh: 'Refresh',
    colName: 'Name',
    colNamespace: 'Namespace',
    colStatus: 'Status',
    colContainers: 'Containers',
    colRestarts: 'Restarts',
    colNode: 'Node',
    colAge: 'Age',
    densityCompact: 'Compact',
    densityStandard: 'Standard',
    densityLoose: 'Comfortable',
    densityLabel: 'Row density',
    largeListHint: '{count} pods loaded at once (the list is currently fetched whole and sorted/filtered in the browser)',
    viewDetail: 'View details for {name}',
    // The verdict joins the accessible name — twenty buttons that all read
    // 'View details for X' cannot tell a screen reader which pod needs a look
    // (07-P2-21).
    viewDetailWithVerdict: 'View details for {name}, {verdict}',
    containersReady: '{ready} of {total} containers ready',
    containersUnreadable: 'state unreadable',
    containersUnreadableHint: 'status.containerStatuses could not be read for this Pod — that is not "no containers", it is "we could not read it".',
    containerNotReady: 'running, but not ready',
    containerReady: 'ready',
    restartsCount: '{count} restarts',
    loading: 'Loading pods…',
    pageRange: '{from}–{to} of {total}',
    perPage: 'Per page',
    perPageCount: 'Items per page',
    pageOf: 'Page {page} of {total}',
    prevPage: 'Previous page',
    nextPage: 'Next page',
  },
  nodes: {
    subtitle: '{total} nodes · {ready} Ready · {pods} pods · {pct}% online',
    subtitleEmpty: 'No nodes yet',
    subtitleDenied: 'Node list not readable',
    refresh: 'Refresh',
    issueNotReady: 'NotReady · node offline',
    issueCpuHeadroom: 'CPU over-committed · only {pct}% allocatable',
    issueMemoryHeadroom: 'Memory over-committed · only {pct}% allocatable',
    // The rest of the node verdict dimensions (2026-12: node-level AI path).
    issueResourcePressure: 'Resource pressure · {which}',
    issueNetwork: 'Node network unavailable',
    issuePodOverCapacity: '{count} pods over the node cap',
    issueNotReadyPods: '{count} pods not ready',
    pressureMemory: 'memory',
    pressureDisk: 'disk',
    pressurePid: 'PID',
    pressureUnknown: 'unknown dimension',
    // The **reason** a node is not ready — kubelet's own words. A verdict
    // built on the Ready condition alone has no such line, yet it is
    // exactly what the reader wants to know.
    notReadyReason: 'Reason: {reason}',
    notReadyMessage: '{message}',
    // Dimensions that could not be read. These are NOT "healthy dimensions"
    // — the interface has to say so.
    unreadableDims: '{count} unreadable',
    unreadableDimsTitle: 'These dimensions could not be read (permissions or not provided by the apiserver): {dims}',
    // Node-level asking (2026-12: node-level AI path).
    askAiAbout: 'Ask AI: what is wrong with {name}?',
    aiQuestionNotReady: 'What is wrong with this node? {count} nodes in the cluster are not ready.',
    aiQuestionGeneral: 'How is this node doing? What should I watch out for?',
    aiSummary: '{total} nodes · {ready} ready · {notReady} not ready',
    aiUnavailable: 'Node facts could not be read — there is no evidence to ask about.',
    statTotal: 'Total nodes',
    statReady: 'Ready',
    statReadyHint: '{count} not ready',
    statPods: 'Total pods',
    podsRunning: 'running now',
    podCapTitle: 'Node cap: {max} pods (kubelet --max-pods, from allocatable.pods)',
    podCap: 'cap',
    podCountUnreadable: 'unreadable',
    podOverCap: '{count} over the node cap — the scheduler will refuse new pods',
    memory: 'Memory',
    loading: 'Loading nodes…',
    emptyTitle: 'No nodes',
    emptyDescription: 'This cluster has not registered any node yet',
    // Finding the NotReady one among 50 nodes used to mean scrolling — while
    // the stat card at the top already said "2 not ready" with no way to see
    // them.
    filtersLabel: 'Filter nodes',
    filterByStatus: 'Filter by status',
    filterAll: 'All',
    filterReady: 'Ready',
    filterNotReady: 'Not ready',
    searchPlaceholder: 'Search name, role, OS…',
    searchLabel: 'Search nodes',
    clearSearch: 'Clear search',
    clearFilters: 'Clear filters',
    // "No match" is NOT "this cluster has no nodes" — the latter is a false
    // statement about the cluster.
    emptyFilteredTitle: 'No matching nodes',
    emptyFilteredDescription: 'The current filter matches none of the {total} nodes.',
    // A filtered node list is not "this cluster has no nodes". The two
    // need different words and different exits, or the reader mistakes a
    // permission problem for a fact about the cluster.
    permissionTitle: 'Not allowed to view nodes',
    permissionDescription:
      'The cluster refused this read. This does not mean the cluster has no nodes — pods are running on nodes that the access control has filtered out. What you may read comes from the kubeconfig credentials or Teleport role; Culprit adds no gate of its own.',
    permissionHint: 'Node details are still available from the pod detail page',
  },
  // Resource usage (metrics.k8s.io). Three pages share one vocabulary — the
  // same number printed two ways on two pages reads as two different facts.
  metrics: {
    title: 'Resource usage',
    // "Cannot read" is a fact, not an empty state. metrics-server missing,
    // filtered, or forbidden all land here, and the page has to say so
    // rather than draw an empty chart.
    unreadableTitle: 'Cannot read resource usage',
    // Short marker after a category name on the chart axis (the axis is narrow).
    unreadableShort: 'unreadable',
    unreadableHint: '{reason}. This is not "no usage" — it could not be read.',
    // A failed request (network, backend 500) is a different thing from
    // "cannot read": the first can be retried, the second cannot.
    failedTitle: 'Failed to read usage',
    failedHint: 'The request did not complete (HTTP {status}). It can be retried.',
    // Chart description for screen readers.
    chartLabel: 'Resource usage: {reporting}/{total} nodes reporting',
    chartLabelUnknown: 'Resource usage',
    // The two dimensions.
    cpu: 'CPU',
    memory: 'Memory',
    // Node page card.
    nodeUsage: 'Usage',
    nodeUsageUnreadable: 'Usage could not be read',
    // Pod detail page.
    containerUsage: 'Container resource usage',
    containerUsageUnreadable: 'Container usage could not be read',
    // Overview block.
    clusterUsage: 'Cluster resource usage',
    // How many nodes reported — "3/4 nodes reporting" says more than
    // "some nodes have no data".
    nodesReporting: '{reporting}/{total} nodes reporting',
    nodesReportingUnknown: 'Node count could not be read',
    // No node reported (the API works but has no data) — different from
    // "cannot read".
    noReporting: 'No node is reporting usage',
    noReportingHint: 'The metrics API is reachable, but no node in this cluster is reporting usage.',
  },
  // Message-sentence explanations for events. lib/eventExplain.ts lists which
  // patterns are covered; the copy lives here — the UI follows the browser
  // language, so an English UI must pop English explanations.
  eventExplain: {
    readinessProbeFailed: {
      what: 'The readiness probe failed: the container is up but its health check does not pass, so it is not serving traffic yet.',
      next: 'Check that the probed address and port work inside the container; an unready dependency also fails probes.',
    },
    livenessProbeFailed: {
      what: 'The liveness probe failed: kubelet considers the container unhealthy and will restart it.',
      next: 'Look for a hung or deadlocked app; a probe timeout that is too short also kills slow-starting services.',
    },
    startupProbeFailed: {
      what: 'The startup probe failed: the container is still starting, so kubelet has not begun liveness or readiness checks yet.',
      next: 'First check that the probed address and port work inside the container; when the app starts slower than the probe tolerates, raise failureThreshold or periodSeconds rather than looking at the liveness probe.',
    },
    imagePullSecret: {
      what: 'An image pull secret could not be retrieved, so pulling the image will likely fail next.',
      next: 'Check the secret name and namespace, and that it exists with registry credentials in it.',
    },
    backoffRestart: {
      what: 'The container keeps crashing; kubelet is restarting it on a back-off interval.',
      next: 'Read the last lines of the container log: wrong command, missing config, or an unready dependency is the usual cause.',
    },
    oomKilled: {
      what: 'The container exceeded its memory limit and the kernel killed it.',
      next: 'Raise resources.limits.memory, or look for memory leaks and oversized caches in the app.',
    },
    imagePullFailed: {
      what: 'Pulling the image failed: the image name, tag, or registry address is wrong.',
      next: 'Verify the image reference; for private registries also check pull credentials and network reachability.',
    },
    volumeMountFailed: {
      what: 'A volume mount failed, so the container cannot start.',
      next: 'Check that the PVC is bound, the StorageClass exists, and read the storage plugin (CSI) errors.',
    },
    schedulingFailed: {
      what: 'No node can fit this pod: the scheduler found no node with enough resources.',
      next: 'Read what the parentheses say is missing (cpu, memory, ports, or taints), then add nodes or lower the requests.',
    },
    evicted: {
      what: 'The node was under resource pressure and kubelet evicted this pod.',
      next: 'Its controller will recreate it; to prevent it, fix the node pressure (memory or disk) or the pod resource limits.',
    },
    createContainerFailed: {
      what: 'The container was never created: kubelet failed while setting it up.',
      next: 'Usually a wrong command, environment variable, or mount in the container spec — compare against the Deployment.',
    },
    clickToExplain: 'Click for what this message means',
  },
  services: {
    subtitle: '{total} services',
    subtitleWithIssues: '{total} services · {count} unreachable',
    subtitleFiltered: '{shown} of {total} services after filtering',
    subtitleFilteredWithIssues: '{shown} of {total} services after filtering · {count} unreachable',
    subtitleEmpty: 'No services yet',
    subtitleDenied: 'Service list not readable',
    refresh: 'Refresh',
    loading: 'Reading services…',
    healthy: 'Nothing to report',
    issueNoEndpoints: 'No ready addresses behind it',
    issueNoEndpointsWithNotReady: 'No ready addresses behind it ({count} not ready)',
    issueNoPorts: 'No port declared',
    issueEndpointsUnreadable: 'Ready addresses unreadable',
    issueSingleEndpoint: 'One ready address · no redundancy',
    endpointsUnreadable: 'unreadable',
    endpointsUnreadableNotice: 'Some services on this page have an unreadable endpoint count — that is not "no addresses behind them", it is "we could not read it".',
    unreadableDims: 'Unreadable: {dims}',
    statTotal: 'Total',
    statUnreachable: 'Unreachable',
    statUnreachableHint: 'selector matches pods, but none are ready',
    statNoRedundancy: 'Needs a look',
    statNoRedundancyHint: 'one ready address, or the count is unreadable',
    filtersLabel: 'Filter services',
    filterByStatus: 'Filter by status',
    filterAll: 'All',
    filterError: 'Unreachable',
    filterWarning: 'Needs a look',
    filterOk: 'OK',
    searchPlaceholder: 'Search name, namespace, selector…',
    searchLabel: 'Search services',
    clearSearch: 'Clear search',
    clearFilters: 'Clear filters',
    colName: 'Name',
    colNamespace: 'Namespace',
    colType: 'Type',
    colClusterIp: 'Cluster IP',
    colEndpoints: 'Ready addresses',
    colPorts: 'Ports',
    colAge: 'Age',
    emptyTitle: 'No services yet',
    emptyDescription: 'There are no Services in this namespace.',
    emptyFilteredTitle: 'No services match',
    emptyFilteredDescription: '0 rows under the current filter, {total} services in scope.',
    permissionTitle: 'No permission to view services',
    permissionDescription: 'The cluster refused this read — the limit is on its side.',
    permissionHint: 'What you may read comes from the kubeconfig credentials or Teleport role; Culprit adds no gate.',
  },
  workloads: {
    subtitle: '{total} {kind}',
    subtitleWithIssues: '{total} {kind} · {count} troubled',
    subtitleFiltered: '{shown} of {total} {kind} after filtering',
    subtitleFilteredWithIssues: '{shown} of {total} {kind} after filtering · {count} troubled',
    subtitleEmpty: 'No {kind} yet',
    subtitleDenied: 'Workload list not readable',
    refresh: 'Refresh',
    loading: 'Reading workloads…',
    healthy: 'Nothing to report',
    issueNoneReady: 'No replica is ready',
    issuePartialReady: 'Ready {ready}/{desired}',
    issueUpdateStalled: 'Rollout unfinished',
    issueProgressDeadlineExceeded: 'Rollout timed out (progress deadline exceeded)',
    issueReplicasUnreadable: 'Replica count unreadable',
    replicasUnreadable: 'unreadable',
    replicasUnreadableNotice: 'Some workloads on this page have an unreadable replica count — that is not "no replica is ready", it is "we could not read it".',
    unreadableDims: 'Unreadable: {dims}',
    statTotal: 'Total',
    statUnavailable: 'Unavailable',
    statUnavailableHint: 'no replica is ready at all',
    statPartial: 'Needs a look',
    statPartialHint: 'partially ready, rollout unfinished, or the count is unreadable',
    kindsLabel: 'Workload kind',
    kindDeployment: 'Deployment',
    kindStatefulSet: 'StatefulSet',
    kindDaemonSet: 'DaemonSet',
    kindReplicaSet: 'ReplicaSet',
    filtersLabel: 'Filter workloads',
    filterByStatus: 'Filter by status',
    filterAll: 'All',
    filterError: 'Unavailable',
    filterWarning: 'Needs a look',
    filterOk: 'OK',
    searchPlaceholder: 'Search name, namespace, image…',
    searchLabel: 'Search workloads',
    clearSearch: 'Clear search',
    clearFilters: 'Clear filters',
    colName: 'Name',
    colNamespace: 'Namespace',
    colDesired: 'Desired',
    colReady: 'Ready',
    colImages: 'Images',
    colAge: 'Age',
    colLogs: 'Logs',
    viewLogs: 'View aggregated logs for {name}',
    emptyTitle: 'No {kind} yet',
    emptyDescription: 'There are no {kind} objects in this namespace.',
    emptyFilteredTitle: 'No {kind} match',
    emptyFilteredDescription: '0 rows under the current filter, {total} {kind} in scope.',
    permissionTitle: 'No permission to view workloads',
    permissionDescription: 'The cluster refused this read — the limit is on its side.',
    permissionHint: 'What you may read comes from the kubeconfig credentials or Teleport role; Culprit adds no gate.',
  },
  aggregatedLogs: {
    title: '{name} · Aggregated logs',
    subtitlePods: '{read}/{total} Pods with logs',
    // "N shown / M on the axis". Without it a filtered subset reads as the whole axis.
    subtitleLines: '{shown} of {total} lines shown',
    // With a query, the denominator counts the **matching** lines, not every
    // line on the axis — the two differ, so say which one it is.
    subtitleFiltered: 'filtered by “{query}”',
    subtitleUnreadable: '{n} unreadable',
    subtitleSkipped: '{n} skipped',
    subtitleTruncated: 'showing the latest {shown} lines',
    // Only shown when a window is set: no window means nothing to say about one.
    subtitleWindow: 'window {window}',
    // 上一轮（崩溃前）的日志 —— 必须说出来。
    subtitlePrevious: 'previous instance (before the restart) logs',
    noPreviousTitle: '{n} Pods never restarted — no previous instance to read',
    windowUntil: 'until {until}',
    windowBetween: '{from} until {to}',
    untilLabel: 'End time',
    untilTitle: 'Only read logs up to this time',
    untilInputLabel: 'End time (local)',
    untilLatest: 'Latest',
    untilApply: 'Apply',
    untilInvalid: 'Pick a valid local time',
    subtitleDenied: 'logs unreadable',
    back: 'Back to workloads',
    refresh: 'Refresh',
    loading: 'Reading aggregated logs…',
    // Live follow (GET /logs/aggregate/stream): off by default; the reader opts in.
    live: 'Live',
    liveOn: 'Live',
    pauseLive: 'Pause live',
    resumeLive: 'Follow live',
    pauseLiveTitle: 'Close the stream; the lines on screen stay',
    resumeLiveTitle: "Follow this workload's new log lines",
    liveDisconnected: 'Live connection closed — refresh to re-read the axis',
    liveForbidden: 'The cluster refused log reads for this workload',
    liveUnsupported: 'Live streaming is unavailable here (no EventSource support)',
    unreadableTitle: '{n} Pods whose logs could not be read',
    skippedTitle: '{n} Pods skipped over the cap',
    selectorUnreadable: 'This workload\'s selector could not be read — we cannot tell which Pods it has, so we cannot say it has none.',
    redactedNotice: '{count} suspected credentials masked',
    // Header action: send the currently filtered lines to the AI analysis.
    // Same label as on the pod detail page.
    aiAnalyze: 'AI analysis',
    // The button is disabled when no line is left; the title says why —
    // a button that will not click without a reason reads as broken.
    aiAnalyzeEmpty: 'The current filter leaves no line to analyze',
    download: 'Download',
    downloadEmpty: 'The current filter left no lines to download',
    copyAll: 'Copy all',
    copyEmpty: 'The current filter left no lines to copy',
    emptyTitle: 'No logs',
    emptyDescription: 'None of this workload\'s Pods has any readable log lines.',
    // With a window set, saying "this workload has no logs" is a lie — it may
    // have logs outside the window. This is a claim about the window only, and
    // the action gives a way back to all time.
    emptyWindowTitle: 'No logs could be read in this time window',
    emptyWindowDescription: 'None of this workload\'s Pods returned a line in the {window} — there may be logs outside it; this is not "no logs".',
    emptyWindowAction: 'See all time',
    // A filtered-out axis is not "this workload has no logs": the first is a
    // fact about the query just typed, the second about the workload.
    noMatchTitle: 'No line matches the current filter',
    // 筛选由服务端做时，未筛的轴就没回来过 —— 不能说「当前 N 行里 0 行」。
    noMatchServerDescription: 'The server-side filter 「{query}」 matched no line.',
    // The count is the lines at hand (the kept part when truncated), not the whole
    // axis — claiming the axis total there would be false under truncation.
    noMatchDescription: 'None of the {total} lines here passed the current filter.',
    // Filter bar
    filterSearchPlaceholder: 'Filter (level:err, container:app, pod:…, trace:…, key=value)',
    filterSearchLabel: 'Filter aggregated logs',
    filterByPod: 'Filter by Pod',
    podAll: 'All Pods',
    podLabel: 'Pod',
    permissionTitle: 'No permission to read logs',
    permissionDescription: 'The cluster refused this read — the limit is on its side.',
    permissionHint: 'What you may read comes from the kubeconfig credentials or Teleport role; Culprit adds no gate.',
    needsTargetTitle: 'No workload selected',
    needsTarget: 'This page aggregates one workload\'s logs. Pick it from the workloads list — or follow a link from a workload.',
    pickerTitle: 'Pick a workload for aggregated logs',
    pickerDescription: 'Logs from all replicas merge onto one timeline, with each line tagged by Pod and container.',
    pickerSearchPlaceholder: 'Search workloads by name…',
    pickerKindLabel: 'Workload kind',
    stageHint: '⌘/Ctrl-click to select, Shift-click for range; click a trace bar or trace item to isolate that request.',
    tracePanelTitle: 'Traces & error distribution',
    tracePanelEmpty: 'No cross-line shared trace in the current filter range.',
    // Pattern clustering.
    patternPanelTitle: 'Log patterns',
    patternPanelEmpty: 'No log lines to cluster in this filter range.',
    patternCount: '{count} lines',
    patternErrors: '{count} errors',
    patternJumpTitle: 'Jump to the first line of this pattern',
    patternInclude: 'Only this pattern',
    patternIncludeLabel: 'Only this pattern: {template}',
    patternExclude: 'Exclude this pattern',
    patternExcludeLabel: 'Exclude this pattern: {template}',
    patternTruncated: '{total} patterns, showing the top {shown}',
    tracePanelShowAll: 'Collapse',
    tracePanelShow: 'Expand',
    traceCountLabel: '{n} traces',
    jumpNextError: 'Next error',
    jumpPrevError: 'Previous error',
    errorPosition: 'Error {index}/{total}',
    noErrorInView: 'No error lines in the current filter',
    selectedSummary: '{n} selected (kept across filters)',
    clearSelection: 'Clear selection',
    aiAnalyzeSelected: 'Analyze selection with AI',
    selectionScope: 'selection={n}',
    detailTitle: 'Selected log detail',
    detailClose: 'Close detail',
    detailFullContent: 'Full content (attribution and uncollapsed fields)',
    copyLine: 'Copy line',
    copiedOk: 'Copied',
    timeColumn: 'Time',
    contentColumn: 'Log message',
    stageRegionLabel: 'Aggregated log stage',
    traceJumpGroup: 'Error navigation',
    filterByThisPod: 'Filter to this Pod and container',
    // Field-level include / exclude actions in the line detail drawer.
    detailFields: 'Fields',
    detailContext: 'Context',
    detailFilterInclude: 'Only {key}={value}',
    detailFilterExclude: 'Exclude {key}={value}',
  },
  timeline: {
    subtitleTotal: '{total} changes',
    subtitleTruncated: 'showing the latest {shown}',
    subtitleUndated: '{n} with no timestamp',
    subtitleDenied: 'timeline unreadable',
    refresh: 'Refresh',
    loading: 'Reading the timeline…',
    unreadableTitle: 'Part of it could not be read',
    unreadableHint: 'That source is not "nothing happened" — it could not be read (permission or API failure). Do not draw a "it was exactly then" conclusion across the gap.',
    sources: {
      events: 'events',
      workloads: 'rollouts',
      pods: 'container start times',
    },
    kinds: {
      event: 'event',
      rollout: 'rollout',
      container_start: 'container',
    },
    emptyTitle: 'Nothing changed',
    emptyDescription: 'No recent events, rollouts or container starts in this cluster and namespace.',
    rolloutsScopeNote: 'Rollouts cover Deployment rolling updates only (ReplicaSet revisions) — StatefulSet / DaemonSet updates are not on this axis.',
    density: {
      empty: 'No facts to place on the timeline in this range.',
      summary: 'Change density from {from} to {to}: {total} facts, peaking at {peak}. Showing the latest {shown}.',
      bucket: '{count} in this slice',
      peak: 'peak {count}',
    },
    permissionTitle: 'No permission to read the timeline',
    permissionDescription: 'The cluster refused this read — the limit is on its side.',
    permissionHint: 'What you may read comes from the kubeconfig credentials or Teleport role; Culprit adds no gate.',
  },
  checks: {
    subtitle: '{scope} objects checked · {total} findings',
    subtitleWithErrors: '{scope} objects checked · {total} findings · {bad} errors',
    topRules: 'Top rules',
    pageRange: '{from}–{to} of {total}',
    pageOf: 'Page {page} of {total}',
    prevPage: 'Previous page',
    nextPage: 'Next page',
    subtitleClean: 'checked {scope} objects, nothing found',
    subtitleCleanSkipped: 'checked {scope} objects, nothing found ({n} rules did not run because their data could not be read)',
    skippedTitle: '{n} rules did not run',
    skippedHint: 'The data they depend on could not be read (not read is not absent) — so "nothing found" does not mean they passed.',
    subtitleNothingChecked: 'nothing to check',
    subtitleDenied: 'Checks are not readable',
    refresh: 'Refresh',
    loading: 'Checking…',
    filtersLabel: 'Filter',
    filterByStatus: 'Filter by severity',
    filterAll: 'All',
    filterError: 'Error',
    filterWarning: 'Warning',
    filterInfo: 'Info',
    searchPlaceholder: 'Search rules, resources, messages…',
    searchLabel: 'Search',
    clearSearch: 'Clear search',
    clearFilters: 'Clear filters',
    statChecked: 'Objects checked',
    statError: 'Errors',
    statErrorHint: 'genuinely broken: privileged, no endpoint, unbound PVC, no metrics',
    statWarning: 'Warnings',
    statInfo: 'Info',
    colSeverity: 'Severity',
    colRule: 'Rule',
    colResource: 'Resource',
    colMessage: 'Message',
    sev_error: 'Error',
    sev_warning: 'Warning',
    sev_info: 'Info',
    emptyTitle: 'Nothing to check',
    emptyDescription: 'There are no checkable resources in this cluster and namespace.',
    cleanTitle: 'No findings',
    cleanDescription: 'Checked {scope} objects — all 38 rules pass.',
    cleanTitlePartial: 'No findings (some rules did not run)',
    cleanDescriptionPartial: 'Checked {scope} objects, nothing found; but {n} rules did not run because their data could not be read.',
    emptyFilteredTitle: 'Nothing matches',
    emptyFilteredDescription: '0 rows under the current filter, {total} in total.',
    permissionTitle: 'Not allowed to run the checks',
    permissionDescription: 'The cluster refused this read — the limit is on its side.',
    permissionHint: 'What you may read comes from the kubeconfig credentials or Teleport role; Culprit adds no gate.',
    catalogueTitle: 'Rule catalogue ({n} rules)',
    rules: {
      'workload_no_readiness_probe': 'Container has no readinessProbe',
      'workload_no_liveness_probe': 'Container has no livenessProbe',
      'workload_no_cpu_request': 'Container has no CPU request',
      'workload_no_memory_request': 'Container has no memory request',
      'workload_no_cpu_limit': 'Container has no CPU limit',
      'workload_no_memory_limit': 'Container has no memory limit',
      'workload_image_latest_tag': 'Image tag is latest or missing',
      'workload_privileged_container': 'Privileged container',
      'workload_privilege_escalation_allowed': 'allowPrivilegeEscalation is true',
      'workload_root_user': 'Container runs as root',
      'workload_writable_root_fs': 'Writable root filesystem',
      'workload_host_network': 'hostNetwork is true',
      'workload_host_pid': 'hostPID is true',
      'workload_host_ipc': 'hostIPC is true',
      'workload_automount_sa_token': 'Default service account token mounted',
      'workload_single_replica_no_pdb': 'Single replica with no PodDisruptionBudget',
      'service_selector_empty': 'Service selector is empty',
      'service_selector_matches_nothing': 'Service selector matches no pod',
      'service_no_ready_endpoints': 'Service has no ready endpoints',
      'service_external_ips': 'ClusterIP Service with externalIPs',
      'ingress_no_load_balancer': 'Ingress has no ingress address',
      'ingress_no_class': 'Ingress has no ingressClassName',
      'ingress_missing_backend': 'Ingress backend Service does not exist',
      'ingress_no_tls': 'Ingress serves no TLS',
      'pvc_pending': 'PVC is Pending',
      'pvc_lost': 'PVC is Lost',
      'pvc_no_storage_class': 'PVC has no storageClassName',
      'hpa_metrics_unavailable': 'HPA has no metrics',
      'hpa_at_max_replicas': 'HPA is at max replicas',
      'hpa_cannot_scale': 'HPA cannot scale (controller condition is False)',
      'hpa_min_equals_max': 'HPA min equals max',
      'cluster_namespace_without_netpol': 'Namespace has no NetworkPolicy',
      'cluster_netpol_selects_nothing': 'NetworkPolicy selects no pod',
      'cluster_netpol_deny_all': 'NetworkPolicy denies all traffic',
      'cluster_pdb_selects_nothing': 'PodDisruptionBudget protects nothing',
      'cluster_pdb_blocks_eviction': 'PodDisruptionBudget blocks eviction',
      'cluster_deprecated_api_served': 'Deprecated API still served',
      'node_not_ready': 'Node is NotReady',
      'node_pressure': 'Node reports resource pressure',
    },
    ruleHelp: {
      'workload_no_readiness_probe': 'A container without a readinessProbe gets traffic before it is ready.',
      'workload_no_liveness_probe': 'A container without a livenessProbe is never restarted when it wedges.',
      'workload_no_cpu_request': 'Without a request the scheduler cannot reserve CPU for it.',
      'workload_no_memory_request': 'A pod with no memory request is the first evicted under pressure.',
      'workload_no_cpu_limit': 'Without a limit one busy loop can starve the whole node.',
      'workload_no_memory_limit': 'Without a limit one leak can take the node down.',
      'workload_image_latest_tag': 'With latest or no tag, every restart may pull a different image. Pinning a digest is the safe form.',
      'workload_privileged_container': 'A privileged container is close to node root — it can see and change anything on the host.',
      'workload_privilege_escalation_allowed': 'With allowPrivilegeEscalation the process can gain more privileges than its parent.',
      'workload_root_user': 'runAsUser 0 means the container runs as root — a container escape costs much more.',
      'workload_writable_root_fs': 'A writable root filesystem lets a compromised process change anything in the image.',
      'workload_host_network': 'hostNetwork shares the node network namespace.',
      'workload_host_pid': 'hostPID lets the pod see every process on the node.',
      'workload_host_ipc': 'hostIPC shares the node IPC namespace.',
      'workload_automount_sa_token': 'With the default ServiceAccount token mounted, every compromised pod holds a ticket to ask the apiserver.',
      'workload_single_replica_no_pdb': 'One replica has no redundancy; with no PDB a single node drain takes it down.',
      'service_selector_empty': 'A Service with an empty selector and no ready endpoints (ExternalName and manually managed Endpoints excepted).',
      'service_selector_matches_nothing': 'The selector has values but no pod in the cluster carries them — traffic goes nowhere.',
      'service_no_ready_endpoints': 'No ready address behind the Service — requests fail to connect.',
      'service_external_ips': 'A ClusterIP Service with externalIPs bypasses the cloud LB and exposes node IPs directly.',
      'ingress_no_load_balancer': 'An Ingress does no traffic handling; a controller must claim it and assign an address. Missing address is the first thing to check when a hostname will not resolve.',
      'ingress_no_class': 'Without ingressClassName it depends on a cluster default.',
      'ingress_missing_backend': 'The backend Service this Ingress points at does not exist in the namespace.',
      'ingress_no_tls': 'The Ingress has host rules but no TLS — traffic is plain http.',
      'pvc_pending': 'A Pending PVC makes every pod that mounts it Pending too — and kubectl only says "unscheduled".',
      'pvc_lost': 'The backing volume is gone; the data is no longer there.',
      'pvc_no_storage_class': 'Without storageClassName it depends on a cluster default StorageClass.',
      'hpa_metrics_unavailable': 'With no metrics at all the HPA does nothing — metrics-server missing is the usual cause.',
      'hpa_at_max_replicas': 'Already at maxReplicas — look at why it is that busy.',
      'hpa_min_equals_max': 'With min equal to max the HPA can never scale.',
      'cluster_namespace_without_netpol': 'K8s default is all pods reachable. A namespace with no NetworkPolicy is flat.',
      'cluster_netpol_selects_nothing': 'The podSelector matches no pod — it protects nothing.',
      'cluster_netpol_deny_all': 'policyTypes declares Ingress/Egress with no rule — that denies everything, usually a template copied without filling in.',
      'cluster_pdb_selects_nothing': 'The PDB selector matches no pod — it protects nothing.',
      'cluster_pdb_blocks_eviction': 'currentHealthy is already <= minAvailable; no node can be drained.',
      'cluster_deprecated_api_served': 'The cluster still serves a deprecated API group/version; a future upgrade removes it.',
      'node_not_ready': 'The node is NotReady; its pods may be evicted.',
      'node_pressure': 'The node reports memory, disk or PID pressure.',
    },
  },
  access: {
    subtitle: '{total} {kind}',
    subtitleWithIssues: '{total} {kind} · {count} troubled',
    subtitleFiltered: '{shown} of {total} {kind} after filtering',
    subtitleFilteredWithIssues: '{shown} of {total} {kind} after filtering · {count} troubled',
    subtitleEmpty: 'No {kind} yet',
    subtitleDenied: 'These resources are not readable',
    refresh: 'Refresh',
    loading: 'Reading…',
    healthy: 'Nothing to report',
    unreadableValue: 'unreadable',
    unreadableDims: 'Unreadable: {dims}',
    noAddress: 'no ingress address',
    tabsLabel: 'Resource kind',
    tabIngresses: 'Ingress',
    tabPvcs: 'PVC',
    tabHpas: 'HPA',
    statTotal: 'Total',
    statError: 'Broken',
    statErrorHint: 'genuinely broken (no address / unbound / no metrics)',
    statWarning: 'Needs a look',
    statWarningHint: 'possibly wrong, or a key field could not be read',
    filtersLabel: 'Filter',
    filterByStatus: 'Filter by status',
    filterAll: 'All',
    filterError: 'Broken',
    filterWarning: 'Needs a look',
    filterOk: 'OK',
    searchPlaceholder: 'Search name, namespace…',
    searchLabel: 'Search',
    clearSearch: 'Clear search',
    clearFilters: 'Clear filters',
    colName: 'Name',
    colNamespace: 'Namespace',
    colHosts: 'Hosts',
    colIngressClass: 'Class',
    colLoadBalancer: 'Ingress address',
    colPhase: 'Phase',
    colCapacity: 'Capacity',
    colStorageClass: 'StorageClass',
    colVolume: 'Volume',
    colTarget: 'Target',
    colReplicas: 'Current replicas',
    colRange: 'Range',
    colAge: 'Age',
    sortByName: 'Sort by name',
    sortByNamespace: 'Sort by namespace',
    sortByAge: 'Sort by age',
    emptyTitle: 'Nothing here yet',
    emptyDescription: 'There are no objects of this kind in the namespace.',
    emptyFilteredTitle: 'Nothing matches',
    emptyFilteredDescription: '0 rows under the current filter, {total} in scope.',
    permissionTitle: 'Not allowed to view this',
    permissionDescription: 'The cluster refused this read — the limit is on its side.',
    permissionHint: 'What you may read comes from the kubeconfig credentials or Teleport role; Culprit adds no gate.',
    issues: {
      no_load_balancer: 'No ingress address (no controller claimed it)',
      no_class: 'No IngressClass set',
      no_hosts: 'No host rules',
      pending: 'Not bound',
      lost: 'Backing volume lost',
      unknown_phase: 'Status unreadable',
      metrics_unavailable: 'No metrics at all',
      at_max_replicas: 'Already at max replicas',
      no_target_replicas: 'Target has zero replicas',
      replicas_unreadable: 'Replica count unreadable',
      cannot_scale: 'Controller says it cannot scale',
    },
  },
  events: {
    subtitleDenied: 'Event list not readable',
    permissionTitle: 'Not allowed to view the event list',
    subtitle: '{namespace} · {filtered} / {total} events',
    refresh: 'Refresh',
    filterByType: 'Filter by type',
    filterAll: 'All',
    // A pull returns up to 1000 events and this page could only filter by
    // type — finding "that ImagePullBackOff pod" meant Ctrl+F or scrolling.
    searchPlaceholder: 'Search reason, message, object…',
    searchLabel: 'Search events',
    clearSearch: 'Clear search',
    // "No match" is NOT "no events in this namespace" — the latter is a false
    // statement about the cluster.
    emptySearchTitle: 'No matching events',
    emptySearchDescription: '"{query}" matches nothing in the latest {total} events. Events are kept for a limited time, so older ones are already gone.',
    showingLatest: 'Showing the latest {count} events',
    // The sidebar badge counts the last 5 minutes; this page lists every
    // Warning. Stating both side by side means the reader never has to guess
    // which one is right (measured: badge 7 / page 8).
    recentWarnings: '{count} events in the last {minutes} min',
    nsCurrent: 'Current namespace: {namespace} · switch to',
    nsAllHint: 'to see all cluster events',
    emptyTitle: 'No events in this namespace',
    emptyFilteredTitle: 'No {type} events',
    emptyDescription: 'The cluster reported no events in this namespace. Events are kept for a limited time and cleaned up automatically.',
    emptyFilteredDescription: 'Current filter: {type}. Click "All" above to restore the full list, or switch to a broader namespace.',
    viewAll: 'View all',
    times: 'times',
    accumulated: 'reported',
    filterCount: '{count} events',
    groupedEvents: '{count} events',
    repeatTitle: 'Cumulative occurrence count reported by Kubernetes, not the number of event records; it increments each time the event repeats',
    collapse: 'Collapse',
    expand: 'Expand',
    viewDetail: 'View details',
    // A row of links all announced as "View details" tells a screen
    // reader nothing about which one is which.
    viewDetailOf: 'View {name} details',
    andMore: '+{count} more',
    folded: '{events} events folded into {rows} rows',
    // Event-level AI entry: the backend reads the evidence from the cluster.
    askAi: 'Ask AI',
    askAiTitle: 'Ask AI what is wrong with this Pod (evidence read from the cluster)',
    askAiAbout: 'Ask AI what is wrong with {name}',
    aiQuestion: '{name} reported a {reason} event — why? Use the Pod state, container facts and event text to give the root cause, impact and next steps.',
  },
  favorites: {
    subtitle: '{count} favorites',
    emptyTitle: 'No favorites yet',
    emptyDescription: "Click the star on a Pod's detail page to add a favorite",
    open: 'Open {name}',
    // Carries the target — N buttons all reading 'Delete' are indistinguishable.
    delete: 'Delete {name}',
    deleteFailed: 'Could not delete it — the favorite is still there',
    deleteTitle: 'Delete favorite?',
    deleteDescription: "{name} will be deleted. Re-adding it means starring it again on the Pod's detail page. This cannot be undone.",
    confirmDelete: 'Delete',
    cancel: 'Cancel',
    deleting: 'Deleting…',
  },
  // "Not allowed to read" is its own state, not "failed to load" and not
  // "this is empty". Three surfaces share this wording (pods / events / nodes).
  permission: {
    title: 'Not allowed to read this data',
    titleWith: 'Not allowed to view {subject}',
    description: 'Your current identity cannot read this \u2014 it is not empty, the access control filtered it out.',
    hint: 'The cluster refused this read — retrying will not change its answer.',
    hintGeneric: 'The cluster refused this read — retrying will not change its answer.',
  },
  term: {
    // The explanation hangs off the term's own chip rather than a separate
    // icon: the pod-detail header has 111px left for the title, and an
    // extra icon would take it.
    clickToExplain: 'click to see what this term means',
    // Two sentences per term: what it is, and what to do next. Explaining
    // only what it is leaves the reader knowing and still stuck.
    explain: {
      BackOff: {
        what: "The event-level wording for the same thing: the container keeps restarting and the delay between attempts is growing.",
        next: "This is CrashLoopBackOff seen from the event side — go and read the container log.",
      },
      Completed: {
        what: "The container ran to completion and exited normally.",
        next: "This is normally not a fault — init containers and one-shot tasks look exactly like this.",
      },
      ContainersNotReady: {
        what: "The pod was created but its containers are not ready — kubelet started them, and they have not passed their readiness probes.",
        next: "Open the detail page to see which container is not ready and what it is stuck on.",
      },
      CrashLoopBackOff: {
        what: "The container keeps failing to start; kubelet retries with a growing delay between attempts — hence \"back-off\".",
        next: "Read the last few lines of the container log: usually the start command is wrong, a config is missing, or a dependency is not up yet.",
      },
      CreateContainerConfigError: {
        what: "The container cannot start because its configuration is wrong: a referenced ConfigMap or Secret is missing, or an env var is absent.",
        next: "Check that the ConfigMaps and Secrets this pod references exist and that the names match.",
      },
      CreateContainerError: {
        what: "The container process could not be created — usually the start command does not exist.",
        next: "Check the container's command / args, and whether that path really exists inside the image.",
      },
      Created: {
        what: "The container was created successfully (but not started yet).",
        next: "Watch for Started to follow.",
      },
      ErrImagePull: {
        what: "Pulling the image failed outright — this one has not started backing off yet, so it is more specific than ImagePullBackOff.",
        next: "The credentials, the image name or the registry address are wrong. It failed once and stopped; kubelet then backs off, so you will see ImagePullBackOff next.",
      },
      Error: {
        what: "The container exited with a non-zero status code.",
        next: "Find the last few lines before it exited in the log — they usually carry the reason.",
      },
      Evicted: {
        what: "The pod was evicted from its node, usually because of memory pressure.",
        next: "Read the node's events; if needed raise the pod's memory request or give it QoS guarantees.",
      },
      Failed: {
        what: "Something failed. The event message says what.",
        next: "The message carries the detail (Failed to pull image / Failed to create pod sandbox…); follow it.",
      },
      FailedAttachVolume: {
        what: "The volume could not be attached to the node — a different step from FailedMount: this one is the node-side attach.",
        next: "Check the node's disk and mount points, and any leftovers for that volume on the node.",
      },
      FailedCreatePodSandBox: {
        what: "The pod's sandbox (the network namespace and mounts it needs) could not be created.",
        next: "Usually a CNI plugin or disk pressure; start with the node's state.",
      },
      FailedMount: {
        what: "A volume could not be mounted.",
        next: "Check whether the PVC is still Pending, and whether the node has leftover mounts.",
      },
      FailedScheduling: {
        what: "The scheduler could not place this pod: not enough resources, an affinity mismatch, a taint on the node, or a volume that is not ready yet.",
        next: "The event message says what was missing — work from that.",
      },
      FailedToRetrieveImagePullSecret: {
        what: "The Secret used to pull images could not be read.",
        next: "Check that the imagePullSecrets referenced by the ServiceAccount exist.",
      },
      FindingPod: {
        what: "A backup job cannot find the pod it is meant to back up. Emitted by a CloudNativePG Backup object, not by Kubernetes itself.",
        next: "Start with the pod the message names: if it was deleted, recreated, or renamed, the backup retries forever. Once that pod exists again, check that the Backup object points at the right target.",
      },
      ImagePullBackOff: {
        what: "The image cannot be pulled; kubelet retries with a growing delay.",
        next: "Check the image name and tag, the pull credentials for a private registry, and the node's network path to the registry.",
      },
      InspectFailed: {
        what: "kubelet failed while reading the container's status.",
        next: "Usually a container runtime problem: look at the node's state and the kubelet log on that node.",
      },
      InvalidImageName: {
        what: "The image name is invalid — malformed, so kubelet does not even try.",
        next: "Check the image name format (registry / tag / capitalisation).",
      },
      Killing: {
        what: "The container is being terminated — usually because the pod is being updated or deleted, but a failed liveness probe also restarts it this way.",
        next: "Read the messages around this event: an update or a delete emits Killing first, and so does a probe restart.",
      },
      KubeletNotReady: {
        what: "The node's kubelet stopped reporting status in time.",
        next: "Fix the node first: kubelet is down, its certificate expired, or the node's network broke.",
      },
      NetworkNotReady: {
        what: "The pod's network is not ready yet — the CNI plugin has not attached it.",
        next: "Check the node's network plugin; on a healthy node this resolves itself.",
      },
      NodeHasDiskPressure: {
        what: "The node is out of disk and kubelet starts evicting pods.",
        next: "Free disk (images, logs, temp files); add capacity if it keeps happening.",
      },
      NodeHasMemoryPressure: {
        what: "The node is short on memory and kubelet starts evicting pods.",
        next: "See who is holding the memory on that node; set accurate requests so pods are not packed together.",
      },
      NodeNotReady: {
        what: "The node itself is not ready — kubelet or the network is unwell.",
        next: "This is not the pod's problem; fix the node.",
      },
      OOMKilled: {
        what: "The container exceeded its memory limit and was killed by the kernel.",
        next: "First check whether it is leaking; only raise the limit once you know it is not.",
      },
      PodCompleted: {
        what: "All of this pod's containers ran to completion and exited.",
        next: "This is normally not a fault — Jobs and one-shot tasks look like this. Read the log for the output.",
      },
      Preempted: {
        what: "The pod was preempted by a higher-priority pod.",
        next: "Adjust the priority or the resource request so it is not evicted.",
      },
      Pulled: {
        what: "The container image was pulled successfully.",
        next: "Next the container is created and started.",
      },
      Pulling: {
        what: "The container image is being pulled.",
        next: "This step is commonly slow or it fails outright; ImagePullBackOff is what it looks like when the pull never succeeds.",
      },
      RunContainerError: {
        what: "The container runtime itself failed (not the application).",
        next: "Read the event message; it is usually about mounts or a runtime plugin.",
      },
      SawCompletedJob: {
        what: "The controller saw a Job that has already completed — usually this pod's parent Job.",
        next: "This is normally not a fault; the controller is wrapping up.",
      },
      ScalingReplicaSet: {
        what: "A ReplicaSet was scaled up or down, usually by a HorizontalPodAutoscaler reacting to a metric.",
        next: "To find out why it scaled, look at the HPA's metrics and events.",
      },
      Scheduled: {
        what: "The scheduler placed the pod on a node.",
        next: "This is only the beginning. The container can still get stuck pulling the image, preparing a volume, or starting up.",
      },
      Started: {
        what: "The container has started.",
        next: "Started is not the same as healthy — check the readiness state and the log.",
      },
      SuccessfulCreate: {
        what: "The pod's sandbox (the runtime it needs) was created.",
        next: "The node accepted it; next check whether Started arrives.",
      },
      SuccessfulDelete: {
        what: "A delete succeeded.",
        next: "If you did not do it, check the object's audit trail.",
      },
      SuccessfulUpdate: {
        what: "An update succeeded — usually a Deployment rolling out a new replica.",
        next: "To see what changed, look at the object's recent revisions.",
      },
      Terminating: {
        what: "The pod is being deleted.",
        next: "If it is stuck, look for leftover mounts on the node.",
      },
      Unhealthy: {
        what: "A liveness or readiness probe failed. kubelet emits one of these events per failed probe.",
        next: "A failing liveness probe restarts the container; a failing readiness probe marks the pod not-ready. Check the probe config first (path, port), then whether the app is genuinely stuck.",
      },
    },
  },
  pod: {
    exportEvidence: 'Export evidence pack',
    evidenceExported: 'Evidence pack exported',
    evidenceFailed: 'Could not export the evidence pack',
    evidenceNeedsPermission: 'Missing permission: {permission}',
    backToPods: 'Back to Pods',
    notFoundTitle: 'This pod does not exist or was deleted',
    notFoundMessage: 'It may have been removed, or rebuilt — a ReplicaSet rollout changes the hash in the name.',
    notFoundSearch: 'Find by name',
    refresh: 'Refresh',
    favorite: 'Add to favorites',
    unfavorite: 'Remove from favorites',
    unscheduled: 'Unscheduled',
    meta: 'Metadata',
    expandMeta: 'Expand metadata',
    collapseMeta: 'Collapse metadata',
    expandMetaTitle: 'Expand pod metadata',
    collapseMetaTitle: 'Collapse pod metadata',
    metaRestarts: 'Restarts',
    metaAge: 'Age',
    metaOwner: 'Owner',
    metaIp: 'Pod IP',
    metaNode: 'Node',
    metaNamespace: 'Namespace',
    metaContainers: 'Containers',
    containersUnreadable: 'state unreadable',
    containersUnreadableHint: 'status.containerStatuses could not be read for this Pod — that is not "no containers", it is "we could not read it".',
    tabLogs: 'Logs',
    tabEvents: 'Events',
    tabHistory: 'History',
    tabDetails: 'Details',
    containers: 'Containers ({count})',
    containerLogs: 'Container logs',
    aiAnalyze: 'AI analysis',
    traceAiQuestion: 'Analyze the logs in this trace ({traceId}): what happened in this request, where did it stall, what to check next',
    traceAiQuestionAny: 'Analyze the logs under this trace filter: what happened in this request, where did it stall, what to check next',
    aiAnalyzeSelected: 'Analyze {count} selected lines',
    askAiEvents: 'Ask AI about these events',
    eventsAiQuestion: 'What do these events say? Give the root cause, the impact, and what to do next.',
    eventsAiSummary: '{pod} · {count} events',
    eventsAiSummaryTruncated: '{pod} · {shown} of {total} events (the rest out of range)',
    loadingEvents: 'Loading events…',
    noEventsTitle: 'No events for this pod',
    noEventsDescription: 'The cluster reported no events for this pod. Events are kept for a limited time, so short-lived ones (such as a successful scheduling) may already have expired.',
    logsLoadFailed: 'Failed to load logs',
    logsDisconnected: 'Log stream disconnected',
  },
  ai: {
    subtitle: 'Unified access to OpenAI / Anthropic / Azure / Gemini / Ollama / DeepSeek and more through LiteLLM',
    addTitle: 'Add provider',
    editTitle: 'Edit provider',
    oneEnabledHint: 'You can configure several models, but only one is enabled at a time. Enabling a new one takes over from the current one.',
    sharedConfigNote: 'This configuration is shared by everyone who signs in to this instance: all of them see and can use the same models, and changes are shared too.',
    emptyTitle: 'No providers',
    emptyDescription: 'Use the button in the top right to add one',
    enabled: 'Enabled',
    isDefault: 'Default',
    setDefault: 'Set as default',
    enable: 'Enable',
    disable: 'Disable',
    enableTitle: 'Enable this model',
    disableTitle: 'Disable this model',
    enabledToast: 'Enabled {name}',
    disabledToast: 'Disabled {name}',
    edit: 'Edit',
    delete: 'Delete',
    deleting: 'Deleting…',
    deleteTitle: 'Delete provider?',
    deleteDescription: '{name} will be deleted. New analyses will no longer be able to select it. This cannot be undone.',
    cancel: 'Cancel',
    save: 'Save',
    fieldName: 'Name',
    fieldNamePlaceholder: 'default',
    fieldProvider: 'Provider',
    fieldModel: 'Model',
    fieldApiKey: 'API key',
    fieldApiKeyKeepPlaceholder: 'Leave blank to keep the saved key',
    fieldBaseUrl: 'Base URL (optional)',
    customProvider: 'Custom provider (any LiteLLM provider name)',
    customProviderHint: 'Type the LiteLLM provider prefix when it is not listed — e.g. openrouter / groq / bedrock / mistral.',
    customOpenaiCompat: 'Custom OpenAI-compatible endpoint (gateway / vLLM / LiteLLM proxy)',
    customOpenaiCompatHint: 'Sends via the OpenAI protocol (provider=openai) to your gateway. Base URL is required; model name is passed through verbatim.',
    formSetDefault: 'Set as the default provider',
    formEnabled: 'Enable this model',
    formEnableTakesOver: 'Enabling it disables the model currently in use (only one can be enabled).',
    fieldTemperature: 'Temperature (0–2)',
    fieldMaxTokens: 'Max tokens (1–8192)',
    fieldContextWindow: 'Context window (tokens, optional)',
    fieldContextWindowPlaceholder: 'Blank = detect from the model',
    fieldContextWindowHint: 'Sets how much log evidence can be sent per request. Leave blank to let the server look it up in the model catalog (8192 if unknown); an explicit value always wins.',
    contextWindowSummary: 'Context window {tokens} tokens ({source})',
    contextWindowSourceManual: 'you set this',
    contextWindowSourceAuto: 'detected',
    contextWindowSourceFallback: 'fallback — model not in the catalog',
    validation: {
      nameRequired: 'Name is required',
      modelRequired: 'Model is required',
      providerRequired: 'Provider is required',
      apiKeyRequired: 'An API key is required for non-Ollama providers',
      temperatureRange: 'Temperature must be between 0 and 2',
      maxTokensPositive: 'Max tokens must be a positive number',
      maxTokensCeiling: 'Max tokens cannot exceed {max}',
      contextWindowRange: 'Context window must be an integer between 2048 and 2,000,000, or left blank for auto-detection',
      apiBaseInvalid: 'Base URL must be a full https:// URL',
      apiBaseHttps: 'Base URL must use https:// (http:// is only allowed for 127.0.0.1 / localhost / ::1)',
      providerNotFound: 'This provider no longer exists (it may have been deleted)',
    },
    fieldExtra: 'Advanced parameters (JSON, passed through to the model)',
    // The example is assembled in the component (`extraPlaceholder`): the message
    // compiler reads `{…}` as an interpolation placeholder.
    fieldExtraPlaceholder: 'e.g. ',
    fieldExtraHint: 'Model-specific parameters: top_p / seed / num_ctx (Ollama) / thinking (Anthropic). Empty = send no extra parameters.',
    fieldExtraInvalid: 'This is not valid JSON — nothing was saved. Fix it and save again.',
    fieldExtraNotObject: 'This must be a JSON object (the curly-brace kind), not an array or a scalar — nothing was saved.',
    testConnection: 'Test',
    testing: 'Testing…',
    testPassed: 'Connected — {model} replied in {ms} ms',
    // Where the content goes. There is no hard constraint on where the
    // model runs (self-hosted in-cluster or an external API), so these
    // three are chosen by the current configuration.
    subject: 'the AI model settings',
    askAdmin: 'The cluster refused this read — the limit is on its side.',
    sendsLogsTo: 'This sends the pod\u2019s log excerpt to ',
    // Workload aggregated logs: not one pod's output but lines from several
    // pods of that workload — each line carries a [pod/container] attribution.
    // Reusing the pod wording would be a false statement about what is sent.
    //
    // "may come from" rather than "several": a single-replica Deployment or a
    // pod-chip filter leaves one pod's lines — the backend prompt says the
    // same thing ("may come from several Pods").
    sendsWorkloadLogsTo: 'This sends log lines that may come from several pods of this workload (each prefixed with [pod/container]) to ',
    // Cluster-level asking is gone — there is no "cluster summary"
    // disclosure left. The two that remain: log excerpts and event
    // records (plus node facts, slice 3).
    // The events entry point sends the events verbatim (reason, message,
    // count, time) — not a cluster summary. Event messages may carry image
    // names and internal object names (08-P1-2).
    sendsEventsTo: 'This sends this pod\u2019s events verbatim (reason, message, count, time) to ',
    eventsDescription: 'Ask about this pod\u2019s events',
    // Node-level asking (2026-12: node-level AI path).
    //
    // What goes out is a **node facts list**: status, the reason it is not
    // ready, resource pressure, CPU/memory headroom, pod density. There
    // are **no logs** in it — node facts are structured.
    //
    // The list can carry internal object names (node names, pod names), so
    // its sensitivity sits between logs and a cluster summary. That is why
    // it gets its own wording rather than reusing the log-excerpt line.
    sendsNodeFactsTo: 'This sends this node\u2019s facts list (status, reason, headroom, pod density) to ',
    sendsResourceFactsTo: 'This sends this resource\u2019s live facts list (read by the server at submit time, including related Pods, backend Services and recent events) to ',
    // Both kinds of evidence at once (the backend supports it; the UI
    // does not produce it today). The disclosure has to follow what
    // actually leaves — naming one kind while sending two is a
    // falsehood about data flow.
    sendsBothTo: 'This sends the log excerpt and this content together to ',
    // The fallback: neither logs nor node facts — a self-supplied context.
    // Cluster-level asking is gone, but this branch still exists.
    sendsContextTo: 'This sends this content to ',
    nodeAnalysisTitle: 'AI node analysis',
    nodeAnalysisDescription: 'Send a node\u2019s facts list to an AI model to find what is wrong',
    nodeFactsLabel: 'Node facts list',
    resourceFactsLabel: 'Resource facts (snapshot read when opened; the server re-reads live facts at submit time)',
    resourceAnalysisTitle: 'AI resource diagnosis',
    resourceAnalysisDescription: 'The server reads cluster state, verdicts and related evidence to explain why this resource is unhealthy',
    resourceAnalyzePrompt: 'Analyze this resource\u2019s current state, likely root cause, blast radius and next troubleshooting steps',
    resourceQuestionHint: 'Leave empty for a default diagnosis, or ask specifically — why replicas are not ready, which backend is down, or what to check next.',
    loadingResourceFacts: 'Reading live cluster facts…',
    resourceFactsUnreadable: 'Some facts could not be read and are marked unreadable:',
    askAiResource: 'Ask AI',
    nodeAnalyzePrompt: 'Find what is wrong with this node, what it affects, and what to do next',
    // The judgement is about the shape of the address, not a fact:
    // split-horizon DNS and private IPs across segments are both
    // counterexamples. So the wording is "looks like", not an assertion.
    endpointLocal: '. {host} looks like an address on your own network, so content does not go off it.',
    // No api_base (the default endpoint of a local provider such as Ollama):
    // there is no address to print.
    endpointLocalNoAddress: '. It goes to a default endpoint on this machine, so content does not go off it.',
    endpointDefaultRoute: '. It goes through LiteLLM\u2019s default route (the vendor endpoint for the provider, usually a public API).',
    endpointExternal: '. {host} looks like it is outside your network, so content is sent there.',
    // Said up front: the reader decides whether to press "分析", so what the
    // server does to the payload has to be on screen before they do.
    redactsCredentials: 'Before sending, credentials with a known prefix, passwords and tokens are replaced with ***.',
    askQuestionLabel: 'Question',
    askConfigure: 'Configure a model',
    answerLabel: 'Answer',
    answerMeta: '{model} · {seconds}s',
    // How many tokens this call used.
    //
    // Shown **only when a number was actually read**: when the provider
    // reports nothing the backend sends no `usage` frame at all, and the item
    // is left out entirely — "0 tokens" is a claim we cannot back up.
    usageNotice: 'in {input} / out {output} tokens',
    usageUnknown: 'not reported',
    // The half-written answers from attempts that never finished.
    //
    // They are not part of the current answer (the new one starts from zero)
    // and they get no citation badges: those line numbers belong to the
    // excerpt sent on that attempt, and that coordinate system is gone.
    previousAttemptsLabel: 'Earlier unfinished attempts',
    previousAttempt: 'Unfinished attempt {n} (cut off mid-answer)',
    // How many suspected credentials were masked before sending.
    //
    // The reader is not asking "do you mask" — they are asking "what did you
    // mask". The number is the thing they can check on the spot.
    redactedNotice: '{count} suspected credentials masked',
    denoisedNotice: '{count} repeated log lines folded',
    budgetNotice: '{count} earlier lines trimmed by the evidence budget',
    lineTruncatedNotice: 'A line exceeded the evidence budget and was cut before sending (the …[truncated] marker is added by the server, not in the log)',
    // Retrieval coverage facts — same set as the header in the model prompt.
    retrievalUnreadableNotice: '{count} Pod(s) whose logs could not be read (not "no logs")',
    retrievalSkippedNotice: '{count} Pod(s) not read (over the limit)',
    retrievalScanDroppedNotice: '{count} lines were never scanned during retrieval (scan cap reached)',
    retrievalBudgetNotice: '{count} earlier retrieved lines trimmed by the evidence budget',
    // The retrieved evidence itself — the reader must be able to check what
    // the model actually read.
    retrievalEvidenceLabel: 'Server-retrieved evidence',
    retrievalEvidenceSummary: 'Lines the server retrieved ({count}, the same ones the model read)',
    retrievalEvidenceJump: 'Jump to this line in the log',
    retrievalEvidenceJumpLine: 'Jump to retrieved line R{line} in the log',
    citeRetrievalBadgeTitle: 'Retrieved line R{line}',
    citeRetrievalBadgeLabel: 'Jump to retrieved line R{line} (its own numbering, not the browser excerpt)',
    snippetTitle: 'AI pasted-snippet analysis',
    snippetDescription: 'Analyse a pasted log or text snippet — it belongs to no Pod and is not from this cluster',
    snippetQuestionHint: 'Leave empty to analyse root cause, anomalies and next steps. Or ask about this text — a time span, an error, a trace.',
    sendsSnippetTo: 'This sends the pasted log snippet to',
    pasteEntry: 'Analyse pasted logs',
    pasteEntryHint: 'Paste a log or text snippet and send it straight to AI analysis — no need to find a matching Pod first; suspected credentials are masked before sending just like Pod logs.',
    pastePlaceholder: 'Paste a log snippet here…',
    pasteSubmit: 'Analyse this',
    pasteLines: '{count} lines',
    answerCopy: 'Copy',
    answerCopied: 'Copied',
    // The exit for a reader who scrolled up: the follow is broken, so the
    // content keeps growing without taking their position away. This
    // button takes them back to the part being written.
    //
    // Not the log panel's "N new" wording: there the tail is new log lines
    // arriving (another batch), here it is the increment of one stream —
    // the content is already on screen, the reader only lost their place.
    jumpToLatest: 'Jump to latest',
    // The exit next to a restored answer. After a stray Esc the answer is
    // still there, but the reader needs a way to drop it deliberately —
    // otherwise they are locked into the previous question.
    newQuestion: 'New question',
    // The line above a restored answer. Its evidence may be stale (the
    // context is re-fetched on reopen), and without saying so the reader
    // takes it as the answer to the question they are asking now.
    restoredAnswer: 'This is the answer to your previous question, kept when the panel reopened. The context may have changed.',
    historyLabel: 'Earlier turns',
    historyTurn: 'Turn {n}: {question}',
    followUpSent: 'Follow-up questions send the earlier questions and answers to the model as well.',
    // The line under an answer: which run the cited line numbers belong to.
    // A pod that restarted keeps only its last run's output — without saying
    // so, the reader takes "the model says this line means X" as "this line
    // means X", while the lines from the crash before it are not in the
    // excerpt at all. States our own started_at, nothing more.
    evidenceWindow: 'The cited line numbers come from this run: {window}. Earlier runs are not in the excerpt.',
    analyzePrompt: 'Find the root cause, the anomalies and what to do about them',
    analyzeQuestionHint: 'Leave empty for the default root-cause analysis. Or ask anything about these lines — a time window, one error, one trace.',
    // The question box speaks to the EVIDENCE that is actually being sent.
    //
    // The log wording ("these lines", "one error", "one trace") is about log
    // lines. A node analysis sends a facts list and an event analysis sends
    // event records — neither has lines, and telling the reader to ask
    // about "one trace" is a description of a control that is not there.
    nodeQuestionHint: 'Leave empty for the default node analysis. Or ask anything about these facts — a dimension, a pod count, what to watch.',
    eventsAnalyzePrompt: 'What do these events say, and what should be done about them',
    eventsQuestionHint: 'Leave empty for the default event analysis. Or ask anything about these events — a reason, a message, a pattern.',
    scopeLabel: 'Scope:',
    // Server-side retrieval — the backend fetches the evidence itself.
    retrievalLabel: 'Server-side retrieval',
    retrievalOn: 'On — the backend will fetch evidence from the cluster',
    retrievalOff: 'Off — only the logs on screen',
    retrievalHint: 'Give the conditions and the backend fetches them. Same query language as the log panel (level:err, container:app, trace:…).',
    retrievalQueryLabel: 'Query',
    retrievalQueryPlaceholder: 'level:err',
    retrievalPodLabel: 'Limit to Pod',
    retrievalPodPlaceholder: 'empty = every Pod in the namespace',
    retrievalSinceLabel: 'Window start',
    retrievalUntilLabel: 'Window end',
    retrievalUntilPlaceholder: 'Blank = up to now',
    retrievalContainerLabel: 'Container',
    retrievalContainerPlaceholder: 'Blank = all containers',
    retrievalTailLinesLabel: 'Lines per Pod',

    askRejected: 'The server rejected this request (validation failed). Retrying it unchanged cannot succeed — start a new question, or send less.',

    retrievalPreviousLabel: 'Read the previous instance (the one that died)',
    retrievalPreviousHint: 'For a restarted container the root cause is in the previous instance — the current one only shows that the process came up.',
    retrievalPreviousDesc: 'previous:',

    retrievalScopeLabel: 'Namespace:',
    retrievalNamespaceLabel: 'Namespace',
    retrievalNamespacePlaceholder: 'e.g. prod',
    retrievalNamespaceHint: 'This target belongs to no namespace — tell the backend which one to fetch from.',
    analyzeFailed: 'The analysis failed',
    // A proxy cut the stream cleanly (no done frame): what is on screen may
    // be half an answer.
    streamTruncated: 'The connection dropped before the answer finished — what is below may be incomplete',
    // The connection is still open but not a single byte arrives (the idle
    // watchdog cut it): the answer is just as half-written.
    streamStalled: 'The model stopped sending data — what is below may be incomplete',
    streamTruncatedByLength: 'The answer was cut off at the output length limit — the conclusion below is incomplete',
    // The reader pressed "stop" themselves: not a failure, but the answer is
    // just as half-written. Same boundary statement as streamTruncated — only
    // the cause differs (they pressed it / the tool dropped it), while what the
    // reader has to judge right now is the same thing: is this complete?
    stoppedByReader: 'Stopped — the answer below was cut off mid-sentence',
    // Citation badges (line N of what was sent to the model).
    citeBadgeTitle: 'Line {line} of what was sent to the model',
    citeBadgeLabel: 'Jump to this line in the log (line {line} of what was sent to the model)',
    noProvider: 'Configure and enable a model in AI settings first',
    providerLoadFailed: 'Could not read the model list',
    providerLoadFailedHint: 'This is a server or network problem, not a missing model. Retry later, or check the backend logs.',
    providerReload: 'Reload',
    askTimeoutWithRetrieval: 'Timed out before the model sent its first word. With server-side retrieval on, the backend reads cluster logs first — the cluster read may be what is stuck, not the model.',

    // What it does once configured — PRODUCT.md names these two questions,
    // and their context sources differ (a cluster snapshot vs a log excerpt).
    // No subject: the panel opens for a pod, a workload or a node — naming
    // "this pod" is wrong on the other two.
    noProviderHint: 'Once configured, it can answer “why it will not start” with a log excerpt, or “what happened” with its event records.',
    askTimeout: 'The request timed out — the model did not answer in time',
    logAnalysisTitle: 'AI log analysis',
    logAnalysisDescription: 'Send a log excerpt to an AI model to find the root cause',
    // Workload aggregated logs: the title must not say "log analysis" as if
    // it were one process — the evidence is a multi-pod axis.
    workloadAnalysisTitle: 'AI workload log analysis',
    workloadAnalysisDescription: 'Send this workload\u2019s aggregated log excerpt to an AI model to find the root cause',
    // The events entry point's title and description — the evidence is a
    // different shape, so the title must not still say "log analysis".
    eventsTitle: 'AI event analysis',
    // The **server-read Pod facts** path: the evidence is assembled by the
    // backend from the cluster at submit time (verdict / container states and
    // restarts / conditions / this Pod's events), and not a byte of evidence
    // comes from the browser. So the panel has **no preview** to show — a
    // snapshot taken when the panel opened would disagree with the facts at
    // submit time.
    podFactsTitle: 'AI Pod diagnosis',
    podFactsDescription: 'The server reads this Pod\u2019s verdict, container states and events to answer what is wrong with it',
    podFactsLabel: 'Pod facts (read by the server at submit time)',
    podFactsNoPreview: 'This evidence is read from the cluster by the server at the moment you ask, so there is no snapshot to preview here.',
    sendsPodFactsTo: 'This sends this Pod\u2019s facts (verdict, container states and restarts, events), read live by the server at submit time, to ',
    podFactsAnalyzePrompt: 'Analyze this Pod\u2019s current state, likely root cause and next troubleshooting steps',
    podFactsQuestionHint: 'Leave empty for a default diagnosis, or ask specifically — why it keeps restarting, which container is broken, or what to check next.',
    askAiPod: 'Ask AI: what is wrong with this Pod',
    // Non-log evidence (event records, node facts) gets its own block: it is
    // a list of records, not a stream of output lines. Mixing it into the log
    // excerpt makes the model read it the way it reads logs.
    contextEvidenceLabel: 'Evidence',
    logExcerpt: 'Log excerpt (last {lines} lines / {count} chars)',
    logExcerptSelected: 'Log excerpt ({lines} selected lines / {count} chars)',
    contextAsOf: 'Facts read at {time}',
    contextAsOfTitle: '{stamp} · {rel}',
    // How much to send is the reader's call: less when the logs hold
    // something sensitive, more when hunting an OOMKilled from three hours ago.
    excerptSizeLabel: 'Choose how many log lines to send to the model',
    aiAnalyze: 'AI analysis',
    analyzing: 'AI is analyzing…',
    analyze: 'Analyze',
    stop: 'Stop',
    retry: 'Retry',
    // The scope changed while the panel was open: the snapshot was taken for
    // the old one, so asking with it answers about the wrong scope.
    scopeStale: 'The cluster or namespace changed, so this context is stale. Reopen the panel to ask again.',
    close: 'Close',
  },
  // Cross-pod historical log search (an **optional** capability).
  history: {
    title: 'Historical logs',
    description: 'Search logs across the namespace \u2014 including pods that finished long ago and earlier runs',
    namespace: 'Namespace',
    pod: 'Pod',
    podPlaceholder: 'empty = all pods',
    container: 'Container',
    containerPlaceholder: 'empty = all containers',
    keyword: 'Keyword',
    keywordPlaceholder: 'full-text match',
    since: 'Since',
    sincePlaceholder: 'e.g. 24h or 7d',
    until: 'Until',
    untilPlaceholder: 'e.g. 3h or ISO time',
    query: 'Query syntax',
    queryPlaceholder: 'level:err container:app -healthz "connection refused"',
    search: 'Search',
    sort: 'Order',
    sortDesc: 'Newest first',
    sortAsc: 'Oldest first',
    traceMessageFallback: 'No trace field is configured: trace queries match the message text, not an exact field',
    levelExactNote: 'The level condition is pre-filtered by the history backend, then decided exactly by Culprit\'s classifier: read {read} lines, dropped {dropped}',
    levelExactNoteWhy:
      'Severity is decided by Culprit\'s classifier, not by a field in the cluster or the log backend — the history backend can only approximate it from candidate field names, level words in the message and the OTel severity number. With a level condition the backend reads that coarse result back and decides it again with the classifier, so "read N lines, dropped M" are the real numbers for the two stages.',
    searchFailed: 'The history search failed',
    narrowed: 'The window exceeds the 30-day cap and was narrowed to the most recent part; original start: {from}',
    pageOffset: 'skipped {offset} rows',
    prevPage: 'Previous',
    nextPage: 'Next',
    analyzeWithAi: 'Analyze with AI',
    // Level chips / field chips / export — the same set as the live panel.
    filterAll: 'All',
    // The numbers on the level chips count **this page**, not the whole
    // range — the backend does not give a total, and inventing one is
    // inventing a false fact about the cluster. The filtering itself runs
    // over the whole range, so the reader has to know the two numbers cover
    // different spans.
    //
    // This holds for the **level** chips only: the number on a field chip is
    // the count of distinct values (the reader opens it to pick a value).
    //
    // Both spans have to be named: the numbers count **this page**, while the
    // filtering runs over **the whole range**. The live panel's chip numbers
    // can promise "clicking this shows you N lines" (its filtering is in the
    // frontend, so the promise is keepable); history search filters on the
    // server over the whole time range and the backend gives no total — so
    // the two spans are laid out side by side instead of a promise that cannot
    // be kept.
    levelChipCountScope: 'the numbers on these chips count this page; the filtering runs over the whole range',
    levelChipTitle: '{count} lines on this page',
    field: 'Field',
    filterField: 'Filter the lines that carry the {field} field',
    pickFieldValue: 'Pick a value of {field}',
    // The row count on a field-value chip counts **this page** — clicking it
    // is a **server-side** condition over the whole range, and the backend
    // gives no total. So this one names the span (the live panel's copy does
    // not have to: its filtering is in the frontend, so "3 lines" is exactly
    // what clicking shows).
    filterByFieldValue: '{field} = {value} ({count} lines on this page)',
    clearFieldFilter: 'Clear the field conditions',
    regexHint: 'Treat bare words and phrases as regular expressions (RE2)',
    caseSensitiveHint: 'Match case-sensitively',
    invalidRegex: 'The backend cannot compile this regex (backreferences and lookaround are not supported in RE2) — it will be matched literally',
    patternPanelTitle: 'Log patterns',
    patternPanelEmpty: 'Nothing on this page can be clustered.',
    pageNote: 'The histogram covers **the whole range** (the backend buckets it by time); the patterns describe **this page** (the backend returns one page).',
    hitsWindowFloor: 'No start given: the histogram counts the last 30 days (from {from})',
    hitsUnavailable: 'Log volume unavailable',
    // The histogram's level semantics are **approximate**.
    //
    // The distribution is counted by the backend while it aligns the range
    // into equal-width time buckets — deciding levels exactly with
    // Culprit's classifier would mean reading the whole range back and
    // classifying it line by line, which is exactly what "count the whole
    // range cheaply" is meant to avoid. So with a level condition the chart
    // uses the backend's approximate semantics and may disagree with the
    // exact decisions in the list below. Saying so keeps a mismatch from
    // reading as "the data is wrong" rather than "the two use different
    // rules".
    hitsLevelApproximate:
      'This chart and its total are counted by the backend\'s approximate rules (a whole-range bucketed count cannot be refined line by line), so they may differ from the exact decisions in the list below.',
    hitsTotal: '{total} lines (whole range)',
    download: 'Download',
    // **"Unavailable" and "zero rows" are different things.**
    //
    // "Unavailable" is about the link between us and the backend; "zero
    // rows" is about the cluster. Showing an empty list when the backend is
    // not configured reads as "this namespace has never had a problem" \u2014
    // and the on-call reader takes that as "we're fine".
    unavailable: 'History search is unavailable',
    empty: 'Searched \u2014 no matching logs in this range',
    resultCount: '{count} rows (from {backend})',
    notConfigured: 'No historical log backend is configured',
  },
  settings: {
    subtitle: 'Configure the Culprit cluster cockpit',
    aiDesc: 'Set up OpenAI / Anthropic / custom endpoints for AI log analysis',
    configHeading: 'Configuration',
    contextHeading: 'Current cluster context',
    clusterLabel: 'Cluster',
    notSelected: 'Not selected',
    switchHint: 'Use the comboboxes in the top bar to switch cluster / namespace.',
    accountHeading: 'Account',
    logout: 'Sign out',
    logoutDesc: 'Clear the local session and return to the sign-in page',
    aboutHeading: 'About',
    aboutApp: 'App',
    aboutTheme: 'Theme',
    aboutStorage: 'Storage',
    aboutStorageValue: 'Theme / language / current cluster / namespace / row density (localStorage)',
    logoutConfirmTitle: 'Sign out?',
    logoutConfirmBody: 'You will be returned to the sign-in page and the local session will be cleared.',
    cancel: 'Cancel',
  },
  nav: {
    dashboard: 'Overview',
    // One naming logic down the whole list: the resource it points at.
    // It was Overview / Pods / Nodes / Services / Workloads / Ingress &
    // Storage / Checks / What changed — three schemes in one menu (plural
    // resource names, a two-resource compound, and a plain-English
    // description), so no two labels were related the same way.
    pods: 'Pods',
    nodes: 'Nodes',
    services: 'Services',
    workloads: 'Workloads',
    access: 'Ingress',
    checks: 'Checks',
    timeline: 'Changes',
    aggregatedLogs: 'Aggregated logs',
    events: 'Events',
    favorites: 'Favorites',
    ai: 'AI Models',
    settings: 'Settings',
    main: 'Main navigation',
    tagline: 'Cluster Cockpit',
    // The rail's language button. It is an *action* (switch to the other
    // language), not a group of options — so it is named "Language", not
    // "Language selector".
    language: 'Language',
    skipToContent: 'Skip to main content',
    skipToNav: 'Skip to navigation',
    openMenu: 'Open menu',
    home: 'Culprit home',
    drawerTitle: 'Navigation menu',
    // The badge counts the last 5 minutes. Without the window, "2" reads
    // like a total.
    warningBadgeHint: 'Warnings in the last 5 minutes ({count})',
    // The button names the action; the panel keeps the product name.
    // Same string for both → a screen reader hears "Ask Culprit" twice
    // and cannot tell the button from the panel it just opened.
    askAi: 'Ask AI',
    // The drawer's command-palette entry. ⌘K is a keyboard chord and does
    // not exist on a touchscreen — yet resource search (type a pod name,
    // jump straight to it) is this product's fastest navigation path and
    // must not be structurally unreachable on a phone. "Search", not
    // "command palette": readers want the capability, not its name.
    search: 'Search / jump to',
  },
  route: {
    login: 'Sign in',
    dashboard: 'Overview',
    // Page titles use the same names as the sidebar — one resource, one
    // name. The sidebar is now uniformly the resource it points at, so the
    // titles follow: Ingress & Storage / What changed are gone here too.
    pods: 'Pods',
    podDetail: 'Pod detail',
    nodes: 'Nodes',
    services: 'Services',
    workloads: 'Workloads',
    access: 'Ingress',
    checks: 'Checks',
    timeline: 'Changes',
    aggregatedLogs: 'Aggregated logs',
    events: 'Events',
    favorites: 'Favorites',
    ai: 'AI Models',
    settings: 'Settings',
  },
  notFound: {
    title: 'Page not found',
    description: 'There is no page at this address.',
    backHome: 'Back to overview',
  },
  state: {
    empty: 'No data',
    error: 'Failed to load',
    // Distinct from "Failed to load": the request never reached the backend,
    // so the reader should check the network or the backend process.
    networkError: 'Cannot reach the backend (network down or timed out)',
    loading: 'Loading…',
    retry: 'Retry',
  },
  // The banner shown when the browser reports being offline. No full-page
  // degradation: the last snapshot is still worth reading, but say how old.
  offline: {
    banner: 'You are offline — this is the data from before the connection dropped',
    bannerSeconds: '{seconds}s ago',
    bannerMinutes: '{minutes} min ago',
  },
  // "How old is what is on screen" — list pages used to say nothing after a
  // disconnect, so the reader took the stale snapshot as the current truth.
  stale: {
    seconds: 'Data updated {seconds}s ago',
    minutes: 'Data updated {minutes} min ago',
    refreshFailed: 'Refresh failed — still showing the last data',
  },
  // Degradation UI when a render error is caught by the error boundary.
  // "Something went wrong" is not enough: the reader needs to know what they
  // can DO — reload, or navigate away via the sidebar.
  fatal: {
    title: 'This page hit a problem',
    body: 'This is a fault in the interface, not in the cluster. Reloading usually clears it.',
    reload: 'Reload',
    navStillWorks: 'The sidebar still works — you can go look at another page first.',
    unhandled: 'A background operation did not finish. The rest of the interface is unaffected.',
  },
  cluster: {
    select: 'Select cluster',
    search: 'Search clusters…',
    empty: 'No matching clusters',
    hintCurrent: 'Current',
  },
  namespace: {
    select: 'Select namespace',
    search: 'Search namespaces…',
    empty: 'No matching namespaces',
    all: 'All namespaces',
    lockedOnDetail: 'A pod detail page takes its namespace from the URL, so this cannot change it',
    // Why the control is greyed out (no permission / load failed). No retry:
    // retrying does not grant permission.
    unavailable: 'Cannot read the namespace list (no permission or the load failed)',
  },
  toast: {
    providerDeleted: 'Deleted provider “{name}”',
    providerSaved: 'Saved provider “{name}”',
    providerDefault: '“{name}” is now the default provider',
    favoriteDeleted: 'Favorite removed',
    favoriteAdded: 'Added {name} to favorites',
    providerActionFailed: 'Action failed, please retry',
    logsCopied: 'Copied {count} log lines to the clipboard',
    logsCopyFailed: 'Copy failed — check the clipboard permission',
    logsDownloaded: 'Downloaded {count} log lines',
    logsCleared: 'Cleared the log view',
    aiAnswerCopied: 'Answer copied',
    aiAnswerCopyFailed: 'Copy failed — check the clipboard permission',
  },
  theme: {
    label: 'Theme',
    light: 'Light',
    dark: 'Dark',
    system: 'System',
  },
  select: {
    placeholder: 'Select',
    search: 'Search {label}…',
    empty: 'No matches',
  },
  log: {
    filterAll: 'All',
    severityLines: '{bucket} · {count} lines',
    // ponytail: see the zh-CN note — unclassified lines get their own bucket.
    severityUnknown: 'Unclassified',
    severityUnknownLines: 'Unclassified · {count} lines',
    severityUnknownRow: 'This line has no recognisable level',
    severityMapLabel: 'Log position and severity map',
    severityMapTitle: 'Severity map · click or drag to jump, arrow keys to scroll',
    // aria-valuetext: the raw value is pixels ("slider 43314"). Say lines.
    severityMapValue: 'Line {line} of {total}',
    // Time histogram (log volume bucketed by time) — 'which minute has the spike'.
    histogramLabel: 'Volume',
    histogramEmpty: 'No log lines with a parseable timestamp to bucket',
    histogramSummary: 'Log volume over time: busiest bucket {peak} lines, {total} lines total ({errors} errors)',
    // A backend bucket count **cannot** count the errors — level fields have
    // no shared name across clusters (many only carry the level in the
    // message body), so grouping by level would need to know the field name
    // first. Such a chart says nothing about errors: reporting "0 errors"
    // would be a lie (that is not "no errors", it is "not counted").
    histogramSummaryNoErrors: 'Log volume over time: busiest bucket {peak} lines, {total} lines total',
    histogramSummaryUnparsed: 'Log volume over time: busiest bucket {peak} lines, {total} lines total ({errors} errors); {unparsed} lines have no parseable timestamp',
    histogramJump: 'Jump to time bucket {n}',
    // Query box autocomplete.
    suggestListLabel: 'Query suggestions',
    suggestKindField: 'field',
    suggestKindValue: 'value',
    suggestKindLevel: 'level',
    suggestKindContainer: 'container',
    suggestKindPod: 'replica',
    suggestKindTrace: 'trace',
    // Visible indicator for the trace filter (the raw `trace:<uuid>` is not self-explanatory).
    traceFilterActive: 'This trace only',
    traceFilterTitle: 'Click to clear the trace filter',
    traceAi: 'Analyze trace',
    traceAiTitle: 'Send this trace\'s logs to AI analysis',
    // See the zh-CN note: the quoted line has rolled out of the buffer.
    citeLineGone: 'That line is no longer in the current log',
    // ponytail: the container row is a filter, not a tab list. It used
    // role="tablist" / role="tab" with no tabpanel and no arrow-key
    // navigation, so a screen reader announced a tab. It is a group of
    // toggle buttons now.
    containerFilterLabel: 'Filter by container',
    container: 'Container',
    // The level row already has an "All"; this one says what it filters.
    containerAll: 'All containers',
    searchPlaceholder: 'Filter (content / container / level) · / to focus search',
    selectedCount: '{count} lines selected',
    selectionHint: '⌘/Ctrl+click selects a row · Shift+click selects a range',
    clearSelection: 'Clear selection',
    regexToggle: 'Regex',
    caseToggle: 'Match case',
    invalidRegex: 'Invalid regex — matching literally',
    hitCounter: 'Match {n} of {total}',
    hitPrev: 'Previous match',
    hitNext: 'Next match',
    timeRangeLabel: 'Time window',
    timeRangeAll: 'All time',
    timeRange5m: 'Last 5 minutes',
    timeRange15m: 'Last 15 minutes',
    timeRange1h: 'Last hour',
    timeRange6h: 'Last 6 hours',
    timeRange24h: 'Last 24 hours',
    traceListLabel: 'Traces',
    traceListTitle: 'Traces in this window',
    traceListHint: 'One row per request. Click a trace to see only its lines.',
    traceListEmpty: 'No trace-tagged lines in the current buffer.',
    // Pattern clustering (same `LogPatterns` component and `aggregatedLogs.pattern*` copy)
    patternListLabel: 'Log patterns',
    patternListTitle: 'Patterns on this screen',
    patternListHint: 'Folds the visible lines into a dozen templates, each with a count, an error count and a sample.',
    patternListEmpty: 'Nothing in the current filter range can be clustered.',
    traceLines: '{count} lines',
    traceErrors: '{count} errors',
    searchLabel: 'Filter logs',
    clearFilterLabel: 'Clear filter',
    searchHistoryLabel: 'Search history',
    searchHistoryClearAll: 'Clear all',
    pauseLabel: 'Pause (P)',
    resumeLabel: 'Resume (K)',
    followOffLabel: 'Turn off auto-follow',
    followOnLabel: 'Turn on auto-follow',
    clearLabel: 'Clear logs',
    copyAllLabel: 'Copy all (C)',
    downloadLabel: 'Download logs',
    shortcutsHelpLabel: 'Keyboard shortcuts (?)',
    shortcutsTitle: 'Shortcuts (?)',
    shortcutsHeading: 'Shortcuts',
    field: 'Fields',
    filterField: 'Filter lines with the {field} field',
    pickFieldValue: 'Pick a value for {field}',
    filterByFieldValue: '{field} = {value} ({count} lines)',
    clearFieldFilter: 'Clear field filter',
    outputLabel: 'Log output (newest on the bottom)',
    newLines: '{count} new · Jump',
    emptyTitle: 'No logs yet',
    // ponytail: see the zh-CN note — a failed read is not an empty log.
    emptyWaiting: 'Waiting for container output…',
    emptyPaused: 'Log stream paused',
    emptyFilteredTitle: 'No matches for the current filter',
    // ponytail: trailing space inside the message — the Chinese form carries
    // its own separator, English needs one before the filter list that follows.
    filteredOut: '{count} lines hidden, ',
    currentFilter: 'Current filter: ',
    filterQuery: '"{query}"',
    clearFilters: 'Clear filters',
    filterTraceTitle: 'Filter by trace_id: {traceId}',
    filterTraceLabel: 'Filter by trace_id {traceId}',
    collapseJson: 'Collapse JSON',
    expandJson: 'Expand JSON',
    toggleJsonLabel: 'Toggle JSON expansion',
    collapse: 'Collapse',
    expandRemaining: 'Expand {count} more chars',
    moreChars: '+{count} chars',
    moreActions: 'More',
    menuToggleWrap: 'Toggle line wrap',
    menuClear: 'Clear the screen',
    clearConfirmTitle: 'Clear the current log?',
    clearConfirmBody: 'The rows on screen are cleared. The logs in the cluster are not affected.',
    clearConfirmOk: 'Clear',
    clearConfirmCancel: 'Cancel',
    wrapStateOn: 'On',
    wrapStateOff: 'Off',
    foldTooltip: 'This group ×{count} (click to expand all)',
    foldMore: '… {count} total',
    foldTitle: '{count} identical lines in this group · click to expand',
    linesUnit: 'lines',
    localTime: 'Local time {tz}',
    localTimeHint: 'The time column shows this machine\u2019s time zone',
    windowFull: 'window holds the last {lines} lines',
    // ponytail: say how much it fetches. This widens the backfill window from
    // 500 lines to the backend's 5000-line cap, and it is offered only ONCE —
    // the button disappears afterwards. Say so before the click, not after.
    loadEarlier: 'Load earlier (up to 5000 lines)',
    // The previous instance — the run before the last restart. It only
    // means anything when the container has restarted.
    previousInstanceLabel: 'Previous',
    previousInstanceOff: 'Show the logs from before the restart',
    previousInstanceOn: 'Showing the logs from before the restart',
    previousInstanceBadge: 'Logs from the previous instance',
    // "It never crashed" is not "the read failed" — the reader's next move
    // is completely different.
    noPreviousInstance: 'This container has never restarted, so there are no logs from before a crash',
    noPreviousInstanceBadge: 'No previous run',
    live: 'Live',
    paused: 'Paused',
    disconnected: 'Disconnected',
    // 403: neither paused nor disconnected. Retrying does not grant
    // permission, and "Disconnected" sends the reader to check the network —
    // the wrong direction.
    denied: 'No permission to read',
    scrollHint: 'Scroll down for the latest',
    autoFollow: 'Auto-follow',
    help: {
      focusSearch: 'Focus search',
      errorsOnly: 'Show errors only (press again to cancel)',
      pause: 'Pause / resume',
      clear: 'Clear logs',
      jumpError: 'Next / previous error line',
      jumpHit: 'Next / previous search match',
      querySyntax:
        'Plain words just work — level, container and content all match. Optional syntax: level:err · container:app · -noise · "exact phrase". The two switches: .* turns a word into a regex, Aa makes matching case-sensitive.',
      scroll: 'Scroll down / up 5 lines',
      toggle: 'Show / hide the shortcut sheet',
    },
  },
  palette: {
    placeholder: 'Type a command, page, or action…',
    // The screen-reader name and description. Neither is drawn: the panel's
    // title is the search box placeholder, its description the footer hints.
    dialogTitle: 'Command palette',
    dialogDescription: 'Type to search pages, actions and pods; arrow keys to choose, Enter to open.',
    noResults: 'No results found.',
    navGroup: 'Navigation',
    resourcesGroup: 'Resources',
    resourcesEmpty: 'No matching pod',
    resourcesTypeToSearch: 'Type at least 2 characters to search pods',
    actionsGroup: 'Actions',
    shortcutsTitle: 'Shortcuts',
    footer: {
      select: 'Select',
      open: 'Open',
      close: 'Close',
      allShortcuts: 'All shortcuts',
    },
    shortcuts: {
      openPalette: 'Open the command palette',
      quickNav: 'Quick jump — press g, then d overview / p pods / l aggregated logs / n nodes / e events / f favorites',
      showPanel: 'Show the shortcuts panel',
      searchNative: 'Search (browser default)',
      logPanelScope: 'Only inside the log panel',
    },
    actions: {
      refresh: 'Refresh the current page',
      jumpToPod: 'Jump to a pod',
      shortcuts: 'Show the shortcuts panel',
      pasteLogs: 'Analyse pasted logs…',
    },
  },
}
