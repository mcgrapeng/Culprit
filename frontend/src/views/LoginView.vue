<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ChevronDown, CircleAlert, LogIn, RefreshCw, Server } from '@lucide/vue'
import { GlassActionButton, GlassCard } from '@thegw/liquidglass-vue'
import { useReducedMotion } from 'motion-v'
import GlassAmbient from '@/components/common/GlassAmbient.vue'
import LoginLightLines from '@/components/common/LoginLightLines.vue'
import { loginGlassOptics } from '@/lib/glassOptics'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { CardContent } from '@/components/ui/card'
import InteractiveGridPattern from '@/components/ui/interactive-grid-pattern/InteractiveGridPattern.vue'
import AppSelect from '@/components/ui/AppSelect.vue'
import LogoMark from '@/components/common/LogoMark.vue'
import ThemeToggle from '@/components/common/ThemeToggle.vue'
import LocaleSwitcher from '@/i18n/LocaleSwitcher.vue'
import LoginField from '@/components/auth/LoginField.vue'
import CredentialsFields from '@/components/auth/CredentialsFields.vue'
import PreflightPanel from '@/components/auth/PreflightPanel.vue'
import { buildLoginPayload, isOtpField, validateCredentialsInput, type CredMode } from '@/lib/loginPayload'
import { useAuthStore } from '@/stores/auth'
import { useClusterStore } from '@/stores/cluster'
import type { ProviderField } from '@/api/endpoints'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const { t, te } = useI18n()
const reduceMotion = useReducedMotion()
// Live WebGL glass is expensive: mounting it synchronously on first paint
// blocked the login page for seconds on software GL. Keep the static glass
// fallback for first paint and enable the live layer only after idle — and
// never on reduced-motion, coarse-pointer (touch) or small screens.
const liveGlassEnabled = ref(false)
const glassLive = computed(() => liveGlassEnabled.value && !reduceMotion.value)
let cancelGlassEnable: (() => void) | null = null
onMounted(() => {
  if (typeof window === 'undefined') return
  const matches = (q: string) =>
    typeof window.matchMedia === 'function' && window.matchMedia(q).matches
  if (
    reduceMotion.value
    || matches('(prefers-reduced-motion: reduce)')
    || matches('(pointer: coarse)')
    || matches('(max-width: 640px)')
  ) {
    return
  }
  const enable = () => {
    liveGlassEnabled.value = true
    cancelGlassEnable = null
  }
  if (typeof window.requestIdleCallback === 'function') {
    const id = window.requestIdleCallback(enable, { timeout: 1500 })
    cancelGlassEnable = () => window.cancelIdleCallback(id)
  } else {
    const id = window.setTimeout(enable, 350)
    cancelGlassEnable = () => window.clearTimeout(id)
  }
})
onBeforeUnmount(() => {
  cancelGlassEnable?.()
  cancelGlassEnable = null
})

const username = ref('')
const fieldValues = reactive<Record<string, string>>({})
const cluster = ref('')
const chosenProviderId = ref<string | null>(null)
// True after a successful login that found zero Kubernetes clusters: there
// is no session kubeconfig, so entering the app would 409 on every page.
const noClusters = ref(false)
const statusLoading = ref(false)

const credMode = ref<CredMode>('kubeconfig')
const useBasic = ref(false)
/** MFA 验证码默认不出现：点「填验证码」展开，或服务端报 mfa_required 自动展开。 */
const showOtp = ref(false)
/** 高级设置（JumpServer 的组织 / KoKo / known_hosts 等）默认折叠。 */
const showAdvanced = ref(false)

const availableClusters = computed(() => auth.pendingClusters)
const providers = computed(() => {
  const list = auth.status?.providers ?? []
  if (list.length) return list
  return auth.status?.provider ? [auth.status.provider] : []
})

/**
 * 还没做好的登录方式：标签置灰 + 「敬请期待」，选不中。
 *
 * 只在还有别的登录方式可用时才置灰 —— 如果这台部署只配了它，
 * 把它锁死等于把人关在门外，那种情况退回正常表单。
 */
const COMING_SOON_PROVIDER_IDS = new Set(['jumpserver'])
const comingSoonIds = computed(() => {
  const list = providers.value
  if (list.length <= 1) return new Set<string>()
  return new Set(list.filter((p) => COMING_SOON_PROVIDER_IDS.has(p.id)).map((p) => p.id))
})
function isComingSoon(id: string) {
  return comingSoonIds.value.has(id)
}

