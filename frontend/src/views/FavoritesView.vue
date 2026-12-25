<script setup lang="ts">
import { computed, ref } from 'vue'
import { AlertTriangle, Star, Trash2, ExternalLink } from '@lucide/vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { toast } from 'vue-sonner'
import { favoritesApi } from '@/api/endpoints'
import { useResource } from '@/composables/useResource'
import PageHeader from '@/components/common/PageHeader.vue'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import LoadingState from '@/components/common/LoadingState.vue'
import ErrorState from '@/components/common/ErrorState.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import type { FavoriteOut } from '@/api/types'

const router = useRouter()
const { t } = useI18n()

// Ponytail: 模板里只用 `favorites.length`,所以把 favorites 从 useResource
// 抽成 computed 派生。T 不变,行数从 31 → 13。
const { data: _raw, loading, error, reload: load } = useResource<FavoriteOut[]>(
  () => favoritesApi.list(),
)
const favorites = computed(() => _raw.value ?? [])

// 删除是不可撤销的（重加要回 Pod 详情再点星标）：点垃圾桶先弹确认，
// 与 AI 设置页的 Provider 删除同一套内联 Dialog。
const deleteConfirm = ref<{ id: number; name: string } | null>(null)
const deleting = ref(false)

function requestRemove(f: FavoriteOut) {
  deleteConfirm.value = { id: f.id, name: f.name }
}

async function confirmRemove() {
  // 弹层能在请求飞行中被关掉（Esc / 点遮罩）；目标在读请求前取好，
  // 否则成功删掉的那次会被报成失败。
  const target = deleteConfirm.value
  if (!target) return
  deleting.value = true
  try {
    await favoritesApi.remove(target.id)
  } catch {
    // 失败时卡片必须留在原地：先改本地再等服务端的话，读者看到的是一条
    // 删掉了的收藏，而它其实还在。
    toast.error(t('favorites.deleteFailed'))
    deleting.value = false
    deleteConfirm.value = null
    return
  }
  toast.success(t('toast.favoriteDeleted'))
  // Optimistic local remove — re-list on next mount. Write the source ref,
  // not the readonly derived computed.
  _raw.value = (_raw.value ?? []).filter(f => f.id !== target.id)
  deleting.value = false
  deleteConfirm.value = null
}

function open(f: FavoriteOut) {
  if (f.resource_type === 'pod') {
    router.push({ name: 'pod-detail', params: { name: f.name, namespace: f.namespace } })
  }
}
</script>

<template>
  <PageHeader :title="t('route.favorites')" :subtitle="t('favorites.subtitle', { count: favorites.length })" />

  <!-- Guarded like every other view: a manual reload (after a delete) should
       not collapse the whole page to a spinner and back. -->
  <LoadingState v-if="loading && favorites.length === 0" />
  <ErrorState v-else-if="error" :message="error" @retry="load" />
  <EmptyState
    v-else-if="favorites.length === 0"
    :title="t('favorites.emptyTitle')"
    :description="t('favorites.emptyDescription')"
  />

  <div v-else class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
    <Card v-for="f in favorites" :key="f.id" variant="glass" class="p-0">
      <CardContent class="p-4">
        <div class="flex items-start gap-2">
          <Star :size="16" class="text-warning shrink-0 mt-0.5" :stroke-width="1.75" fill="currentColor" />
          <div class="flex-1 min-w-0">
            <div class="font-mono text-base font-semibold truncate">{{ f.name }}</div>
            <div class="text-xs text-muted-foreground">{{ f.resource_type }} · {{ f.namespace }}</div>
            <div v-if="f.note" class="text-xs mt-2">{{ f.note }}</div>
          </div>
        </div>
        <div class="flex gap-1 mt-3 justify-end">
          <Button
            v-if="f.resource_type === 'pod'"
            variant="ghost"
            size="sm"
            :aria-label="t('favorites.open', { name: f.name })"
            @click="open(f)"
          >
            <ExternalLink :size="12" :stroke-width="1.75" />
          </Button>
          <Button variant="ghost" size="sm" @click="requestRemove(f)" :aria-label="t('favorites.delete', { name: f.name })">
            <Trash2 :size="12" :stroke-width="1.75" />
          </Button>
        </div>
      </CardContent>
    </Card>
  </div>

  <!-- 删除确认（reka Dialog：自带焦点陷阱 / Esc / 遮罩关闭） -->
  <Dialog
    :open="!!deleteConfirm"
    @update:open="(v) => { if (!v && !deleting) deleteConfirm = null }"
  >
    <DialogContent class="sm:max-w-sm">
      <DialogTitle class="flex items-start gap-3">
        <span class="inline-flex items-center justify-center size-9 rounded-md shrink-0 bg-error/10 text-error">
          <AlertTriangle :size="16" :stroke-width="1.75" aria-hidden="true" />
        </span>
        {{ t('favorites.deleteTitle') }}
      </DialogTitle>
      <i18n-t keypath="favorites.deleteDescription" tag="p" class="text-base text-muted-foreground">
        <template #name>
          <span class="font-mono text-foreground">{{ deleteConfirm?.name }}</span>
        </template>
      </i18n-t>
      <div class="mt-3 flex justify-end gap-2">
        <Button variant="outline" size="sm" :disabled="deleting" @click="deleteConfirm = null">
          {{ t('favorites.cancel') }}
        </Button>
        <Button variant="destructive" size="sm" :disabled="deleting" @click="confirmRemove">
          <Trash2 :size="14" :stroke-width="1.75" class="mr-1" />
          {{ deleting ? t('favorites.deleting') : t('favorites.confirmDelete') }}
        </Button>
      </div>
    </DialogContent>
  </Dialog>
</template>
