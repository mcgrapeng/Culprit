import { getCurrentScope, onScopeDispose, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import dayjs from '@/utils/dayjs'

// ponytail: 一个全站共享的心跳，让「相对时间」自己会走。
//
// 之前 formatRel 读 Date.now()，而 Date.now() 不是响应式的 —— 相对时间
// 只在组件**因为别的原因**重渲染时才重算。一个什么都不动的页面，
// 「更新于 几秒前」会一直显示「几秒前」，事件列表里的「3 小时前」也
// 一直是「3 小时前」。这不是显示得慢，是显示在说假话：这个页面唯一的
// 新鲜度信号，停在了它最后一次被渲染的那一刻。
//
// 心跳只做一件事：每 30 秒把 now 推进一步。读 now.value 的组件会跟着
// 重渲染，formatRel 里的 60s 桶随之失效，值就重算了。
const now = ref(Date.now())

let timer: ReturnType<typeof setInterval> | null = null
let users = 0

/**
 * 切回标签页时立刻推一步心跳。
 *
 * 后台标签页的定时器被浏览器钳到 ~1 分钟：切走 20 分钟回来，第一眼显示的
 * 还是「2 分钟前」（相对时间是新鲜度信号，这是在说假话），最长要等下一次
 * 定时器才自愈。visibilitychange 是可靠的「读者回来了」信号，不受钳制
 * （03-P2-10，与 useRefreshOnVisible 同一个论证）。
 */
function onVisibilityTick() {
  if (typeof document !== 'undefined' && document.visibilityState === 'visible') {
    now.value = Date.now()
  }
}

function acquire() {
  users += 1
  if (timer === null) {
    timer = setInterval(() => { now.value = Date.now() }, 30_000)
    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', onVisibilityTick)
    }
  }
  // 组件卸载时把计数还回去，最后一个用户走了就把定时器停掉 —— 一个
  // 30 秒一次的定时器在测试里会变成「测试没有结束」的红灯。
  if (getCurrentScope()) onScopeDispose(release)
}

function release() {
  users = Math.max(0, users - 1)
  if (users === 0 && timer !== null) {
    clearInterval(timer)
    timer = null
    if (typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', onVisibilityTick)
    }
  }
}

/**
 * English relative times have to fit the narrow columns this product uses
 * (`w-16` on the dashboard, `7.5rem` on Changes). dayjs's default
 * "a few seconds ago" is 17 characters and wraps to 2–3 lines at 12px.
 * Keep the same meaning in compact units: just now / 5m ago / 2h ago.
 */
function compactEnglish(iso: string, atMs: number): string | null {
  const m = dayjs(iso)
  if (!m.isValid()) return null
  const diff = atMs - m.valueOf()
  if (diff < 0) return null
  if (diff < 45_000) return 'just now'
  const minutes = Math.floor(diff / 60_000)
  if (minutes < 60) return `${minutes}m ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours}h ago`
  const days = Math.floor(hours / 24)
  if (days < 30) return `${days}d ago`
  const months = Math.floor(days / 30)
  if (months < 12) return `${months}mo ago`
  return `${Math.floor(days / 365)}y ago`
}

/**
 * One relative-time formatter for the whole app.
 *
 * The same `formatRel` was written three times — DashboardView (memoized),
 * EventsView and PodDetailView (not memoized) — and they drifted: the two
 * plain copies re-parse the timestamp for every row, and none of them
 * re-render on a locale switch unless the caller happens to read
 * `locale.value`.
 *
 * This version memoizes per (locale, 60s bucket, timestamp), so a 500-row
 * event list costs one dayjs parse per distinct timestamp per minute, and a
 * language switch invalidates the cache by construction.
 */
export function useRelativeTime() {
  const { locale } = useI18n()
  const cache = new Map<string, string>()
  acquire()

  function formatRel(iso: string | null | undefined): string {
    if (!iso) return '—'
    // 读 now.value 建立依赖：组件渲染时读它，心跳推进时它就跟着重渲染。
    // 桶仍然按分钟算 —— 「几秒前」在一分钟之内本来就是同一句话。
    const bucket = Math.floor(now.value / 60_000)
    const key = `${locale.value}:${bucket}:${iso}`
    let v = cache.get(key)
    if (v === undefined) {
      if (locale.value === 'en-US') {
        v = compactEnglish(iso, now.value) ?? dayjs(iso).fromNow()
      } else {
        v = dayjs(iso).fromNow()
      }
      cache.set(key, v)
      if (cache.size > 1000) cache.clear()
    }
    return v
  }

  return { formatRel }
}
