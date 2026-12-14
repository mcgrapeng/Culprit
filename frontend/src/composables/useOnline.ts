import { getCurrentScope, onScopeDispose, ref } from 'vue'

/**
 * 浏览器是否在线。
 *
 * 断网之后这个界面以前什么都不会说：仪表盘会保留旧快照并显示「更新于
 * HH:mm:ss」（那个设计是对的），但 Pod 列表、事件、节点页会静静停在上一次
 * 的数据上，看起来和「集群没变化」一模一样。对一个「内网部署、你的集群你的
 * 数据」的工具，断网是预期内的场景 —— 而值班的人会把自己看到的那一版当成
 * 现在的真相。
 *
 * 所以只做一件事：如实说「你离线了，屏幕上是 N 秒前的数据」。不整页降级 ——
 * 旧数据仍然有价值（读者正在看的那一屏），只是要标清它有多旧。
 *
 * `navigator.onLine` 只反映本机网卡状态：它为 true 时后端仍可能连不上（内网
 * 抖动、VPN 断了、apiserver 挂了）。所以这只是「浏览器认为自己离线」这一个
 * 信号，请求层的失败照旧由各自的 error 路径处理。
 */
const online = ref(
  typeof navigator !== 'undefined' ? navigator.onLine : true,
)

/** 模块级：整个应用一个监听器，不随组件重复注册。 */
if (typeof window !== 'undefined') {
  window.addEventListener('online', () => { online.value = true })
  window.addEventListener('offline', () => { online.value = false })
}

/**
 * 恢复在线时调一次（04-P3-7）。
 *
 * 断网期间若没有触发过加载，`stale.visible()` 是 false（它要求上次刷新失败
 * 过），恢复在线后横幅消失、旧行留下且无「多旧」提示 —— 读者把断网前的
 * 20 行当成现在的。列表页没有轮询，没有任何东西会自愈。
 */
export function onOnline(cb: () => void): void {
  if (typeof window === 'undefined') return
  const handler = () => cb()
  window.addEventListener('online', handler)
  if (getCurrentScope()) onScopeDispose(() => window.removeEventListener('online', handler))
}

export function useOnline() {
  return { online }
}
