<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { CircleAlert, KeyRound, LogIn, RefreshCw, Server } from '@lucide/vue'
import { GlassActionButton, GlassBadge, GlassCard } from '@thegw/liquidglass-vue'
import { useReducedMotion } from 'motion-v'
import GlassAmbient from '@/components/common/GlassAmbient.vue'
import { loginGlassOptics } from '@/lib/glassOptics'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { CardContent } from '@/components/ui/card'
import InteractiveGridPattern from '@/components/ui/interactive-grid-pattern/InteractiveGridPattern.vue'
import AppSelect from '@/components/ui/AppSelect.vue'
import LogoMark from '@/components/common/LogoMark.vue'
import ThemeToggle from '@/components/common/ThemeToggle.vue'
import LocaleSwitcher from '@/i18n/LocaleSwitcher.vue'
import LoginGuide from '@/components/auth/LoginGuide.vue'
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
// One reactive bag per field, named by f.name — empty string default so the
// final payload `fields` is always shaped exactly like the provider wants.
const fieldValues = reactive<Record<string, string>>({})
const cluster = ref('')
// True after a successful login that found zero Kubernetes clusters: there
// is no session kubeconfig, so entering the app would 409 on every page.
const noClusters = ref(false)
const statusLoading = ref(false)

const availableClusters = computed(() => auth.pendingClusters)

/**
 * 这台部署提供的登录方式。
 *
 * 多种并存时，登录页第一步先让读者选一种（Teleport / JumpServer / 集群原生
 * 凭据），再给那一种的表单 —— 而不是把某一种的字段硬塞给所有人。
 */
const providers = computed(() => {
  const list = auth.status?.providers ?? []
  if (list.length) return list
  return auth.status?.provider ? [auth.status.provider] : []
})

/** 读者在第一步选中的方式 id（未选时为 null）。 */
const chosenProvider = ref<string | null>(null)

/** 当前要显示表单的那一种：选过就是它；只有一种时不必选。 */
const activeProvider = computed(() => {
  if (chosenProvider.value) {
    return providers.value.find((p) => p.id === chosenProvider.value) ?? null
  }
  return providers.value.length === 1 ? providers.value[0] : null
})

/** 多种方式并存且还没选 —— 该显示选择那一步。 */
const needsProviderChoice = computed(
  () => providers.value.length > 1 && activeProvider.value === null,
)

const fields = computed<ProviderField[]>(() => activeProvider.value?.fields ?? [])

/** 某种登录方式的一句话说明（`login.providerHint.<id>`，没有就空）。 */
function providerHint(id: string): string {
  const key = `login.providerHint.${id}`
  return te(key) ? t(key) : ''
}

function chooseProvider(id: string) {
  chosenProvider.value = id
  for (const f of providers.value.find((p) => p.id === id)?.fields ?? []) {
    fieldValues[f.name] = ''
  }
}

/** 回到第一步重新选方式。 */
function backToMethods() {
  chosenProvider.value = null
  for (const key of Object.keys(fieldValues)) fieldValues[key] = ''
}

/**
 * Open deployment (no auth plugin, nothing required): anyone may enter.
 * The bearer-only copy below belongs to token deployments and would lie
 * here, so offer the way in instead of a dead-end card.
 */
const openDeployment = computed(
  () => auth.status?.auth_required === false
    && availableClusters.value.length === 0
    && fields.value.length === 0,
)

/**
 * 右栏的三种形态：要登录但没有可用插件（bearer only）/ 有插件（表单）/
 * 开放模式。与模板里那串 `v-else-if` 一一对应；集群列举失败与选集群是另外
 * 两支，靠 `auth.clustersError` 与 `availableClusters.length` 判。
 */
const bearerOnly = computed(
  () => !openDeployment.value
    && auth.status !== null
    && !needsProviderChoice.value
    && !auth.clustersError
    && availableClusters.value.length === 0
    && fields.value.length === 0,
)
const showForm = computed(
  () => !openDeployment.value
    && auth.status !== null
    && !auth.clustersError
    && availableClusters.value.length === 0
    && fields.value.length > 0,
)

/**
 * 左侧引导的入参。
 *
 * 引导说的是两件事：这台部署要不要登录、卡住了找谁 —— 它们在每个状态下都
 * 成立，所以引导常驻左栏。变的只有两样：开放模式不需要登录（`authRequired`
 * false），而它也没有 provider；其余状态都要登录，provider 有就带上。
 */
