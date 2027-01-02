import { computed, type ComputedRef, type Ref } from 'vue'

import { metricsApi } from '@/api/endpoints'
import type {
  ClusterMetricsOut,
  NodeMetricsOut,
  PodMetricsOut,
} from '@/api/types'
import { useResource, type ResourceHandle } from '@/composables/useResource'

/**
 * 资源用量（metrics.k8s.io）的读取。
 *
 * ## 「读不到」不是「没数据」
 *
 * metrics-server 没装 / 被裁 / 权限不足时，后端返回的是 `readable=false`
 * 且 `reason` 说明为什么 —— HTTP 200。这两件事要分开：
 *
 * - `readable=true` 且有值 → 有数据，画图；
 * - `readable=false` → **读不到**，页面显示原因，**不画空图**。
 *
 * 混起来的后果是页面对着一个读不到的集群画一根 0 高度的条 —— 读者会
 * 以为「这个节点不用 CPU」。
 *
 * ## 为什么用 useResource 而不是自己写 load
 *
 * `useResource` 已经在五个页面里收口了「onMounted + watch + load +
 * loading/error refs」这套三件套，还有两个我们不想要自己重写的东西：
 *
 * - **并发序**：被新一次加载超过的响应不写 `data`（切集群时旧响应落地
 *   会把新集群的数据盖掉）；
 * - **403 与 500 分开**：前者不能配重试按钮（重试不会授予权限）。
 *
 * ## HTTP 失败 vs 读不到
 *
 * 网络断了、后端 500 了，那是**请求失败**，与「读不到」不是一回事：前者
 * 可以重试，后者重试也没用（除非去装 metrics-server）。所以两者分开两个
 * 字段。
 */
export interface MetricsState<T> {
  /** 读到的数据。null = 还没读到，或读失败了。 */
  data: Ref<T | null>
  loading: Ref<boolean>
  /** HTTP 层的失败。null = 请求本身没问题。 */
  error: Ref<string | null>
  /** HTTP 失败的状态码（403 与 500 要分开说）。 */
  errorStatus: Ref<number | null>
  /**
   * 「读不到」的原因。**不是**请求失败 —— metrics-server 没装时后端
   * 照样回 200，只是 `readable=false`。
   */
  unreadableReason: ComputedRef<string | null>
  /** 读到了吗。false = 读不到（不是「没有数据」而是「读不到」）。 */
  readable: ComputedRef<boolean>
  /** 再读一次。 */
  reload: () => Promise<void>
}

function metricsState<T>(
  resource: ResourceHandle<T>,
  isReadable: (d: T) => boolean,
  reasonOf: (d: T) => string | null,
): MetricsState<T> {
  const data = resource.data
  return {
    data,
    loading: resource.loading,
    error: resource.error,
    errorStatus: resource.errorStatus,
    unreadableReason: computed(() => {
      const d = data.value
      if (!d || isReadable(d)) return null
      return reasonOf(d)
    }),
    readable: computed(() => {
      const d = data.value
      return !!d && isReadable(d)
    }),
    reload: resource.reload,
  }
}

/** 集群级用量（Overview 用）。 */
export function useClusterMetrics(
  cluster: Ref<string | null | undefined>,
  namespace: Ref<string | null | undefined>,
): MetricsState<ClusterMetricsOut> {
  const resource = useResource<ClusterMetricsOut>(
    () => metricsApi.cluster({ cluster: cluster.value, namespace: namespace.value }),
    { watch: () => [cluster.value, namespace.value] },
  )
  return metricsState(resource, (d) => d.readable, (d) => d.reason ?? null)
}

/** 一个节点的用量（节点页的卡片用）。 */
export function useNodeMetrics(
  cluster: Ref<string | null | undefined>,
  name: Ref<string | null | undefined>,
): MetricsState<NodeMetricsOut> {
  const resource = useResource<NodeMetricsOut>(
    () => metricsApi.node({ cluster: cluster.value, name: name.value! }),
    {
      watch: () => [cluster.value, name.value],
      skip: () => !name.value,
    },
  )
  return metricsState(resource, (d) => d.readable, (d) => d.reason ?? null)
}

/** 一个 Pod 的容器用量（Pod 详情页用）。 */
export function usePodMetrics(
  cluster: Ref<string | null | undefined>,
  namespace: Ref<string | null | undefined>,
  name: Ref<string | null | undefined>,
): MetricsState<PodMetricsOut> {
  const resource = useResource<PodMetricsOut>(
    () => metricsApi.pod({
      cluster: cluster.value,
      namespace: namespace.value!,
      name: name.value!,
    }),
    {
      watch: () => [cluster.value, namespace.value, name.value],
      skip: () => !namespace.value || !name.value,
    },
  )
  return metricsState(resource, (d) => d.readable, (d) => d.reason ?? null)
}

/**
 * 图表的 aria 描述（读屏用）。
 *
 * 「几个节点上报了用量」是这张图能回答而装饰柱形答不了的问题 ——
 * 读屏的人看不到柱形，只能靠这句话。
 */
export function chartAriaLabel(summary: {
  nodesReporting: number | null
  nodesTotal: number | null
}): string {
  if (summary.nodesReporting === null || summary.nodesTotal === null) {
    return '资源用量'
  }
  return `资源用量：${summary.nodesReporting}/${summary.nodesTotal} 个节点上报`
}
