<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { toast } from 'vue-sonner'
import { Plus, Star, Trash2, Pencil, AlertTriangle, Activity } from '@lucide/vue'
import { aiApi } from '@/api/endpoints'
import { nameCoversModel } from '@/lib/modelEndpoint'
import { useResource } from '@/composables/useResource'
import PageHeader from '@/components/common/PageHeader.vue'
import StatusChip from '@/components/common/StatusChip.vue'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import LoadingState from '@/components/common/LoadingState.vue'
import ErrorState from '@/components/common/ErrorState.vue'
import PermissionDenied from '@/components/common/PermissionDenied.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import AIProviderForm from '@/components/ai/AIProviderForm.vue'
import type { AIProviderOut, AIProviderIn } from '@/api/types'

const { t } = useI18n()

// Ponytail: 把 load() + onMounted 替换成 useResource,模板只读 `providers.length`
// → 用 computed 派生,避免每次 reactive 触发时全数组铺平。
const dialogOpen = ref(false)
const editing = ref<(Partial<AIProviderIn> & { id?: number }) | undefined>()

// ponytail: 删除确认从原生 confirm() 升级为内联 Dialog，与全站设计语言一致 (Audit §10.1)
const deleteConfirm = ref<{ id: number; name: string } | null>(null)
const deleting = ref(false)
const testingId = ref<number | null>(null)
const testResults = ref<Record<number, { ok: boolean; text: string }>>({})

const { data: _raw, loading, error, errorStatus, errorPermission, reload: load } = useResource<AIProviderOut[]>(
  () => aiApi.listProviders(),
)
const providers = computed(() => _raw.value ?? [])

/**
 * 现在有别的模型在用吗？
 *
 * 表单里勾「启用」会**接管** —— 而接管是一件读者该知道的事，不是一个
 * 静默的副作用。编辑的那一条自己就在用，不算「别的」。
 */
const hasEnabledOther = computed(() =>
  providers.value.some((p) => p.enabled && p.id !== editing.value?.id),
)

/**
 * 没权限管理模型（403）。
 *
 * 列表区靠它换成 `PermissionDenied`，页头的「添加」也靠它不渲染 ——
 * 同一个事实，一个名字。
 */
const permissionDenied = computed(() => errorStatus.value === 403)

/**
 * 窗口来源 → i18n key 的后缀。
 *
 * 后端给的是 `manual` / `auto` / `fallback` 三个英文词；i18n 键用的是
 * `Manual` / `Auto` / `Fallback`。认不出来的值按 `Auto` 显示 —— 它比
 * 把来源说成「你填的」安全。
 */
function sourceKey(source: string): 'Manual' | 'Auto' | 'Fallback' {
  if (source === 'manual') return 'Manual'
  if (source === 'fallback') return 'Fallback'
  return 'Auto'
}

function openCreate() {
  editing.value = undefined
  dialogOpen.value = true
}

function openEdit(p: AIProviderOut) {
  editing.value = {
    id: p.id, name: p.name, provider: p.provider, model: p.model,
    api_base: p.api_base, temperature: p.temperature, max_tokens: p.max_tokens,
    context_window: p.context_window,
    is_default: p.is_default, enabled: p.enabled, extra: { ...p.extra },
  }
  dialogOpen.value = true
}

/**
 * 后端 `AIProviderConfig.validate` 抛的是英文原句。表单本身已经做了必填检查，
 * 这里是**兵底**：任何越过表单的路径（比如将来新增的字段、直调 API）仍然
 * 会看到中文。
 */
const BACKEND_ERRORS: Record<string, string> = {
  'name required': 'ai.validation.nameRequired',
  'model required': 'ai.validation.modelRequired',
  'provider required': 'ai.validation.providerRequired',
  'api_key required for non-ollama provider': 'ai.validation.apiKeyRequired',
  'temperature must be in [0,2]': 'ai.validation.temperatureRange',
  'max_tokens must be positive': 'ai.validation.maxTokensPositive',
  'api_base must be an absolute https:// URL': 'ai.validation.apiBaseInvalid',
  'provider not found': 'ai.validation.providerNotFound',
}