const guideProviderId = computed(() =>
  openDeployment.value ? null : (activeProvider.value?.id ?? null),
)
const guideAuthRequired = computed(() => !openDeployment.value)

/**
 * The label of a provider field.
 *
 * The backend sends one (the auth plugin's own wording — the built-in
 * plugins wrote it in Chinese, so an English login screen showed
 * 「MFA 一次性码」). The field NAME is the stable machine-readable part,
 * so the frontend owns the wording: its own translation when it has one,
 * the backend's otherwise — which keeps third-party plugins working.
 */
function fieldLabel(f: ProviderField): string {
  const key = `login.field.${f.name}`
  return te(key) ? t(key) : f.label
}

/** Same rule as the label: the frontend owns the wording when it has one. */
function fieldHint(f: ProviderField): string {
  const key = `login.fieldHint.${f.name}`
  if (te(key)) return t(key)
  return f.hint ?? ''
}

function inputTypeFor(f: ProviderField): string {
  if (f.type === 'password') return 'password'
  // 'otp' and 'text' both render as <input type="text">; the difference is
  // picked up by inputmode/autocomplete attrs below.
  return 'text'
}

function autoCompleteFor(f: ProviderField): string {
  if (f.type === 'password') return 'current-password'
  if (f.type === 'otp') return 'one-time-code'
  return 'off'
}

function clearForm() {
  username.value = ''
  for (const f of fields.value) fieldValues[f.name] = ''
  cluster.value = ''
  noClusters.value = false
}

/**
 * 登录之后进入应用。
 *
 * **范围要先载入，再跳转。** 顺序反了的话，读者看到的是一屏空：顶栏的
 * 集群选择器是空的，Pod 数是 0 —— 而 0 是关于集群的一句**假事实**
 * （集群里明明有 Pod）。这正是「登出后再登录，集群信息丢失」那件事的
 * 同一形状：范围没被重新载入，而页面已经跳过去了。
 */
async function redirectAfterLogin() {
  // `next` is attacker-controlled (it comes from the URL). Only a same-origin
  // absolute path is allowed: a protocol-relative "//evil.com" survives
  // vue-router's resolver and pushState sends the browser to that origin,
  // right after a real, successful login, which makes for convincing phishing.
  // The lookahead also rejects backslashes because the WHATWG URL parser
  // treats "\" as "/" in a path — "/\evil.com" resolves cross-origin too.
  // It fails closed either way (pushState throws), but there is no reason to
  // lean on the throw.
  const raw = route.query.next
  const next = typeof raw === 'string' && /^\/(?![/\\])/.test(raw) ? raw : '/dashboard'
  await auth.loadScope()
  await router.replace(next)
}

/**
 * 重新登录：先把上一个会话**彻底**撤掉，再让读者重新填凭据。
 *
 * `await` 是必须的：登出请求还在路上的时候，读者填完凭据点了登录，
 * 新 cookie 先落地，然后迟到的登出响应把它删掉 —— 登录「成功」了，
 * 下一个请求却是 401。
 */
async function relogin() {
  await auth.logout()
  clearForm()
}

/**
 * 开放模式：没有凭据可填，直接进去。
 *
 * 范围照样要载入 —— 开放模式的归属是 'open'，而范围是**这个浏览器**的
 * 那一份。跳过去之前先把它拉下来，读者进去就能看到集群，而不是一个空的
 * 下拉框。
 */
/** The action half of the open-mode CTA; the route change runs inside the sweep. */
async function prepareOpenMode() {
  await auth.loadScope()
}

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

const openModeSweep = {
  from: 'center' as const,
  change: () => router.push('/dashboard'),
}