const activeProvider = computed(() => {
  if (chosenProviderId.value && !isComingSoon(chosenProviderId.value)) {
    const found = providers.value.find((p) => p.id === chosenProviderId.value)
    if (found) return found
  }
  return providers.value.find((p) => !isComingSoon(p.id)) ?? providers.value[0] ?? null
})
const activeProviderId = computed(() => activeProvider.value?.id ?? '')

/** 集群凭据本身就是身份，不问「用户名」；第三方插件可用 uses_username 声明。 */
const usesUsername = computed(() => {
  const p = activeProvider.value
  if (!p) return false
  if (typeof p.uses_username === 'boolean') return p.uses_username
  return p.id !== 'credentials'
})

const fields = computed<ProviderField[]>(() => activeProvider.value?.fields ?? [])
const otpField = computed(() => fields.value.find(isOtpField) ?? null)

/**
 * 前置检查的面板与表单上下文。
 *
 * 集群凭据的前置检查要看读者当前填的东西：地址模式看 API Server 能不能到、
 * 明文 http 允不允许；kubeconfig 模式看里面用到的 exec 插件在不在服务端。
 * Teleport 的上下文在面板自己的代理地址输入框里。
 */
const preflightParams = computed<Record<string, string>>(() => {
  const out: Record<string, string> = {}
  if (activeProviderId.value !== 'credentials') return out
  if (credMode.value === 'kubeconfig') {
    out.kubeconfig = fieldValues.kubeconfig ?? ''
  } else {
    out.server = fieldValues.server ?? ''
  }
  return out
})
const preflightNote = computed(() => {
  if (activeProviderId.value === 'teleport') return t('login.preflight.accountNote')
  if (activeProviderId.value === 'credentials') return t('login.preflight.credentialsNote')
  return ''
})

/** 非高级、非 MFA 的字段；credentials 只留 insecure（其它由 credMode 模板管）。 */
const primaryFields = computed(() => {
  const list = fields.value.filter((f) => !f.advanced && !isOtpField(f))
  if (activeProviderId.value === 'credentials') return list.filter((f) => f.name === 'insecure')
  return list
})

/** JumpServer 把「JumpServer 地址」放在用户名上面：连哪台 → 谁 → 密码。 */
const fieldsBeforeUsername = computed(() =>
  activeProviderId.value === 'jumpserver'
    ? primaryFields.value.filter((f) => f.name === 'jumpserver_url')
    : [],
)
const fieldsAfterUsername = computed(() =>
  activeProviderId.value === 'jumpserver'
    ? primaryFields.value.filter((f) => f.name !== 'jumpserver_url')
    : primaryFields.value,
)
const advancedFields = computed(() => fields.value.filter((f) => f.advanced && !isOtpField(f)))
/** 短字段先排两列，长文本与勾选项放后面整行 —— 避免两列网格留半格空位。 */
const advancedShortFields = computed(() =>
  advancedFields.value.filter((f) => f.type !== 'textarea' && f.type !== 'checkbox'),
)
const advancedWideFields = computed(() =>
  advancedFields.value.filter((f) => f.type === 'textarea' || f.type === 'checkbox'),
)

function chooseProvider(id: string) {
  if (chosenProviderId.value === id) return
  if (isComingSoon(id)) return
  chosenProviderId.value = id
  username.value = ''
  for (const key of Object.keys(fieldValues)) fieldValues[key] = ''
  credMode.value = 'kubeconfig'
  useBasic.value = false
  showOtp.value = false
  showAdvanced.value = false
  auth.error = null
}

function providerTabLabel(p: { id: string; label: string }): string {
  const key = `login.providerLabel.${p.id}`
  return te(key) ? t(key) : p.label
}

function focusOtp() {
  nextTick(() => document.getElementById('login-otp')?.focus())
}

watch(
  () => auth.errorCode,
  (code) => {
    if (code !== 'mfa_required' && code !== 'bad_otp') return
    if (!otpField.value) return
    if (!showOtp.value) showOtp.value = true
    focusOtp()
  },
)

async function toggleOtp() {
  showOtp.value = !showOtp.value
  if (showOtp.value) {
    focusOtp()
  } else if (otpField.value) {
    fieldValues[otpField.value.name] = ''
  }
}

