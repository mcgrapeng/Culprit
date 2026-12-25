<script setup lang="ts">
/**
 * 登录前置检查面板：登录表单上方的一块提示，带「一键完成前置准备」。
 *
 * 读者拿到登录地址时并不知道「这台服务器要先连公司内网 / VPN 才能解析
 * Teleport 代理」「服务端还没装 tsh」「内网集群被开关拦下了」。等填完密码
 * 点了登录、转半天才报一句「请检查用户名、密码」，是在浪费他的时间。
 *
 * 两条路径：
 *
 * - 全部满足 → 一行安静的绿勾加「重新检查」，检查项本身收起来（表单是主角）。
 * - 有任何一项不满足 → 琥珀色块：失败项逐条列出（label + 事实 + 下一步），
 *   通过项压成一行；只要失败项里有后端能自动补的（`fixable`），就给一个
 *   「一键完成前置准备」按钮：后端把缺的设置补上（只补缺、不覆盖），再返回
 *   重新检查的结果。
 *
 * 自己拉取 `/auth/preflight`（带表单上下文时走 `/auth/preflight/check`）：
 * 接口失败（旧后端 / mock 测试）时静默不显示，不影响登录主流程。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { CheckCircle2, CircleX, RefreshCw, TriangleAlert, Wand2 } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { authApi, type PreflightCheck, type PreflightResult } from '@/api/endpoints'
import { apiErrorMessage } from '@/lib/apiError'

const props = defineProps<{
  provider: string
  /** 表单上下文（集群凭据传 server / kubeconfig）；变了就重新检查。 */
  params?: Record<string, string>
  /** 这个登录方式「还需要」读者准备什么（账号密码 / kubeconfig …）。 */
  note?: string
}>()

const { t } = useI18n()

const checks = ref<PreflightCheck[]>([])
const ready = ref(true)
const loading = ref(false)
const preparing = ref(false)
const error = ref('')
/** TELEPORT_PROXY 为空时读者在面板里填的代理地址（只有读者知道，问他）。 */
const proxyInput = ref('')

const failing = computed(() => checks.value.filter((c) => !c.ok))
const passing = computed(() => checks.value.filter((c) => c.ok))
/** 失败项里有后端能补齐的 → 才给「一键完成前置准备」。 */
const canPrepare = computed(() => failing.value.some((c) => c.fixable))
const needsProxy = computed(
  () => checks.value.some((c) => c.key === 'proxy_configured' && !c.ok),
)
/** 代理地址是必填的：没填之前一键也没东西可写。 */
const prepareDisabled = computed(() => needsProxy.value && !proxyInput.value.trim())

/** 防迟到响应：只认最后一次发出的请求。 */
let seq = 0
let debounceTimer: ReturnType<typeof setTimeout> | null = null

/** 只传非空参数：空串不代表读者填了什么，别让后端白做一次检查。 */
function contextParams(): Record<string, string> {
  const out: Record<string, string> = {}
  for (const [key, value] of Object.entries(props.params ?? {})) {
    const trimmed = (value ?? '').trim()
    if (trimmed) out[key] = trimmed
  }
  return out
}

function applyResult(r: PreflightResult) {
  checks.value = r.checks ?? []
  ready.value = r.ready
}

async function load() {
  if (!props.provider) return
  const mine = ++seq
  loading.value = true
  try {
    const r = await authApi.preflight(props.provider, contextParams())
    if (mine !== seq) return
    applyResult(r)
    error.value = ''
  } catch {
    if (mine !== seq) return
    // 接口不可用就不打扰读者（不阻塞登录表单）
    checks.value = []
  } finally {
    if (mine === seq) loading.value = false
  }
}

async function prepare() {
  if (preparing.value) return
  preparing.value = true
  try {
    const params = contextParams()
    const proxy = proxyInput.value.trim()
    if (needsProxy.value && proxy) params.proxy = proxy
    const r = await authApi.preparePreflight(props.provider, params)
    applyResult(r)
    error.value = ''
    if (proxy) proxyInput.value = ''
  } catch (e) {
    error.value = apiErrorMessage(e, t('login.preflight.prepareFailed'))
  } finally {
    preparing.value = false
  }
}

onMounted(() => { void load() })

// 表单上下文变了（集群凭据里敲地址 / 粘 kubeconfig，或切了输入模式）→
// 停手 500ms 再查，不在每个按键上打一次后端。
//
// 比的是**原始** params 而不是剥掉空串之后的：切模式时 {kubeconfig: ''}
// 变成 {server: ''} 两者剥完都是 {} —— 不比原始值就收不到通知，上一种模式
// 查出来的检查项（比如旧 kubeconfig 的 exec 插件）会留在屏幕上。
watch(
  () => JSON.stringify(props.params ?? {}),
  (now, before) => {
    if (now === before) return
    if (debounceTimer) clearTimeout(debounceTimer)
    debounceTimer = setTimeout(() => { void load() }, 500)
  },
)

onBeforeUnmount(() => {
  if (debounceTimer) clearTimeout(debounceTimer)
  debounceTimer = null
})
</script>

