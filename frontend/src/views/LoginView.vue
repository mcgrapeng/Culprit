<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { KeyRound, LogIn, Loader2, RefreshCw, Server } from '@lucide/vue'
import { GlassActionButton, GlassBadge, GlassCard } from '@thegw/liquidglass-vue'
import { useReducedMotion } from 'motion-v'
import GlassAmbient from '@/components/common/GlassAmbient.vue'
import { culpritGlassOptics } from '@/lib/glassOptics'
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
const fields = computed<ProviderField[]>(() => auth.status?.provider?.fields ?? [])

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
  const r = await auth.login(username.value.trim(), payload)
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
    <div class="login-card-in relative z-10 w-full max-w-sm">
    <component
      :is="glassLive ? GlassCard : 'div'"
      v-bind="glassLive ? { live: true, blur: 4, tint: 0.48, optics: culpritGlassOptics } : {}"
      class="login-glass-card w-full rounded-[24px]"
    >
      <CardContent class="p-8">
        <div class="text-center mb-6">
          <div
            class="inline-flex h-12 w-12 rounded-card items-center justify-center mb-3 text-foreground"
            aria-hidden="true"
          >
            <LogoMark :size="36" />
          </div>
          <!--
            字标，和顶栏同一个字标：同一张脸（DM Serif Display）、同一个字距
            （-0.008em）。副标题「集群驾驶舱」是界面文案，用正文字体 —— 它要
            和下面的输入框、按钮读作同一层，不是品牌。
          -->
          <h1 class="font-wordmark text-2xl tracking-[-0.008em]">Culprit</h1>
          <p class="text-base text-muted-foreground mt-1">{{ t('nav.tagline') }}</p>
          <p
            v-if="auth.status?.session?.username"
            class="mt-2 text-xs text-muted-foreground font-mono break-all"
          >
            {{ auth.status.session.username }}
          </p>
        </div>

        <!-- Open deployment: nothing to log in with, and the app lets the
             reader straight in. -->
        <div v-if="openDeployment" class="space-y-3">
          <!--
            引导在**上面**：一个刚打开产品的人看到的第一样东西就该是答案，
            而答案不是那个按钮 —— 按钮是「现在按哪个」，答案是「我到底该
            做什么、为什么」。
          -->
          <LoginGuide :provider-id="null" :auth-required="false" />
          <p class="text-base text-muted-foreground">{{ t('login.openHint') }}</p>
          <GlassActionButton
            size="lg"
            class="w-full justify-center"
            :label="t('login.openEnter')"
            :action="prepareOpenMode"
            :sweep="openModeSweep"
          />
        </div>

        <!-- Auth status could not be read: fail closed with a retry instead
             of rendering the bearer-only copy or entering the app shell. -->
        <div
          v-else-if="auth.status === null"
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
            class="text-xs text-muted-foreground hover:text-foreground"
            :disabled="auth.busy"
            @click="relogin"
          >
            {{ t('login.relogin') }}
          </button>
        </div>

        <!-- Step 1: plugin auth. Empty `fields` means the server accepts an
             API_TOKEN but has no login plugin — nothing to type here. -->
        <div v-else-if="availableClusters.length === 0 && fields.length === 0" class="space-y-3">
          <!--
            引导在这里也要出现：bearer-only 的读者同样是第一次来，而他们的
            处境不同（不是「怎么填」，是「为什么没有表单」）—— 引导的第一段
            说的正是「这台部署要求登录，但没有可用的登录插件」。
          -->
          <LoginGuide :provider-id="null" :auth-required="true" />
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
          <p class="text-sm text-muted-foreground">{{ t('login.bearerOnlyFix') }}</p>
          <div>
            <p class="text-sm text-muted-foreground mb-1.5">{{ t('login.bearerOnlyCli') }}</p>
            <p class="text-xs text-muted-foreground font-mono break-all bg-muted/40 border border-border rounded-md px-3 py-2">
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
          <p class="text-base text-error" role="alert">{{ auth.clustersError }}</p>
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

        <form
          v-else-if="availableClusters.length === 0"
          class="space-y-3"
          @submit.prevent="submitAuth"
        >
          <!--
            引导在**表单上面**：它回答的是「这两个框该填什么」，而那个答案
            必须在读者看到那两个框**之前**就在那里 —— 填完再去读说明的人，
            已经把一个空表单发了出去。
          -->
          <LoginGuide
            :provider-id="auth.status?.provider?.id ?? null"
            :auth-required="true"
          />
          <div>
            <label class="text-base font-medium mb-1.5 block" for="login-user">
              {{ t('login.username') }}
            </label>
            <Input
              id="login-user"
              v-model="username"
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
          <div v-for="f in fields" :key="f.name">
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
              <p v-if="fieldHint(f)" class="text-xs text-muted-foreground mt-1">
                {{ fieldHint(f) }}
              </p>
            </template>

            <template v-else>
              <label class="text-base font-medium mb-1.5 block" :for="`login-${f.name}`">
                {{ fieldLabel(f) }}
                <span
                  v-if="!f.required"
                  class="text-xs font-normal text-muted-foreground ml-1"
                >{{ t('login.optional') }}</span>
              </label>
              <p v-if="fieldHint(f)" class="text-xs text-muted-foreground mb-1.5">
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

          <p v-if="auth.error" class="text-base text-error" role="alert">
            {{ auth.error }}
          </p>
          <Button type="submit" class="w-full" :loading="auth.busy">
            <template #icon>
              <LogIn :size="14" :stroke-width="1.75" />
            </template>
            {{ auth.busy ? t('login.submitting') : t('login.submit') }}
          </Button>
        </form>

        <!-- Step 2: pick a kube cluster -->
        <form
          v-else-if="availableClusters.length > 0"
          class="space-y-3"
          @submit.prevent="submitPick"
        >
          <i18n-t
            keypath="login.verifiedAs"
            tag="div"
            class="rounded-md border border-border bg-muted/40 px-3 py-2 text-xs text-muted-foreground"
          >
            <template #user>
              <span class="font-mono">{{ auth.status?.session?.username ?? auth.status?.provider?.id ?? 'plugin' }}</span>
            </template>
          </i18n-t>
          <div>
            <label class="text-base font-medium mb-1.5 block" for="login-cluster">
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
          <p v-if="auth.error" class="text-base text-error" role="alert">
            {{ auth.error }}
          </p>
          <Button type="submit" class="w-full" :loading="auth.busy" :disabled="!cluster">
            <template #icon>
              <LogIn :size="14" :stroke-width="1.75" />
            </template>
            {{ auth.busy ? t('login.connecting') : t('login.connect') }}
          </Button>
          <button
            type="button"
            class="text-xs text-muted-foreground hover:text-foreground"
            :disabled="auth.busy"
            @click="relogin"
          >
            {{ t('login.relogin') }}
          </button>
        </form>
      </CardContent>
    </component>
    <!--
      登录模式徽标。

      ## 只在**需要鉴权**时出现

      它原来两种模式都挂：开放模式挂「开放」，鉴权模式挂「鉴权」。两个问题：

      1. **「开放」会被读成「对外开放端口」。** 在 K8s 与安全的语境里，
         「开放」的第一联想是「对外暴露了」—— 而它真正说的是「本部署不要求
         登录」。一个安全相关的误解，代价太大。
      2. **开放模式下它是重复信息。** 卡片里已经写着「此部署未启用登录，无需
         凭据即可进入」，而卡片正上方挂着一枚「开放」—— 同一个事实说了两
         遍，而第一眼看到的是那个孤零零的词。

      所以它只在**需要鉴权**时出现。那才是读者需要知道的状态（这台部署要
      凭据），而且措辞要能自己站住：「需要登录」而不是「鉴权」—— 后者是
      术语，前者是读者要回答的那个问题。

      位置不变（卡片右上角），它于是只承担一件事：**这台部署需要凭据**。
    -->
    <GlassBadge
      v-if="!openDeployment"
      :text="t('login.modeAuth')"
      class="login-mode-badge absolute -right-2 -top-2.5 z-20 login-mode-badge--auth"
      dot-color="hsl(var(--info-foreground))"
    />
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
    <div class="mt-6 flex items-center gap-2">
      <ThemeToggle />
      <LocaleSwitcher />
    </div>
  </div>
</template>

<style scoped>
/*
 * The status badge is a label, not a ticker. GlassBadge animates its text as
 * a marquee inside a canvas; on English ("Sign-in required") that starts
 * off-screen and a screenshot catches it clipped as "gn-in required". Keep
 * the static fallback copy (single copy, no mask/marquee via main.css) and
 * drop the canvas draw; also keep the badge's own tint, which the library
 * clears once the canvas is "ready".
 */
.login-mode-badge :deep(canvas) {
  display: none !important;
}
.login-mode-badge[data-glass-ready] :deep([data-glass-fallback]) {
  visibility: visible !important;
}
.login-mode-badge--auth[data-glass-ready] {
  background-color: hsl(var(--info)) !important;
}
</style>
