<script setup>
import { computed } from 'vue'

const props = defineProps({
  page: { type: Number, required: true },
  pageSize: { type: Number, required: true },
  total: { type: Number, required: true },
  disabled: Boolean,
})
const emit = defineEmits(['change'])
const pageCount = computed(() => Math.max(1, Math.ceil(props.total / props.pageSize)))
const first = computed(() => props.total ? (props.page - 1) * props.pageSize + 1 : 0)
</script>

<template>
  <nav class="card-pagination" aria-label="卡片分页">
    <span class="page-range">{{ first }}–{{ Math.min(page * pageSize, total) }} / {{ total }}</span>
    <VPagination
      :model-value="page"
      :length="pageCount"
      :total-visible="3"
      :disabled="disabled"
      density="compact"
      size="small"
      first-aria-label="第一页"
      previous-aria-label="上一页"
      next-aria-label="下一页"
      last-aria-label="最后一页"
      page-aria-label="第 {0} 页"
      current-page-aria-label="第 {0} 页，当前页"
      @update:model-value="emit('change', $event)"
    />
  </nav>
</template>

<style scoped>
.card-pagination { display: flex; min-width: 0; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 6px 12px; padding: 8px 0; }
.page-range { color: rgba(var(--v-theme-on-surface), .65); font-size: 12px; white-space: nowrap; }
.card-pagination :deep(.v-pagination__list) { flex-wrap: wrap; }
</style>