function localizeDetail(detail: string): string {
  const key = BACKEND_ERRORS[detail]
  if (key) return t(key)
  // 上限那句带数字（`max_tokens must be at most 8192`）—— 前缀匹配。
  if (detail.startsWith('max_tokens must be at most ')) {
    return t('ai.validation.maxTokensCeiling', { max: detail.slice(28) })
  }
  if (detail.startsWith('api_base must use https://')) {
    return t('ai.validation.apiBaseHttps')
  }
  return detail
}

function errorMessage(e: any): string {
  const detail = e?.response?.data?.detail
  if (typeof detail === 'string') return localizeDetail(detail)
  if (detail?.message) return localizeDetail(String(detail.message))
  return t('toast.providerActionFailed')
}

async function save(data: AIProviderIn) {
  try {
    if (editing.value?.id) {
      await aiApi.updateProvider(editing.value.id, data)
    } else {
      await aiApi.addProvider(data)
    }
    toast.success(t('toast.providerSaved', { name: data.name }))
    await load()
  } catch (e: any) {
    // The dialog closes on submit, so a rejected save used to vanish:
    // no toast, no change, no explanation.
    toast.error(errorMessage(e))
  }
}

function requestRemove(p: AIProviderOut) {
  deleteConfirm.value = { id: p.id, name: p.name }
}

async function confirmRemove() {
  // The dialog can be dismissed (Esc, the X, a click on the overlay) while
  // the request is in flight — and the parent then clears deleteConfirm.
  // Read the target NOW: after the await it may be gone, and a delete that
  // actually succeeded would be reported as a failure.
  const target = deleteConfirm.value
  if (!target) return
  deleting.value = true
  try {
    await aiApi.deleteProvider(target.id)
    toast.success(t('toast.providerDeleted', { name: target.name }))
    await load()  // simplest correct path; refetch from server
  } catch (e: any) {
    toast.error(errorMessage(e))
  } finally {
    deleting.value = false
    deleteConfirm.value = null
  }
}

async function setDefault(p: AIProviderOut) {
  try {
    await aiApi.setDefault(p.id)
    toast.success(t('toast.providerDefault', { name: p.name }))
    await load()
  } catch (e: any) {
    toast.error(errorMessage(e))
  }
}

/**
 * 启用 / 停用。
 *
 * **启用是单选，配置不是** —— 读者可以配好多个模型（远端一套、本地一套、
 * 便宜的贵的各一套），需要时切一个。
 *
 * 启用会把其它启用的停掉（后端做），所以这个按钮在已启用的那行是「停用」，
 * 在别的行是「启用」—— 读者看到的是**现在这个是什么状态**，而不是一个
 * 永远叫「启用」的按钮。
 */
async function toggleEnabled(p: AIProviderOut) {
  const action = p.enabled ? aiApi.disableProvider : aiApi.enableProvider
  try {
    await action(p.id)
    toast.success(
      p.enabled
        ? t('ai.disabledToast', { name: p.name })
        : t('ai.enabledToast', { name: p.name }),
    )
    await load()
  } catch (e: any) {
    toast.error(errorMessage(e))
  }
}

/**
 * Send a minimal probe to a saved provider so a wrong key / model / address is
 * discovered at configuration time rather than during an incident. Works even
 * while the provider is disabled — verify a model before switching to it.
 */
async function testProvider(p: AIProviderOut) {
  if (testingId.value !== null) return
  testingId.value = p.id
  try {
    const res = await aiApi.testProvider(p.id)
    const text = t('ai.testPassed', { model: res.model, ms: res.latency_ms })
    testResults.value = { ...testResults.value, [p.id]: { ok: true, text } }
    toast.success(text)
  } catch (e: any) {
    const msg = errorMessage(e)
    testResults.value = { ...testResults.value, [p.id]: { ok: false, text: msg } }
    toast.error(msg)
  } finally {
    testingId.value = null
  }
}
</script>

