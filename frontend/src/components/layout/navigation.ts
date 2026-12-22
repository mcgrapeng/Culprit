/**
 * 顶层页面的唯一清单。
 *
 * 侧栏和命令面板（⌘K）都从这里读。之前是两份各自硬编码的列表 —— 侧栏加了
 * services / workloads / access / checks / timeline，命令面板还停在六项，
 * 于是那些页面在 ⌘K 里搜不到、面板答「没有匹配」。一份清单两处渲染，加页面
 * 就不会再只加一半。
 *
 * 与路由表的一致性由 `src/__tests__/navCoverage.spec.ts` 守着：新增一个
 * 顶层路由而忘了登记在这里，CI 会红。
 */
import type { Component } from 'vue'
import {
  Activity, Box, Boxes, Globe, History, LayoutDashboard, Network,
  ScrollText, Server, Settings, ShieldCheck, Sparkles, Star,
} from '@lucide/vue'

export interface NavEntry {
  path: string
  /** i18n key。label 是 chrome，跟着语言变。 */
  labelKey: string
  icon: Component
  /**
   * 搜索索引：中英文双语 + 常见别名，刻意不翻译。
   *
   * 英文界面下的中文读者（或反过来）也要搜得出来；翻译了就成了「英文界面
   * 只有英文关键词」。
   */
  keywords: string[]
  /**
   * 侧栏主列表是否渲染。
   *
   * AI 模型是配置页，住在设置里 —— 它可以从 ⌘K 直达，但不跟总览 / Pods
   * 这类每天干活的面并排（见 AppSidebar 里那段注释）。
   *
   * **设置自己也不在主列表里**：它在侧栏底部那一块（见 AppSidebar 的
   * 偏好区）。主列表末尾已有它的时候，底部又有一枚 —— 同一个目的地出现两
   * 次，读者会以为是两个不同的东西（一个内容页、一个偏好开关）。
   *
   * 它仍然在清单里：⌘K 要能搜到它，路由表也要求每个顶层页面都在清单里
   * （`navCoverage.spec.ts`）。
   */
  inSidebar: boolean
}

export const NAV_ENTRIES: NavEntry[] = [
  {
    path: '/dashboard', labelKey: 'nav.dashboard', icon: LayoutDashboard, inSidebar: true,
    keywords: ['dashboard', 'overview', '总览', '首页', 'home'],
  },
  {
    path: '/pods', labelKey: 'nav.pods', icon: Box, inSidebar: true,
    keywords: ['pod', 'pods', '容器', 'workload', 'deployment'],
  },
  {
    // 聚合日志是产品的第一卖点：页内已经自带 WorkloadTargetPicker，
    // 不再依赖 query 参数才能进入，所以它必须是导航目的地（侧栏 + ⌘K）。
    path: '/logs/aggregate', labelKey: 'nav.aggregatedLogs', icon: ScrollText, inSidebar: true,
    keywords: ['logs', 'log', 'aggregate', 'aggregated', 'workload', '日志', '聚合', '聚合日志', '检索', '过滤'],
  },
  {
    path: '/nodes', labelKey: 'nav.nodes', icon: Server, inSidebar: true,
    keywords: ['node', 'nodes', '节点', '机器', 'host'],
  },
  {
    // Service 排在节点之后：现场那句「服务怎么不通了」的排查入口。
    path: '/services', labelKey: 'nav.services', icon: Network, inSidebar: true,
    keywords: ['service', 'services', '服务', 'endpoint', '端点', 'port', '端口'],
  },
  {
    // 工作负载紧跟在 Service 后面：同一个问题的另一半。
    path: '/workloads', labelKey: 'nav.workloads', icon: Boxes, inSidebar: true,
    keywords: ['workload', 'workloads', '工作负载', 'deployment', 'statefulset', 'daemonset', 'replicaset', '副本'],
  },
  {
    // 入口与容量：Ingress / PVC / HPA。
    path: '/access', labelKey: 'nav.access', icon: Globe, inSidebar: true,
    keywords: ['access', 'ingress', 'pvc', 'hpa', '入口', '容量', '存储', 'storage', '域名'],
  },
  {
    // 检查器：一组确定性规则跑出的发现清单。
    path: '/checks', labelKey: 'nav.checks', icon: ShieldCheck, inSidebar: true,
    keywords: ['checks', 'check', '检查器', '规则', 'rule', 'findings', '发现', 'audit', '审计'],
  },
  {
    // 变更时间线：「昨天还好好的，今天不行了」。
    path: '/timeline', labelKey: 'nav.timeline', icon: History, inSidebar: true,
    keywords: ['timeline', 'changes', 'history', '时间线', '变更', '改动', 'what changed'],
  },
  {
    path: '/events', labelKey: 'nav.events', icon: Activity, inSidebar: true,
    keywords: ['event', 'events', '事件', '告警', 'warning'],
  },
  {
    path: '/favorites', labelKey: 'nav.favorites', icon: Star, inSidebar: true,
    keywords: ['favorite', 'favorites', '收藏', '书签', 'bookmark'],
  },
  {
    path: '/ai', labelKey: 'nav.ai', icon: Sparkles, inSidebar: false,
    keywords: ['ai', 'model', 'models', 'provider', 'llm', '模型', '配置', 'openai'],
  },
  {
    path: '/settings', labelKey: 'nav.settings', icon: Settings, inSidebar: false,
    keywords: ['setting', 'settings', '配置', 'preferences', 'preference'],
  },
]