const openDeployment = computed(
  () => auth.status?.auth_required === false
    && auth.status !== null
    && availableClusters.value.length === 0
    && providers.value.length === 0,
)
const bearerOnly = computed(
  () => !openDeployment.value
    && auth.status !== null
    && !auth.clustersError
    && availableClusters.value.length === 0
    && fields.value.length === 0,
)
const showForm = computed(
  () => !openDeployment.value
    && auth.status !== null
    && !auth.clustersError
    && availableClusters.value.length === 0
    && (fields.value.length > 0 || usesUsername.value),
)

function clearForm() {
  username.value = ''
  for (const f of fields.value) fieldValues[f.name] = ''
  cluster.value = ''
  noClusters.value = false
}

async function redirectAfterLogin() {
  // `next` 来自 URL：只接受同源绝对路径，拒绝 "//evil.com" 与 "/\evil.com"。
  const raw = route.query.next
  const next = typeof raw === 'string' && /^\/(?![/\\])/.test(raw) ? raw : '/dashboard'
  await auth.loadScope()
  await router.replace(next)
}

async function relogin() {
  await auth.logout()
  clearForm()
}

async function prepareOpenMode() {
  await auth.loadScope()
}
const openModeSweep = { from: 'center' as const, change: () => router.push('/dashboard') }

/** Retry reading /auth/status after a transient network/server failure. */
async function retryStatus() {
  if (statusLoading.value) return
  statusLoading.value = true
  try {
    await auth.refreshStatus()
  } finally {
    statusLoading.value = false
  }
}

/** Pre-select the cluster this identity used last, if it is still offered. */
function preselectCluster() {
  const saved = useClusterStore().savedClusterFor(auth.sessionOwner ?? 'open')
  cluster.value = saved && availableClusters.value.includes(saved) ? saved : ''
}

async function submitAuth() {
  if (auth.busy) return
  const uname = username.value.trim()
  if (usesUsername.value && !uname) return
  const invalid = validateCredentialsInput(
    { providerId: activeProviderId.value, values: fieldValues, credMode: credMode.value, useBasic: useBasic.value },
    t,
  )
  if (invalid) {
    auth.error = invalid
    return
  }
  const payload = buildLoginPayload({
    providerId: activeProviderId.value,
    fields: fields.value,
    values: fieldValues,
    credMode: credMode.value,
    useBasic: useBasic.value,
    showOtp: showOtp.value,
  })
  noClusters.value = false
  const r = await auth.login(uname, payload, activeProviderId.value || null)
  if (!r || r.clusters_error) return
  if (r.kube_clusters.length === 0) {
    // No kubeconfig was written for this session, so every data route would
    // answer 409. Show an explicit empty state instead of walking in.
    clearForm()
    noClusters.value = true
    return
  }
  if (r.kube_clusters.length === 1) {
    if (!(await auth.chooseCluster(r.kube_clusters[0]))) return
  } else {
    // Multiple clusters: render the picker with the saved choice preselected.
    preselectCluster()
    return
  }
  clearForm()
  await redirectAfterLogin()
}

async function submitPick() {
  if (!cluster.value || auth.busy) return
  if (!(await auth.chooseCluster(cluster.value.trim()))) return
  clearForm()
  await redirectAfterLogin()
}

async function onRetryClusters() {
  if (!(await auth.retryClusters())) return
  if (availableClusters.value.length === 0) {
    clearForm()
    noClusters.value = true
    return
  }
  if (availableClusters.value.length === 1) {
    if (!(await auth.chooseCluster(availableClusters.value[0]))) return
  } else {
    preselectCluster()
    return
  }
  clearForm()
  await redirectAfterLogin()
}
</script>

