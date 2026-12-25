<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import { Input } from '@/components/ui/input'

defineProps<{ busy: boolean }>()

const mode = defineModel<'kubeconfig' | 'server'>('mode', { required: true })
const useBasic = defineModel<boolean>('useBasic', { required: true })
const insecure = defineModel<string>('insecure')
const server = defineModel<string>('server')
const token = defineModel<string>('token')
const clusterUser = defineModel<string>('clusterUser')
const clusterPassword = defineModel<string>('clusterPassword')
const kubeconfig = defineModel<string>('kubeconfig')

const { t } = useI18n()
</script>

<template>
  <div class="space-y-4">
    <div class="flex gap-4 border-b border-foreground/10">
      <button
        type="button"
        data-cred-mode="kubeconfig"
        :aria-pressed="mode === 'kubeconfig'"
        :class="[
          'pb-2 -mb-px border-b-2 text-base font-medium transition-colors ease-app min-h-9',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
          mode === 'kubeconfig' ? 'border-foreground text-foreground' : 'border-transparent text-muted-foreground hover:text-foreground',
        ]"
        @click="mode = 'kubeconfig'"
      >
        {{ t('login.credMode.kubeconfig') }}
      </button>
      <button
        type="button"
        data-cred-mode="server"
        :aria-pressed="mode === 'server'"
        :class="[
          'pb-2 -mb-px border-b-2 text-base font-medium transition-colors ease-app min-h-9',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
          mode === 'server' ? 'border-foreground text-foreground' : 'border-transparent text-muted-foreground hover:text-foreground',
        ]"
        @click="mode = 'server'"
      >
        {{ t('login.credMode.server') }}
      </button>
    </div>

    <div v-if="mode === 'kubeconfig'" class="space-y-1.5">
      <label class="sr-only" for="login-kubeconfig">{{ t('login.kubeconfigLabel') }}</label>
      <textarea
        id="login-kubeconfig"
        v-model="kubeconfig"
        rows="6"
        spellcheck="false"
        :placeholder="t('login.kubeconfigPlaceholder')"
        class="flex w-full rounded-md border border-input bg-background px-3 py-2.5 font-mono text-xs leading-relaxed ring-offset-background placeholder:text-muted-foreground placeholder:font-sans placeholder:text-base focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
        :disabled="busy"
      />
    </div>

    <template v-else>
      <div class="space-y-1.5">
        <label class="text-base font-medium block" for="login-server">{{ t('login.serverLabel') }}</label>
        <!-- 独立的 name + off：浏览器密码管理器把保存的用户名/密码填到相邻文本框是本页
             反复出现的误填（地址框里出现用户名）。密码框还额外用 new-password 抑制回填。 -->
        <Input id="login-server" name="k8s_api_server" v-model="server" variant="glass" type="text" autocomplete="off" :placeholder="t('login.serverPlaceholder')" :disabled="busy" />
      </div>
      <div v-if="!useBasic" class="space-y-1.5">
        <label class="text-base font-medium block" for="login-bearer_token">{{ t('login.tokenLabel') }}</label>
        <Input id="login-bearer_token" name="k8s_bearer_token" v-model="token" variant="glass" type="password" autocomplete="new-password" :placeholder="t('login.bearerTokenPlaceholder')" :disabled="busy" />
      </div>
      <template v-else>
        <div class="space-y-1.5">
          <label class="text-base font-medium block" for="login-cluster_user">{{ t('login.basicUserLabel') }}</label>
          <Input id="login-cluster_user" name="k8s_cluster_user" v-model="clusterUser" variant="glass" type="text" autocomplete="off" :placeholder="t('login.basicUserPlaceholder')" :disabled="busy" />
        </div>
        <div class="space-y-1.5">
          <label class="text-base font-medium block" for="login-cluster_password">{{ t('login.basicPasswordLabel') }}</label>
          <Input id="login-cluster_password" name="k8s_cluster_password" v-model="clusterPassword" variant="glass" type="password" autocomplete="new-password" :placeholder="t('login.basicPasswordPlaceholder')" :disabled="busy" />
        </div>
      </template>
      <div class="flex flex-wrap items-center justify-between gap-2">
        <button
          type="button"
          data-toggle-basic
          class="inline-flex items-center min-h-6 text-xs text-muted-foreground hover:text-foreground rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          :disabled="busy"
          @click="useBasic = !useBasic"
        >
          {{ useBasic ? t('login.useTokenAuth') : t('login.useBasicAuth') }}
        </button>
        <label class="inline-flex items-center gap-2 min-h-6 text-xs text-muted-foreground cursor-pointer" for="login-insecure">
          <input id="login-insecure" v-model="insecure" type="checkbox" true-value="true" false-value="" class="h-3.5 w-3.5 rounded-sm border-input accent-foreground" :disabled="busy">
          <span>{{ t('login.tlsInsecureLabel') }}</span>
        </label>
      </div>
    </template>
  </div>
</template>