async function submitAuth() {
  if (!username.value.trim() || auth.busy) return
  // Snapshot only the fields the provider asked for — empty strings are
  // intentional so optional fields like `otp` arrive as `""`, not undefined.
  // A textarea is the exception: its content is a document (a kubeconfig), and
  // trimming it would rewrite what the user pasted.
  const payload: Record<string, string> = {}
  for (const f of fields.value) {
    const raw = fieldValues[f.name] ?? ''
    payload[f.name] = f.type === 'textarea' ? raw : raw.trim()
  }
  noClusters.value = false
  const r = await auth.login(username.value.trim(), payload, activeProvider.value?.id ?? null)
  if (!r) return
  if (r.clusters_error) {
    // We do not know what this account can reach. Continuing would land the
    // user on the server's own kubeconfig — the admin cluster — while they
    // believe they are looking at their own. Stay here and let them retry.
    return
  }
  if (r.kube_clusters.length === 0) {
    // No kubeconfig was written for this session, so every data route would
    // answer 409. Show an explicit empty state instead of walking in.
    clearForm()
    noClusters.value = true
    return
  }
  if (r.kube_clusters.length === 1) {
    const ok = await auth.chooseCluster(r.kube_clusters[0])
    if (ok) {
      clearForm()
      await redirectAfterLogin()
    }
  } else {
    // Multiple clusters: render the picker with the saved choice preselected.
    preselectCluster()
  }
}

async function submitPick() {
  if (!cluster.value || auth.busy) return
  const ok = await auth.chooseCluster(cluster.value.trim())
  if (ok) {
    clearForm()
    await redirectAfterLogin()
  }
}

/** Re-query the cluster list after a failed enumeration. On success fall
 *  through to the normal post-login handling. */
async function onRetryClusters() {
  const ok = await auth.retryClusters()
  if (!ok) return
  if (availableClusters.value.length === 0) {
    clearForm()
    noClusters.value = true
    return
  }
  if (availableClusters.value.length === 1) {
    const picked = await auth.chooseCluster(availableClusters.value[0])
    if (picked) {
      clearForm()
      await redirectAfterLogin()
    }
  } else {
    preselectCluster()
  }
}
</script>