<template>
  <PageHeader :title="t('route.ai')" :subtitle="t('ai.subtitle')">
    <!--
      403 时不渲染「添加」。

      实测：把 ai.manage 裁掉之后，页面正文正确换成「没有权限查看 AI 模型设置」
      （没有重试按钮），而右上角那枚「Add provider」仍然是实的、可点的 ——
      一个明确没权限的人看到了一个可用的创建入口，点了会打开一张他提交不了
      的表单。

      `permissionDenied` 就是正文那个判断，同一个事实；这里只是让页头的
      动作跟着它走，而不是两处各说一套。
    -->
    <template v-if="!permissionDenied" #actions>
      <Button size="sm" @click="openCreate">
        <Plus :size="14" :stroke-width="1.75" class="mr-1" />
        {{ t('ai.addTitle') }}
      </Button>
    </template>
    <template v-if="!permissionDenied" #extra>
      <p class="text-xs text-muted-foreground">
        {{ t('ai.oneEnabledHint') }}
      </p>
    </template>
  </PageHeader>

  <!-- Q10′：模型配置是本实例共享的，不是一个读者私有的设置 -->
  <p class="text-xs text-muted-foreground mb-3" data-testid="ai-shared-config-note">
    {{ t('ai.sharedConfigNote') }}
  </p>

  <LoadingState v-if="loading && providers.length === 0" />
  <!-- 权限不足：不给「重试」——重试不会授予权限。 -->
  <PermissionDenied
    v-else-if="permissionDenied"
    :permission="errorPermission"
    :subject="t('ai.subject')"
  />
  <ErrorState v-else-if="error" :message="error" @retry="load" />
  <EmptyState
    v-else-if="providers.length === 0"
    :title="t('ai.emptyTitle')"
    :description="t('ai.emptyDescription')"
  />

  <div v-else class="space-y-3">
    <Card v-for="p in providers" :key="p.id" variant="glass" class="p-0">
      <CardContent class="p-4">
        <!--
          ponytail: 一行说完。凭据和动作原来另起一行（mt-3），于是这张卡
          高 96px，上半行有内容、下半行只有两枚图标悬在右边 —— 读起来像
          卡片没写完。凭据 + 动作合成一组一起靠右：宽屏一行，窄屏整组换行
          仍然靠右，不会出现「左边一行字、右边一行孤零零的图标」。
        -->
        <div class="flex flex-wrap items-center gap-3">
          <StatusChip
            v-if="p.enabled"
            tone="success"
            size="sm"
            :label="t('ai.enabled')"
          />
          <span
            v-if="p.is_default"
            class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-sm text-xs font-semibold bg-foreground text-background"
          >
            <Star :size="12" :stroke-width="1.75" fill="currentColor" />
            {{ t('ai.isDefault') }}
          </span>
          <span class="font-mono text-base font-semibold">{{ p.name }}</span>
          <span class="text-xs px-1.5 py-0.5 rounded-sm bg-muted text-muted-foreground font-mono">{{ p.provider }}</span>
          <!--
            模型名只在名字没提它的时候显示。

            「本地 Ollama (qwen3:8b)」这种命名很常见（区分几个 provider
            最快的办法），而名字里已经带了模型名 —— 再列一次是同一个串说
            两遍。
          -->
          <span v-if="!nameCoversModel(p.name, p.model)" class="text-xs text-muted-foreground font-mono">{{ p.model }}</span>
          <!--
            上下文窗口 —— **连来源一起显示**。

            只给一个数会把「你填的」和「我们猜的」说成同一件事：一个 8192
            可能是读者自己填的，也可能是目录里查不到时的兜底。来源决定了
            这个数该不该信。
          -->
          <span
            v-if="p.context_window_effective"
            class="text-xs text-muted-foreground font-mono"
            :title="t(`ai.contextWindowSource${sourceKey(p.context_window_source)}`)"
          >
            {{ t('ai.contextWindowSummary', {
              tokens: p.context_window_effective,
              source: t(`ai.contextWindowSource${sourceKey(p.context_window_source)}`),
            }) }}
          </span>
          <div class="ml-auto flex items-center gap-1">
            <!--
              密钥掩码。

              **只有能管模型的人看得到它** —— 后端对没有 `ai.manage` 的调用方
              不返这个字段（掩码也是凭证的两端，四个字符在每个头尾）。
              空字符串不渲染：一个空白的框比没有这个框更让人以为「没配 key」。
            -->
            <span v-if="p.api_key_masked" class="mr-2 text-xs text-muted-foreground font-mono">{{ p.api_key_masked }}</span>
            <!--
              启用 / 停用。

              **启用是单选，配置不是** —— 所以这两个动作必须有入口：不然
              「只能启用一个」就变成了「只能有一个」。

              按钮的名字跟着当前状态走（已启用 → 「停用」，未启用 → 「启用」），
              而不是永远叫「启用」—— 后者读起来像「点了就能启用」，而它其实
              会把当前那个停掉。
            -->
            <Button
              variant="ghost"
              size="sm"
              :loading="testingId === p.id"
              :disabled="testingId !== null && testingId !== p.id"
              :aria-label="t('ai.testConnection')"
              :title="t('ai.testConnection')"
              @click="testProvider(p)"
            >
              <Activity v-if="testingId !== p.id" :size="12" :stroke-width="1.75" class="mr-1" />
              {{ testingId === p.id ? t('ai.testing') : t('ai.testConnection') }}
            </Button>
            <Button
              variant="ghost"
              size="sm"
              :aria-label="p.enabled ? t('ai.disableTitle') : t('ai.enableTitle')"
              :title="p.enabled ? t('ai.disableTitle') : t('ai.enableTitle')"
              @click="toggleEnabled(p)"
            >
              {{ p.enabled ? t('ai.disable') : t('ai.enable') }}
            </Button>
            <Button v-if="!p.is_default" variant="ghost" size="sm" @click="setDefault(p)">
              {{ t('ai.setDefault') }}
            </Button>
            <Button variant="ghost" size="sm" @click="openEdit(p)" :aria-label="t('ai.edit')">
              <Pencil :size="12" :stroke-width="1.75" />
            </Button>
            <Button variant="ghost" size="sm" @click="requestRemove(p)" :aria-label="t('ai.delete')">
              <Trash2 :size="12" :stroke-width="1.75" />
            </Button>
          </div>
        </div>
        <p
          v-if="testResults[p.id]"
          class="mt-2 text-xs"
          :class="testResults[p.id]!.ok ? 'text-success' : 'text-error'"
          :role="testResults[p.id]!.ok ? 'status' : 'alert'"
        >{{ testResults[p.id]!.text }}</p>
      </CardContent>
    </Card>
  </div>

  <AIProviderForm
    v-model:open="dialogOpen"
    :initial="editing"
    :has-enabled-other="hasEnabledOther"
    @save="save"
  />

  <!-- 删除确认（reka Dialog：自带焦点陷阱 / Esc / 遮罩关闭） -->
  <Dialog
    :open="!!deleteConfirm"
    @update:open="(v) => { if (!v) deleteConfirm = null }"
  >
    <DialogContent class="sm:max-w-sm">
      <DialogTitle class="flex items-start gap-3">
        <span class="inline-flex items-center justify-center size-9 rounded-md shrink-0 bg-error/10 text-error">
          <AlertTriangle :size="16" :stroke-width="1.75" aria-hidden="true" />
        </span>
        {{ t('ai.deleteTitle') }}
      </DialogTitle>
      <i18n-t keypath="ai.deleteDescription" tag="p" class="text-base text-muted-foreground">
        <template #name>
          <span class="font-mono text-foreground">{{ deleteConfirm?.name }}</span>
        </template>
      </i18n-t>
      <div class="mt-3 flex justify-end gap-2">
        <Button variant="outline" size="sm" :disabled="deleting" @click="deleteConfirm = null">
          {{ t('ai.cancel') }}
        </Button>
        <Button variant="destructive" size="sm" :disabled="deleting" @click="confirmRemove">
          <Trash2 :size="14" :stroke-width="1.75" class="mr-1" />
          {{ deleting ? t('ai.deleting') : t('ai.delete') }}
        </Button>
      </div>
    </DialogContent>
  </Dialog>
</template>
