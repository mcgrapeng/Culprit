<script setup lang="ts">
/**
 * 登录前置检查面板：Teleport 表单上方的一块醒目提示。
 *
 * 用户拿到登录地址时并不知道「这台服务器要先连公司内网 / VPN 才能解析
 * Teleport 代理」，更不知道服务器有没有装 tsh。等填完密码点了登录、
 * 转半天才报一句「请检查用户名、密码」，是在浪费他的时间。
 *
 * 全部满足 → 一块安静的绿勾清单；有任何一项不满足 → 整块变成醒目的琥珀色
 * 警告，并直接给出「下一步做什么」。
 *
 * 自己拉取 `/auth/preflight`：接口失败（旧后端 / mock 测试）时静默不显示，
 * 不影响登录主流程。
 */
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { CheckCircle2, CircleAlert, RefreshCw } from '@lucide/vue'
import { authApi, type PreflightCheck } from '@/api/endpoints'

const props = defineProps<{ provider: string }>()

const { t } = useI18n()
const checks = ref<PreflightCheck[]>([])
const ready = ref(true)
const loading = ref(false)

async function load() {
  if (!props.provider) return
  loading.value = true
  try {
    const r = await authApi.preflight(props.provider)
    checks.value = r.checks ?? []
    ready.value = r.ready
  } catch {
    // 接口不可用就不打扰读者（不阻塞登录表单）
    checks.value = []
  } finally {
    loading.value = false
  }
}

onMounted(() => { void load() })
</script>

<template>
  <section
    v-if="checks.length"
    data-preflight
    :data-ready="ready ? 'true' : 'false'"
    :class="[
      'rounded-md border px-3.5 py-3 space-y-2',
      ready
        ? 'border-foreground/10 bg-foreground/[0.03]'
        : 'border-warning/50 bg-warning/10',
    ]"
  >
    <div class="flex items-start justify-between gap-2">
      <p
        :class="[
          'flex items-center gap-1.5 text-sm font-medium',
          ready ? 'text-foreground' : 'text-warning',
        ]"
      >
        <component
          :is="ready ? CheckCircle2 : CircleAlert"
          :size="15"
          :stroke-width="1.75"
          class="shrink-0"
          aria-hidden="true"
        />
        <span>{{ ready ? t('login.preflight.ready') : t('login.preflight.blocked') }}</span>
      </p>
      <button
        type="button"
        data-preflight-recheck
        class="inline-flex items-center gap-1.5 min-h-6 px-1.5 -my-0.5 rounded-sm text-xs text-muted-foreground hover:text-foreground hover:bg-foreground/[0.06] transition-colors ease-app focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        :disabled="loading"
        @click="load"
      >
        <RefreshCw :size="12" :stroke-width="1.75" :class="loading ? 'animate-spin' : ''" aria-hidden="true" />
        {{ loading ? t('login.preflight.checking') : t('login.preflight.recheck') }}
      </button>
    </div>

    <ul class="space-y-1.5">
      <li v-for="c in checks" :key="c.key" class="text-xs leading-relaxed">
        <p :class="c.ok ? 'text-muted-foreground' : 'text-foreground'">
          <span aria-hidden="true" class="font-mono mr-1">{{ c.ok ? '✓' : '✗' }}</span>
          {{ c.label }}<template v-if="!c.ok && c.detail">：{{ c.detail }}</template>
        </p>
        <p v-if="!c.ok && c.fix" class="pl-4 text-warning">{{ c.fix }}</p>
      </li>
    </ul>

    <p class="text-xs text-muted-foreground">{{ t('login.preflight.accountNote') }}</p>
  </section>
</template>