<template>
  <section
    v-if="checks.length"
    data-preflight
    :data-ready="ready ? 'true' : 'false'"
    :class="[
      'rounded-card border px-3.5 py-3 space-y-2.5',
      ready
        ? 'border-foreground/10 bg-foreground/[0.03]'
        : 'border-warning-border bg-warning-bg',
    ]"
  >
    <!-- 全部通过：一行，安静。检查项本身不再展开，把位置留给表单。 -->
    <div v-if="ready" class="flex items-center justify-between gap-2">
      <p class="flex items-center gap-2 min-w-0 text-base font-medium text-foreground">
        <CheckCircle2 :size="15" :stroke-width="1.75" class="shrink-0 text-success" aria-hidden="true" />
        <span class="truncate">{{ t('login.preflight.ready') }}</span>
      </p>
      <button
        type="button"
        data-preflight-recheck
        class="inline-flex items-center gap-1.5 shrink-0 whitespace-nowrap min-h-6 px-1.5 -my-0.5 rounded-sm text-xs text-muted-foreground hover:text-foreground hover:bg-foreground/[0.06] transition-colors ease-app focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
        :disabled="loading"
        @click="load"
      >
        <RefreshCw :size="12" :stroke-width="1.75" :class="loading ? 'animate-spin' : ''" aria-hidden="true" />
        <span>{{ loading ? t('login.preflight.checking') : t('login.preflight.recheck') }}</span>
      </button>
    </div>

    <template v-else>
      <!-- 标题说「还剩几项」，不写长句；右侧重新检查 shrink-0 + nowrap，
           标题自己折行 —— 之前两边一起折，按钮折成「重新检 / 查」很难看。 -->
      <div class="flex items-start justify-between gap-2">
        <p class="flex items-start gap-2 min-w-0 text-base font-medium leading-5 text-warning">
          <TriangleAlert :size="15" :stroke-width="1.75" class="mt-0.5 shrink-0" aria-hidden="true" />
          <span>{{ t('login.preflight.blockedCount', { n: failing.length }) }}</span>
        </p>
        <button
          type="button"
          data-preflight-recheck
          class="inline-flex items-center gap-1.5 shrink-0 whitespace-nowrap min-h-6 px-1.5 -mt-0.5 rounded-sm text-xs text-muted-foreground hover:text-foreground hover:bg-foreground/[0.06] transition-colors ease-app focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
          :disabled="loading"
          @click="load"
        >
          <RefreshCw :size="12" :stroke-width="1.75" :class="loading ? 'animate-spin' : ''" aria-hidden="true" />
          <span>{{ loading ? t('login.preflight.checking') : t('login.preflight.recheck') }}</span>
        </button>
      </div>

      <!-- 失败项：一行事实（label · detail），下面一行「下一步做什么」 -->
      <ul class="space-y-2">
        <li v-for="c in failing" :key="c.key" class="space-y-0.5">
          <p class="flex items-start gap-1.5 text-xs leading-relaxed">
            <CircleX :size="13" :stroke-width="2" class="mt-0.5 shrink-0 text-warning" aria-hidden="true" />
            <span class="min-w-0">
              <span class="font-medium text-foreground">{{ c.label }}</span>
              <span v-if="c.detail" class="text-muted-foreground"> · {{ c.detail }}</span>
            </span>
          </p>
          <p v-if="c.fix" class="pl-[19px] text-xs leading-relaxed text-warning">{{ c.fix }}</p>
        </li>
      </ul>

      <!-- 已通过项压成一行 —— 读者扫一眼知道哪些不用管，不占失败项的位置 -->
      <p v-if="passing.length" class="flex items-start gap-1.5 text-xs leading-relaxed text-muted-foreground">
        <CheckCircle2 :size="13" :stroke-width="1.75" class="mt-0.5 shrink-0" aria-hidden="true" />
        <span class="min-w-0">
          {{ t('login.preflight.passedSummary', { n: passing.length, labels: passing.map((c) => c.label).join(' · ') }) }}
        </span>
      </p>

      <!-- TELEPORT_PROXY 为空：代理地址只有读者知道，给一个框 + 一键写入 -->
      <div v-if="needsProxy" class="space-y-1.5">
        <label class="text-xs font-medium block" for="login-teleport-proxy">
          {{ t('login.preflight.proxyLabel') }}
        </label>
        <Input
          id="login-teleport-proxy"
          v-model="proxyInput"
          variant="glass"
          type="text"
          autocomplete="off"
          :placeholder="t('login.preflight.proxyPlaceholder')"
          :disabled="preparing"
          @keydown.enter.prevent="prepare"
        />
      </div>

      <p v-if="error" class="text-xs text-error" role="alert">{{ error }}</p>

      <Button
        v-if="canPrepare"
        data-preflight-prepare
        variant="outline"
        size="sm"
        class="w-full"
        :loading="preparing"
        :disabled="prepareDisabled"
        @click="prepare"
      >
        <template #icon><Wand2 :size="13" :stroke-width="1.75" /></template>
        {{ preparing ? t('login.preflight.preparing') : t('login.preflight.prepare') }}
      </Button>

      <p v-if="note" class="text-xs leading-relaxed text-muted-foreground">{{ note }}</p>
    </template>
  </section>
</template>