<template>
  <div class="login-safe relative min-h-dvh flex flex-col items-center justify-center overflow-hidden">
    <div class="login-backdrop pointer-events-none absolute inset-0" aria-hidden="true" />
    <GlassAmbient variant="login" />
    <InteractiveGridPattern class="z-0" :squares="[24, 16]" />
    <!--
      两条动态光带画在**网格之上**（z-1），卡片之下（z-10）。

      层级不是随手排的：网格的描边若压在光带**下面**，那道光就被网格线切
      成一段段方块 —— 读作「方块」，不读作「光」。`screen` 混合让光带与网格
      相加，两层叠在一起才是一道连续的光扫过网格。

      它们不进玻璃的取景（`except` 只排除 `.glass-ambient`）—— 光带在卡片
      **后面**，卡片是 82% 的底，字面不受影响。
    -->
    <LoginLightLines class="z-1" />

    <div class="login-card-in relative z-10 w-full max-w-[440px] min-h-0 flex flex-col max-h-[calc(100dvh-6rem)]">
      <!--
        环境层（光晕 + 两条品牌彩带）不进玻璃的取景：`except` 把它从背板图里
        拿掉。彩带被折射/磨砂之后会把整张卡面提亮成一团雾，字就坐在雾上 ——
        旧版彩带被撤掉就是因为这个。彩带照旧从卡片两侧露出来，卡面保持干净。
      -->
      <component
        :is="glassLive ? GlassCard : 'div'"
        v-bind="glassLive ? { live: true, blur: 14, tint: 0.82, optics: loginGlassOptics, except: '.glass-ambient' } : {}"
        class="login-glass-card w-full rounded-card min-h-0 flex flex-col"
      >
        <CardContent class="p-6 sm:p-7 flex flex-col min-h-0 flex-1 overflow-hidden">
          <div class="flex items-center gap-3 mb-5 shrink-0">
            <span
              class="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-card border border-foreground/10 bg-foreground/[0.05]"
              aria-hidden="true"
            >
              <LogoMark :size="24" />
            </span>
            <div class="min-w-0">
              <h1 class="font-wordmark text-2xl leading-none tracking-[-0.008em]">Culprit</h1>
              <p class="text-xs text-muted-foreground mt-1.5">{{ t('nav.tagline') }}</p>
            </div>
          </div>

          <!-- 可滚动区：所有字段都在这里滚，卡片本身不会长高顶出屏幕 -->
          <div class="min-h-0 flex-1 overflow-y-auto -mx-1 px-1 pb-3 space-y-4">
            <!-- Auth status could not be read: fail closed with a retry instead
                 of rendering the bearer-only copy or entering the app shell. -->
            <div
              v-if="auth.status === null"
              data-testid="login-status-unavailable"
              class="space-y-3"
            >
              <p class="text-base text-muted-foreground">{{ t('login.statusUnavailable') }}</p>
              <Button class="w-full" :loading="statusLoading" @click="retryStatus">
                <template #icon><RefreshCw :size="14" :stroke-width="1.75" /></template>
                {{ t('login.retryStatus') }}
              </Button>
            </div>

            <!-- 开放模式 -->
            <div v-else-if="openDeployment" class="space-y-4">
            <p class="text-base text-muted-foreground">{{ t('login.openHint') }}</p>
            <GlassActionButton
              size="lg"
              class="w-full justify-center"
              :label="t('login.openEnter')"
              :action="prepareOpenMode"
              :sweep="openModeSweep"
            />
          </div>

          <!-- API_TOKEN 专用部署 -->
          <div v-else-if="bearerOnly" class="space-y-3">
            <p class="text-base text-muted-foreground">{{ t('login.bearerOnly') }}</p>
            <div>
              <p class="text-xs text-muted-foreground mb-1.5">{{ t('login.bearerOnlyCli') }}</p>
              <p class="text-xs text-muted-foreground font-mono break-all bg-background/60 border border-border/70 rounded-md px-3 py-2">
                Authorization: Bearer &lt;API_TOKEN&gt;
              </p>
            </div>
          </div>

          <!-- 集群列举失败：原地重试 -->
          <div v-else-if="auth.clustersError" class="space-y-3">
            <p class="flex items-start gap-1.5 text-base text-error" role="alert">
              <CircleAlert :size="15" :stroke-width="1.75" class="mt-0.5 shrink-0" aria-hidden="true" />
              <span>{{ auth.clustersError }}</span>
            </p>
            <p class="text-xs text-muted-foreground">{{ t('login.clustersUnavailableHint') }}</p>
            <Button class="w-full" :loading="auth.busy" @click="onRetryClusters">
              <template #icon><RefreshCw :size="14" :stroke-width="1.75" /></template>
              {{ t('login.retryClusters') }}
            </Button>
            <button
              type="button"
              class="inline-flex items-center min-h-6 text-xs text-muted-foreground hover:text-foreground rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              :disabled="auth.busy"
              @click="relogin"
            >
              {{ t('login.relogin') }}
            </button>
          </div>

          <!-- Authenticated, but the account can reach zero Kubernetes clusters.
               No session kubeconfig exists, so entering the app would leave every
               page 409. Offer re-login instead of walking in. -->
          <div
            v-else-if="noClusters"
            data-testid="login-no-clusters"
            class="space-y-3"
          >
            <p class="text-base text-muted-foreground">{{ t('login.noClusters') }}</p>
            <p class="text-xs text-muted-foreground">{{ t('login.noClustersHint') }}</p>
            <button
              type="button"
              class="inline-flex items-center min-h-6 text-xs text-muted-foreground hover:text-foreground rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              :disabled="auth.busy"
              @click="relogin"
            >
              {{ t('login.relogin') }}
            </button>
          </div>

            <!-- 登录表单 -->
            <template v-else-if="showForm">
              <div
                v-if="providers.length > 1"
                role="group"
                :aria-label="t('login.chooseMethod')"
                class="grid gap-1 rounded-md border border-border p-1"
                :style="{ gridTemplateColumns: `repeat(${providers.length}, minmax(0, 1fr))` }"
              >
              <button
                v-for="p in providers"
                :key="p.id"
                type="button"
                :data-provider="p.id"
                :data-coming-soon="isComingSoon(p.id) ? 'true' : undefined"
                :aria-pressed="isComingSoon(p.id) ? false : activeProviderId === p.id"
                :disabled="isComingSoon(p.id)"
                :title="isComingSoon(p.id) ? t('login.providerComingSoonHint') : undefined"
                :class="[
                  'min-h-9 px-2 rounded-sm text-xs font-medium transition-colors ease-app',
                  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                  isComingSoon(p.id)
                    ? 'flex flex-col items-center justify-center gap-px py-1 text-muted-foreground cursor-not-allowed'
                    : [
                        'truncate',
                        activeProviderId === p.id
                          ? 'bg-foreground text-background ring-1 ring-foreground/20 dark:bg-accent dark:text-accent-foreground dark:ring-foreground/35'
                          : 'text-muted-foreground hover:text-foreground hover:bg-foreground/[0.05]',
                      ],
                ]"
                @click="chooseProvider(p.id)"
              >
                <span :class="['max-w-full truncate', isComingSoon(p.id) ? 'line-through decoration-1' : '']">
                  {{ providerTabLabel(p) }}
                </span>
                <span v-if="isComingSoon(p.id)" class="max-w-full truncate">
                  {{ t('login.providerComingSoon') }}
                </span>
              </button>
            </div>

            <PreflightPanel
              v-if="activeProviderId"
              :key="activeProviderId"
              :provider="activeProviderId"
              :params="preflightParams"
              :note="preflightNote"
              class="mb-4"
            />

            <form id="login-form" class="space-y-4" @submit.prevent="submitAuth">
              <CredentialsFields
                v-if="activeProviderId === 'credentials'"
                v-model:mode="credMode"
                v-model:use-basic="useBasic"
                v-model:insecure="fieldValues.insecure"
                v-model:server="fieldValues.server"
                v-model:token="fieldValues.bearer_token"
                v-model:cluster-user="fieldValues.cluster_user"
                v-model:cluster-password="fieldValues.cluster_password"
                v-model:kubeconfig="fieldValues.kubeconfig"
                :busy="auth.busy"
              />

              <!-- 其它登录方式的主字段 -->
              <template v-else>
                <LoginField
                  v-for="f in fieldsBeforeUsername"
                  :key="f.name"
                  :field="f"
                  v-model="fieldValues[f.name]"
                  :disabled="auth.busy"
                />
                <div v-if="usesUsername" class="space-y-1.5">
                  <label class="text-base font-medium block" for="login-user">{{ t('login.username') }}</label>
                  <Input id="login-user" v-model="username" variant="glass" type="text" autocomplete="username" :placeholder="t('login.usernamePlaceholder')" :disabled="auth.busy" required />
                </div>
                <LoginField
                  v-for="f in fieldsAfterUsername"
                  :key="f.name"
                  :field="f"
                  v-model="fieldValues[f.name]"
                  :disabled="auth.busy"
                />
              </template>

              <!-- MFA 验证码：平时收起 -->
              <template v-if="otpField">
                <div v-if="showOtp" class="space-y-1.5">
                  <label class="text-base font-medium block" for="login-otp">{{ t('login.mfaLabel') }}</label>
                  <Input
                    id="login-otp"
                    v-model="fieldValues[otpField.name]"
                    variant="glass"
                    type="text"
                    inputmode="numeric"
                    autocomplete="one-time-code"
                    pattern="[0-9]*"
                    maxlength="9"
                    :placeholder="t('login.mfaPlaceholder')"
                    :disabled="auth.busy"
                    :required="auth.errorCode === 'mfa_required' || auth.errorCode === 'bad_otp'"
                  />
                  <p v-if="auth.errorCode === 'mfa_required'" class="text-xs text-muted-foreground">{{ t('login.mfaHint') }}</p>
                </div>
                <button
                  v-else
                  type="button"
                  data-toggle-mfa
                  class="inline-flex items-center min-h-6 text-xs text-muted-foreground hover:text-foreground rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  :disabled="auth.busy"
                  @click="toggleOtp"
                >
                  {{ t('login.mfaLink') }}
                </button>
              </template>

              <!-- 高级设置：默认折叠；展开后短字段两列排，减少滚动距离 -->
              <div v-if="advancedFields.length" class="pt-1">
                <button
                  type="button"
                  data-toggle-advanced
                  :aria-expanded="showAdvanced"
                  class="inline-flex items-center gap-1 min-h-6 text-xs text-muted-foreground hover:text-foreground rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  @click="showAdvanced = !showAdvanced"
                >
                  <ChevronDown :size="13" :stroke-width="1.75" aria-hidden="true" :class="showAdvanced ? 'rotate-180 transition-transform' : 'transition-transform'" />
                  {{ t('login.advancedSettings') }}
                </button>
                <div v-if="showAdvanced" class="mt-3 space-y-3">
                  <div class="grid grid-cols-2 gap-3">
                    <LoginField
                      v-for="f in advancedShortFields"
                      :key="f.name"
                      :field="f"
                      v-model="fieldValues[f.name]"
                      :disabled="auth.busy"
                      small
                    />
                  </div>
                  <LoginField
                    v-for="f in advancedWideFields"
                    :key="f.name"
                    :field="f"
                    v-model="fieldValues[f.name]"
                    :disabled="auth.busy"
                    small
                  />
                </div>
              </div>
            </form>
            </template>

          <!-- 多集群选择 -->
          <form v-else id="login-pick-form" class="space-y-4" @submit.prevent="submitPick">
            <i18n-t keypath="login.verifiedAs" tag="div" class="rounded-md border border-border/70 bg-background/50 px-3 py-2 text-xs text-muted-foreground">
              <template #user>
                <span class="font-mono">{{ auth.status?.session?.username ?? auth.status?.provider?.id ?? 'plugin' }}</span>
              </template>
            </i18n-t>
            <div class="space-y-1.5">
              <label class="text-base font-medium block" for="login-cluster">
                {{ t('login.clusterLabel') }}
                <span class="text-xs font-normal text-muted-foreground ml-1">{{ t('login.clusterCount', { count: availableClusters.length }) }}</span>
              </label>
              <AppSelect id="login-cluster" v-model="cluster" :options="availableClusters.map((c) => ({ value: c, label: c }))" :disabled="auth.busy" :placeholder="t('login.clusterPlaceholder')" :leading-icon="Server" class="w-full" />
            </div>
          </form>
          </div>

          <!-- 底部固定：错误提示与主按钮永远在视口内 -->
          <div v-if="showForm" class="shrink-0 pt-3 border-t border-foreground/10 space-y-3">
            <p v-if="auth.error" class="flex items-start gap-1.5 text-base text-error" role="alert">
              <CircleAlert :size="15" :stroke-width="1.75" class="mt-0.5 shrink-0" aria-hidden="true" />
              <span>{{ auth.error }}</span>
            </p>
            <Button type="submit" form="login-form" class="w-full" :loading="auth.busy">
              <template #icon><LogIn :size="14" :stroke-width="1.75" /></template>
              {{ auth.busy ? t('login.submitting') : t('login.submit') }}
            </Button>
          </div>
          <div v-else-if="!openDeployment && auth.status !== null && !bearerOnly && !auth.clustersError && !noClusters" class="shrink-0 pt-4 space-y-2">
            <p v-if="auth.error" class="flex items-start gap-1.5 text-base text-error" role="alert">
              <CircleAlert :size="15" :stroke-width="1.75" class="mt-0.5 shrink-0" aria-hidden="true" />
              <span>{{ auth.error }}</span>
            </p>
            <Button type="submit" form="login-pick-form" class="w-full" :loading="auth.busy" :disabled="!cluster">
              <template #icon><LogIn :size="14" :stroke-width="1.75" /></template>
              {{ auth.busy ? t('login.connecting') : t('login.connect') }}
            </Button>
            <button type="button" class="inline-flex items-center min-h-6 text-xs text-muted-foreground hover:text-foreground rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" :disabled="auth.busy" @click="relogin">
              {{ t('login.relogin') }}
            </button>
          </div>
        </CardContent>
      </component>
    </div>

    <div class="relative z-10 mt-5 flex items-center gap-2">
      <ThemeToggle />
      <LocaleSwitcher />
    </div>
  </div>
</template>