<template>
  <div class="relative min-h-dvh flex flex-col items-center justify-center px-4 py-8 overflow-hidden">
    <div class="login-backdrop pointer-events-none absolute inset-0" aria-hidden="true" />
    <GlassAmbient variant="login" />
    <InteractiveGridPattern class="z-0" :squares="[24, 16]" />
    <div class="login-card-in relative z-10 w-full max-w-[680px]">
      <component
        :is="glassLive ? GlassCard : 'div'"
        v-bind="glassLive ? { live: true, blur: 14, tint: 0.82, optics: loginGlassOptics } : {}"
        class="login-glass-card w-full rounded-[20px]"
      >
        <CardContent class="p-0">
          <!--
            两栏：左边是品牌与引导（这台部署是什么、去哪看说明），右边是唯一的
            动作区（表单、开放模式的入口、重试）。

            原来是一栏 384px 的窄卡，品牌、引导、三个字段和按钮叠在一起，整张卡
            707px 高 —— 比一屏的七成还高。两栏之后左栏的话不再把表单往下推。
            窄屏（<md）退回单栏，顺序不变：品牌 → 引导 → 表单。
          -->
          <div class="grid md:grid-cols-[300px_minmax(0,1fr)]">
            <aside class="flex flex-col items-start gap-4 p-6">
              <div class="flex items-center gap-3">
                <span
                  class="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-card border border-foreground/10 bg-foreground/[0.05]"
                  aria-hidden="true"
                >
                  <LogoMark :size="24" />
                </span>
                <div class="min-w-0">
                  <!--
                    字标，和顶栏同一个字标：同一张脸（DM Serif Display）、同一个
                    字距（-0.008em）。副标题「集群驾驶舱」是界面文案，用正文字体
                    —— 它要和下面的输入框、按钮读作同一层，不是品牌。
                  -->
                  <h1 class="font-wordmark text-2xl leading-none tracking-[-0.008em]">Culprit</h1>
                  <p class="text-xs text-muted-foreground mt-1.5">{{ t('nav.tagline') }}</p>
                </div>
              </div>

              <p
                v-if="auth.status?.session?.username"
                class="text-xs text-muted-foreground font-mono break-all"
              >
                {{ auth.status.session.username }}
              </p>

              <!--
                登录模式徽标：只在**需要鉴权**时出现。

                它只说一件事 —— 这台部署要凭据。开放模式下不挂：卡片里左边的
                引导已经说了「不需要登录」，徽标是同一个事实说两遍。措辞是
                「需要登录」而不是「鉴权」：后者是术语，前者是读者要回答的那个
                问题。
              -->
              <GlassBadge
                v-if="!openDeployment"
                :text="t('login.modeAuth')"
                class="login-mode-badge login-mode-badge--auth"
                dot-color="hsl(var(--info-foreground))"
              />

              <!--
                引导在**动作之前**：它回答「这一框填什么 / 填不了找谁」，而那个
                答案必须在读者看到表单**之前**就在那里。
              -->
              <!--
                `mt-auto`：引导落在左栏底部。左栏通常比右栏的表单矮，顶对齐会在
                左下角留出一块没有理由的空白；贴底之后，左栏的最后一笔（「看全部
                登录方式」）与右栏的最后一笔（提交按钮）大致齐平。
              -->
              <div class="mt-auto pt-2">
                <LoginGuide
                  :provider-id="guideProviderId"
                  :auth-required="guideAuthRequired"
                />
              </div>
            </aside>

            <section class="login-action-pane flex flex-col justify-center p-6 border-t md:border-t-0 md:border-l border-foreground/10">
              <!-- Auth status could not be read: fail closed with a retry instead
                   of rendering the bearer-only copy or entering the app shell. -->
              <div
                v-if="auth.status === null"
                data-testid="login-status-unavailable"
                class="space-y-3"
              >
                <p class="text-base text-muted-foreground">{{ t('login.statusUnavailable') }}</p>
                <Button class="w-full" :loading="statusLoading" @click="retryStatus">
                  <template #icon>
                    <RefreshCw :size="14" :stroke-width="1.75" />
                  </template>
                  {{ t('login.retryStatus') }}
                </Button>
              </div>

              <!-- Open deployment: nothing to log in with, and the app lets the
                   reader straight in. -->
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

              <!-- 第一步：选登录方式（多种并存时）。 -->
              <div v-else-if="availableClusters.length === 0 && needsProviderChoice" class="space-y-3">
                <p class="text-base font-medium">{{ t('login.chooseMethod') }}</p>
                <div class="space-y-2">
                  <button
                    v-for="p in providers"
                    :key="p.id"
                    type="button"
                    class="w-full text-left rounded-md border border-border px-3 py-2.5 hover:border-foreground/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    :data-provider="p.id"
                    @click="chooseProvider(p.id)"
                  >
                    <span class="block text-base font-medium">{{ p.label }}</span>
                    <span v-if="providerHint(p.id)" class="block text-xs text-muted-foreground mt-0.5">
                      {{ providerHint(p.id) }}
                    </span>
                  </button>
                </div>
              </div>

              <!-- Step 1: plugin auth. Empty `fields` means the server accepts an
                   API_TOKEN but has no login plugin — nothing to type here. -->
              <div v-else-if="bearerOnly" class="space-y-3">
                <!--
                  三段，各说一件事。

                  原来是一整句：「此部署设置了 API_TOKEN，但没有启用浏览器登录插件
                  （AUTH_PROVIDER 为空）：脚本或 CLI 请发送 Authorization: Bearer
                  <API_TOKEN>；要允许浏览器登录，请在服务端 .env 设置
                  AUTH_PROVIDER=token 并重启。」

                  一句话里挤了三件事（部署现状 / CLI 怎么调 / 怎么改配置），而读者
                  此刻只问一个：**我为什么在这儿登录不了？** 答案在第一句 —— 后面
                  两句是给两种不同的人看的（要调 API 的人 / 要改部署的人），混在
                  一句话里就把那一句淹了。

                  拆开之后：
                    - 第一句：为什么不能登录（处境）
                    - 第二句：怎么改（管理员要做的）
                    - 第三段 + 代码块：怎么调（脚本 / CLI 要做的）

                  与开放模式那句（`openDeployNote`）是同一个形状：先说是什么，
                  再说怎么改。
                -->
                <p class="text-base text-muted-foreground">{{ t('login.bearerOnly') }}</p>
                <p class="text-xs text-muted-foreground">{{ t('login.bearerOnlyFix') }}</p>
                <div>
                  <p class="text-xs text-muted-foreground mb-1.5">{{ t('login.bearerOnlyCli') }}</p>
                  <p class="text-xs text-muted-foreground font-mono break-all bg-background/60 border border-border/70 rounded-md px-3 py-2">
                    Authorization: Bearer &lt;API_TOKEN&gt;
                  </p>
                </div>
              </div>

              <!-- Cluster enumeration failed. We do not know what this account can reach,
                   and proceeding would silently show the server's own kubeconfig,
                   so offer a retry instead of letting them walk in there.

                   This must come BEFORE the credential form: enumeration failure also
                   yields zero clusters, so a later branch would match first and the
                   login form would swallow it — the user would be invited to log in
                   again, which is exactly the loop that looks like a wrong password. -->
              <div v-else-if="auth.clustersError" class="space-y-3">
                <p class="flex items-start gap-1.5 text-base text-error" role="alert">
                  <CircleAlert :size="15" :stroke-width="1.75" class="mt-0.5 shrink-0" aria-hidden="true" />
                  <span>{{ auth.clustersError }}</span>
                </p>
                <p class="text-xs text-muted-foreground">{{ t('login.clustersUnavailableHint') }}</p>
                <Button
                  class="w-full"
                  :loading="auth.busy"
                  @click="onRetryClusters"
                >
                  <template #icon>
                    <RefreshCw :size="14" :stroke-width="1.75" />
                  </template>
                  {{ t('login.retryClusters') }}
                </Button>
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
                  class="inline-flex items-center min-h-6 text-xs text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background rounded-sm touch-target-y"
                  :disabled="auth.busy"
                  @click="relogin"
                >
                  {{ t('login.relogin') }}
                </button>
              </div>

              <form
                v-else-if="showForm"
                class="space-y-4"
                @submit.prevent="submitAuth"
              >
                <p v-if="providers.length > 1" class="text-base font-medium">
                  {{ activeProvider?.label }}
                </p>
                <div class="space-y-1.5">
                  <label class="text-base font-medium block" for="login-user">
                    {{ t('login.username') }}
                  </label>
                  <Input
                    id="login-user"
                    v-model="username"
                    variant="glass"
                    type="text"
                    autocomplete="username"
                    :placeholder="t('login.usernamePlaceholder')"
                    :disabled="auth.busy"
                    required
                  />
                </div>

                <!-- Dynamic fields driven by provider.fields — teleport shows
                     password + optional otp, the credentials plugin shows a
                     kubeconfig textarea plus the API-Server alternatives and a TLS
                     checkbox, the JumpServer plugin shows its own form. -->
                <div v-for="f in fields" :key="f.name" class="space-y-1.5">
                  <!-- A checkbox carries its own label; a label above it would say
                       the same thing twice. -->
                  <template v-if="f.type === 'checkbox'">
                    <label class="flex items-center gap-2 text-base" :for="`login-${f.name}`">
                      <input
                        :id="`login-${f.name}`"
                        v-model="fieldValues[f.name]"
                        type="checkbox"
                        true-value="true"
                        false-value=""
                        class="h-4 w-4 rounded-sm border-input accent-foreground"
                        :disabled="auth.busy"
                      >
                      <span>{{ fieldLabel(f) }}</span>
                      <span
                        v-if="!f.required"
                        class="text-xs font-normal text-muted-foreground"
                      >{{ t('login.optional') }}</span>
                    </label>
                    <p v-if="fieldHint(f)" class="text-xs text-muted-foreground">
                      {{ fieldHint(f) }}
                    </p>
                  </template>

                  <template v-else>
                    <label class="text-base font-medium block" :for="`login-${f.name}`">
                      {{ fieldLabel(f) }}
                      <span
                        v-if="!f.required"
                        class="text-xs font-normal text-muted-foreground ml-1"
                      >{{ t('login.optional') }}</span>
                    </label>
                    <p v-if="fieldHint(f)" class="text-xs text-muted-foreground">
                      {{ fieldHint(f) }}
                    </p>

                    <textarea
                      v-if="f.type === 'textarea'"
                      :id="`login-${f.name}`"
                      v-model="fieldValues[f.name]"
                      rows="7"
                      spellcheck="false"
                      class="flex w-full rounded-md border border-input bg-background px-3 py-2 font-mono text-xs leading-relaxed ring-offset-background placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background disabled:cursor-not-allowed disabled:opacity-50"
                      :disabled="auth.busy"
                    />

                    <div v-else :class="f.type === 'otp' ? 'relative' : ''">
                      <KeyRound
                        v-if="f.type === 'otp'"
                        :size="14"
                        :stroke-width="1.75"
                        class="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground pointer-events-none"
                        aria-hidden="true"
                      />
                      <Input
                        :id="`login-${f.name}`"
                        v-model="fieldValues[f.name]"
                        variant="glass"
                        :type="inputTypeFor(f)"
                        :inputmode="f.type === 'otp' ? 'numeric' : undefined"
                        :autocomplete="autoCompleteFor(f)"
                        :pattern="f.type === 'otp' ? '[0-9]*' : undefined"
                        :maxlength="f.type === 'otp' ? 9 : undefined"
                        :class="f.type === 'otp' ? 'pl-8' : ''"
                        :disabled="auth.busy"
                        :required="f.required"
                        :placeholder="f.type === 'otp' ? t('login.otpPlaceholder') : ''"
                      />
                    </div>
                  </template>
                </div>

                <p v-if="auth.error" class="flex items-start gap-1.5 text-base text-error" role="alert">
                  <CircleAlert :size="15" :stroke-width="1.75" class="mt-0.5 shrink-0" aria-hidden="true" />
                  <span>{{ auth.error }}</span>
                </p>
                <Button type="submit" class="w-full" :loading="auth.busy">
                  <template #icon>
                    <LogIn :size="14" :stroke-width="1.75" />
                  </template>
                  {{ auth.busy ? t('login.submitting') : t('login.submit') }}
                </Button>
                <button
                  v-if="providers.length > 1"
                  type="button"
                  data-back-to-methods
                  class="text-xs text-muted-foreground hover:text-foreground"
                  :disabled="auth.busy"
                  @click="backToMethods"
                >
                  {{ t('login.otherMethod') }}
                </button>
              </form>

              <!-- Step 2: pick a kube cluster -->
              <form
                v-else
                class="space-y-4"
                @submit.prevent="submitPick"
              >
                <i18n-t
                  keypath="login.verifiedAs"
                  tag="div"
                  class="rounded-md border border-border/70 bg-background/50 px-3 py-2 text-xs text-muted-foreground"
                >
                  <template #user>
                    <span class="font-mono">{{ auth.status?.session?.username ?? auth.status?.provider?.id ?? 'plugin' }}</span>
                  </template>
                </i18n-t>
                <div class="space-y-1.5">
                  <label class="text-base font-medium block" for="login-cluster">
                    {{ t('login.clusterLabel') }}
                    <span class="text-xs font-normal text-muted-foreground ml-1">
                      {{ t('login.clusterCount', { count: availableClusters.length }) }}
                    </span>
                  </label>
                  <AppSelect
                    id="login-cluster"
                    v-model="cluster"
                    :options="availableClusters.map((c) => ({ value: c, label: c }))"
                    :disabled="auth.busy"
                    :placeholder="t('login.clusterPlaceholder')"
                    :leading-icon="Server"
                    class="w-full"
                  />
                </div>
                <p v-if="auth.error" class="flex items-start gap-1.5 text-base text-error" role="alert">
                  <CircleAlert :size="15" :stroke-width="1.75" class="mt-0.5 shrink-0" aria-hidden="true" />
                  <span>{{ auth.error }}</span>
                </p>
                <Button type="submit" class="w-full" :loading="auth.busy" :disabled="!cluster">
                  <template #icon>
                    <LogIn :size="14" :stroke-width="1.75" />
                  </template>
                  {{ auth.busy ? t('login.connecting') : t('login.connect') }}
                </Button>
                <button
                  type="button"
                  class="inline-flex items-center min-h-6 text-xs text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background rounded-sm touch-target-y"
                  :disabled="auth.busy"
                  @click="relogin"
                >
                  {{ t('login.relogin') }}
                </button>
              </form>
            </section>
          </div>
        </CardContent>
      </component>
    </div>

    <!--
      偏好（主题 / 语言）。

      这一页现在不套应用外壳（见 App.vue 的 `isBareRoute`），而偏好原来只住在
      侧栏底部和设置页 —— 于是未登录的读者在这张页面上一个都改不了。界面语言
      跟随浏览器，所以读不懂当前语言的人恰恰是最需要切换器的那一个，而它不
      在他看得见的任何地方。

      放在卡片**下面**，不是卡片里：它们不属于登录这件事，也不该在一张窄卡里
      和凭据字段抢位置。
    -->
    <div class="relative z-10 mt-5 flex items-center gap-2">
      <ThemeToggle />
      <LocaleSwitcher />
    </div>
  </div>
</template>
