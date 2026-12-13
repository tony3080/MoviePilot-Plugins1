<script setup>
import { computed, onMounted, ref, watch } from 'vue'

const props = defineProps({
  api: {
    type: Object,
    default: () => ({}),
  },
})

const emit = defineEmits(['switch', 'close'])

const activeTab = ref('history')
const loading = ref(false)
const running = ref(false)
const rows = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(25)
const keywordInput = ref('')
const keyword = ref('')
const group = ref('all')
const category = ref('')
const retrying = ref(new Set())
const rechecking = ref(new Set())
const managed = ref([])
const supplement = ref({})
const lastRun = ref({})
const snackbar = ref({ show: false, text: '', color: 'success' })
const diagnostics = ref({ show: false, title: '', attempts: [], candidates: [] })
const queryModes = {
  imdb_exact: 'IMDb 反查',
  exact_title: '主标题',
  original_title: '原标题',
  alias_title: '别名',
  base_and_season: '父剧分季',
  arc_title: '篇章',
}
const queryStages = { mp: 'MP', raw: 'TMDB 原始', without_year: 'TMDB 去年份' }

const groups = [
  { title: '全部', value: 'all' },
  { title: '失败', value: 'failure' },
  { title: '成功', value: 'success' },
  { title: '跳过', value: 'skipped' },
]

const categories = [
  { title: '全部地区', value: '' },
  { title: '国产剧', value: 'domestic' },
  { title: '欧美剧', value: 'western' },
  { title: '日韩剧', value: 'japan_korea' },
  { title: '其他地区', value: 'other' },
]

const historyHeaders = [
  { title: '标题', key: 'title', minWidth: 180 },
  { title: '状态', key: 'status', width: 150 },
  { title: '地区', key: 'category', width: 100 },
  { title: '豆瓣总集数', key: 'douban_total', width: 112 },
  { title: 'TMDB / 季', key: 'tmdb', width: 130 },
  { title: '时间', key: 'time', minWidth: 190 },
  { title: '原因', key: 'reason', minWidth: 260 },
  { title: '', key: 'actions', sortable: false, width: 58, align: 'end' },
]

const managedHeaders = [
  { title: '订阅', key: 'title', width: 240, minWidth: 240, fixed: true },
  { title: '季度', key: 'season', width: 64, minWidth: 64 },
  { title: '目标总集数', key: 'expected_total', width: 104, minWidth: 104 },
  { title: '当前进度', key: 'observed_progress', width: 96, minWidth: 96 },
  { title: 'TMDB季总集数', key: 'tmdb_check', width: 128, minWidth: 128 },
  { title: '豆瓣复核', key: 'douban_rechecked_total', width: 100, minWidth: 100 },
  { title: '状态', key: 'status', width: 160, minWidth: 160 },
  { title: '下次检查', key: 'check_after', width: 176, minWidth: 176 },
  { title: '说明', key: 'reason', width: 260, minWidth: 260 },
]

const supplementHeaders = [
  { title: '订阅', key: 'title', minWidth: 200 },
  { title: '早间进度', key: 'start_progress', width: 110 },
  { title: '当前进度', key: 'current_progress', width: 110 },
  { title: '状态', key: 'status', width: 150 },
  { title: '检查时间', key: 'checked_at', minWidth: 190 },
]

const historyStatusLabels = {
  processing: '处理中',
  subscribed: '已创建订阅',
  existing: '活动订阅已存在',
  history_existing: '订阅历史已存在',
  plugin_history_existing: '插件历史已订阅',
  category_skipped: '地区已跳过',
  year_skipped: '年份已跳过',
  douban_not_found: '未找到豆瓣条目',
  douban_rate_limited: '豆瓣请求受限',
  douban_total_missing: '豆瓣总集数缺失',
  tmdb_search_error: 'TMDB 搜索失败',
  tmdb_search_empty: 'TMDB 无搜索结果',
  tmdb_detail_missing: 'TMDB 详情缺失',
  no_candidate: '无匹配候选',
  low_score: '匹配分不足',
  ambiguous: '候选存在歧义',
  subscribe_failed: '创建订阅失败',
  lock_failed: '总集数锁定失败',
  feed_error: 'RSS 获取失败',
  maoyan_error: '猫眼榜单获取失败',
  error: '处理异常',
}
const managedStatusLabels = {
  active: '订阅中',
  awaiting_douban_total: '等待豆瓣总集数',
  waiting_confirmation: '等待复核豆瓣',
  confirming: '正在复核豆瓣',
  finalizing: '正在完成订阅',
  completed: '已完成',
  manual_review: '等待手动处理',
  verification_error: '复核失败，等待重试',
  missing_subscription: '订阅卡片不存在',
}
const supplementStatusLabels = {
  pending: '等待晚间检查',
  needs_search: '等待触发搜索',
  updated: '今日已有更新',
  search_triggered: '已触发补齐搜索',
  search_error: '补齐搜索失败',
  missing_subscription: '订阅卡片不存在',
  inactive: '订阅已暂停或完成',
  identity_changed: '订阅信息已变化',
}
const managedItems = computed(() => managed.value.map(item => ({
  ...item,
  recheckable: [
    'active', 'awaiting_douban_total', 'waiting_confirmation', 'verification_error',
  ].includes(item.status),
  check_after: item.check_after || item.stale_check_after || '-',
  observed_progress: (
    item.observed_completed !== null
    && item.observed_completed !== undefined
    && item.observed_total !== null
    && item.observed_total !== undefined
  ) ? `${item.observed_completed}/${item.observed_total}` : '-',
  tmdb_check: item.tmdb_season_total
    ? `${item.tmdb_season_total} 集`
    : '-',
  douban_rechecked_total: item.douban_rechecked_total || '-',
  status: managedStatusLabels[item.status] || item.status || '-',
})))
const translatedSupplementItems = computed(() => Object.values(
  supplement.value?.items || {},
).map(item => ({
  ...item,
  start_progress: (
    item.baseline_completed !== null
    && item.baseline_completed !== undefined
    && item.baseline_total !== null
    && item.baseline_total !== undefined
  ) ? `${item.baseline_completed}/${item.baseline_total}` : '',
  current_progress: (
    item.current_completed !== null
    && item.current_completed !== undefined
    && item.current_total !== null
    && item.current_total !== undefined
  ) ? `${item.current_completed}/${item.current_total}` : '',
  status: supplementStatusLabels[item.status] || item.status || '-',
})))

function unwrap(response) {
  if (
    response
    && Object.prototype.hasOwnProperty.call(response, 'data')
    && response.success !== undefined
  ) {
    return response.data
  }
  return response?.data ?? response
}

function notify(text, color = 'success') {
  snackbar.value = { show: true, text, color }
}

function statusColor(status) {
  if (['subscribed', 'existing', 'history_existing', 'plugin_history_existing'].includes(status)) return 'success'
  if (status === 'category_skipped' || status === 'year_skipped') return 'warning'
  return 'error'
}

function statusLabel(status) {
  return historyStatusLabels[status] || status || '-'
}

function categoryLabel(value) {
  return categories.find(item => item.value === value)?.title || value || '-'
}

function displayRow(record) {
  return {
    ...record,
    tmdb: record.tmdb_id
      ? `${record.tmdb_id} / S${String(record.season || 1).padStart(2, '0')}`
      : '',
  }
}

async function loadOverview() {
  try {
    const response = unwrap(await props.api.get('plugin/DoubanSubscribe/history'))
    managed.value = response?.managed || []
    supplement.value = response?.supplement || {}
    lastRun.value = response?.last_run || {}
  } catch (error) {
    notify(error?.message || '状态加载失败', 'error')
  }
}

async function loadHistory() {
  loading.value = true
  try {
    const params = {
      keyword: keyword.value,
      group: group.value === 'all' ? '' : group.value,
      category: category.value,
      offset: (page.value - 1) * pageSize.value,
      limit: pageSize.value,
    }
    const response = unwrap(
      await props.api.get('plugin/DoubanSubscribe/history/search', { params }),
    )
    rows.value = (response?.items || []).map(displayRow)
    total.value = Number(response?.total || 0)
  } catch (error) {
    notify(error?.message || 'RSS 处理记录加载失败', 'error')
  } finally {
    loading.value = false
  }
}

function search() {
  keyword.value = keywordInput.value.trim()
  page.value = 1
  loadHistory()
}

function clearSearch() {
  keywordInput.value = ''
  keyword.value = ''
  page.value = 1
  loadHistory()
}

async function runNow() {
  running.value = true
  try {
    const response = unwrap(await props.api.post('plugin/DoubanSubscribe/run'))
    notify(response?.message || 'RSS 处理已启动', response?.success === false ? 'error' : 'success')
  } catch (error) {
    notify(error?.message || '启动失败', 'error')
  } finally {
    running.value = false
  }
}

async function retry(record) {
  const next = new Set(retrying.value)
  next.add(record.key)
  retrying.value = next
  try {
    const response = unwrap(
      await props.api.post('plugin/DoubanSubscribe/history/retry', { key: record.key }),
    )
    notify(response?.message || '重试完成', response?.success === false ? 'error' : 'success')
    await Promise.all([loadHistory(), loadOverview()])
  } catch (error) {
    notify(error?.message || '重试失败', 'error')
  } finally {
    const done = new Set(retrying.value)
    done.delete(record.key)
    retrying.value = done
  }
}

async function recheck(record) {
  if (rechecking.value.size || running.value) return
  rechecking.value = new Set([record.subscribe_id])
  try {
    const response = unwrap(
      await props.api.post('plugin/DoubanSubscribe/managed/recheck', {
        subscribe_id: record.subscribe_id,
      }),
    )
    notify(response?.message || '复核完成', response?.success === false ? 'error' : 'success')
    await loadOverview()
  } catch (error) {
    notify(error?.message || '复核失败', 'error')
  } finally {
    rechecking.value = new Set()
  }
}

function showDiagnostics(record) {
  const candidates = record.score == null ? [] : [record, ...(record.alternatives || [])]
  diagnostics.value = {
    show: true,
    title: record.douban_title || record.title || 'TMDB 查询诊断',
    summary: `豆瓣 ${record.douban_year || '年份未知'} · ${record.douban_total || '未知'} 集`,
    reason: record.reason,
    candidates: candidates.map(row => ({
      ...row,
      candidate: row.candidate || { tmdb_id: row.tmdb_id, season: row.season },
    })),
    attempts: record.search_attempts || [],
  }
}

watch([group, category], () => {
  if (page.value !== 1) {
    page.value = 1
  } else {
    loadHistory()
  }
})

watch([page, pageSize], () => {
  loadHistory()
})

onMounted(() => {
  loadHistory()
  loadOverview()
})
</script>

<template>
  <div class="page-root">
    <VToolbar density="comfortable" class="page-toolbar">
      <div class="text-h6 ms-3">豆瓣订阅助手</div>
      <VSpacer />
      <VTooltip text="立即处理内容源">
        <template #activator="{ props: tooltipProps }">
          <VBtn
            v-bind="tooltipProps"
            icon="mdi-play"
            variant="text"
            :loading="running"
            @click="runNow"
          />
        </template>
      </VTooltip>
      <VTooltip text="刷新">
        <template #activator="{ props: tooltipProps }">
          <VBtn
            v-bind="tooltipProps"
            icon="mdi-refresh"
            variant="text"
            :loading="loading"
            @click="Promise.all([loadHistory(), loadOverview()])"
          />
        </template>
      </VTooltip>
      <VTooltip text="关闭">
        <template #activator="{ props: tooltipProps }">
          <VBtn
            v-bind="tooltipProps"
            icon="mdi-close"
            variant="text"
            @click="emit('close')"
          />
        </template>
      </VTooltip>
    </VToolbar>
    <VDivider />

    <VTabs v-model="activeTab" density="comfortable">
      <VTab value="history">处理记录</VTab>
      <VTab value="managed">受管订阅</VTab>
      <VTab value="supplement">今日补齐</VTab>
    </VTabs>
    <VDivider />

    <VWindow v-model="activeTab">
      <VWindowItem value="history">
        <div class="history-tools">
          <div class="search-row">
            <VTextField
              v-model="keywordInput"
              label="搜索处理记录"
              prepend-inner-icon="mdi-magnify"
              density="compact"
              hide-details
              clearable
              @keyup.enter="search"
              @click:clear="clearSearch"
            />
            <VTooltip text="搜索">
              <template #activator="{ props: tooltipProps }">
                <VBtn
                  v-bind="tooltipProps"
                  icon="mdi-magnify"
                  color="primary"
                  variant="tonal"
                  @click="search"
                />
              </template>
            </VTooltip>
            <VTooltip text="清除">
              <template #activator="{ props: tooltipProps }">
                <VBtn
                  v-bind="tooltipProps"
                  icon="mdi-filter-remove-outline"
                  variant="text"
                  @click="clearSearch"
                />
              </template>
            </VTooltip>
          </div>
          <div class="filter-row">
            <VBtnToggle
              v-model="group"
              mandatory
              density="compact"
              color="primary"
              divided
            >
              <VBtn v-for="item in groups" :key="item.value" :value="item.value">
                {{ item.title }}
              </VBtn>
            </VBtnToggle>
            <VSelect
              v-model="category"
              :items="categories"
              label="地区"
              density="compact"
              hide-details
              class="category-select"
            />
            <div class="text-body-2 text-medium-emphasis result-count">
              共 {{ total }} 条
            </div>
          </div>
        </div>

        <VDataTableServer
          v-model:page="page"
          v-model:items-per-page="pageSize"
          :headers="historyHeaders"
          :items="rows"
          :items-length="total"
          :loading="loading"
          :items-per-page-options="[10, 25, 50, 100]"
          item-value="key"
          fixed-header
          class="history-table"
        >
          <template #item.title="{ item }">
            <div class="title-cell d-flex align-center ga-2">
              <div>
                <div>{{ item.douban_title || item.title }}</div>
                <div v-if="item.douban_id" class="text-caption text-medium-emphasis">
                  豆瓣 {{ item.douban_id }}
                </div>
              </div>
              <VTooltip v-if="item.search_attempts?.length" text="TMDB 查询诊断">
                <template #activator="{ props: tooltipProps }">
                  <VBtn
                    v-bind="tooltipProps"
                    icon="mdi-text-search"
                    aria-label="TMDB 查询诊断"
                    size="small"
                    variant="text"
                    @click="showDiagnostics(item)"
                  />
                </template>
              </VTooltip>
            </div>
          </template>
          <template #item.status="{ item }">
            <VChip :color="statusColor(item.status)" size="small" variant="tonal">
              {{ statusLabel(item.status) }}
            </VChip>
          </template>
          <template #item.category="{ item }">
            {{ categoryLabel(item.category) }}
          </template>
          <template #item.actions="{ item }">
            <div class="row-actions">
              <VTooltip v-if="item.retryable" text="重试">
                <template #activator="{ props: tooltipProps }">
                  <VBtn
                    v-bind="tooltipProps"
                    icon="mdi-refresh"
                    size="small"
                    variant="text"
                    color="primary"
                    :loading="retrying.has(item.key)"
                    @click="retry(item)"
                  />
                </template>
              </VTooltip>
            </div>
          </template>
        </VDataTableServer>
      </VWindowItem>

      <VWindowItem value="managed">
        <VDataTable
          :headers="managedHeaders"
          :items="managedItems"
          :items-per-page="25"
          :mobile="false"
          item-value="subscribe_id"
          fixed-header
          class="managed-table"
        >
          <template #item.title="{ item }">
            <div class="managed-title-row">
              <div class="title-cell managed-title-copy">
                <div>{{ item.title }}</div>
                <div v-if="item.douban_check_id || item.douban_id" class="text-caption text-medium-emphasis">
                  豆瓣 {{ item.douban_check_id || item.douban_id }}
                </div>
              </div>
              <VTooltip text="重新复核豆瓣总集数" location="top">
                <template #activator="{ props: tooltipProps }">
                  <span v-bind="tooltipProps" class="managed-recheck">
                    <VBtn
                      icon="mdi-refresh"
                      size="32"
                      variant="text"
                      color="primary"
                      aria-label="重新复核豆瓣总集数"
                      :loading="rechecking.has(item.subscribe_id)"
                      :disabled="!item.recheckable || rechecking.size > 0 || running"
                      @click="recheck(item)"
                    />
                  </span>
                </template>
              </VTooltip>
            </div>
          </template>
        </VDataTable>
      </VWindowItem>

      <VWindowItem value="supplement">
        <VAlert
          v-if="supplement.date"
          type="info"
          variant="tonal"
          density="compact"
          class="supplement-status"
        >
          {{ supplement.date }} · {{ supplement.status || '已建立快照' }}
        </VAlert>
        <VDataTable
          :headers="supplementHeaders"
          :items="translatedSupplementItems"
          :items-per-page="25"
          fixed-header
        />
      </VWindowItem>
    </VWindow>

    <VDialog v-model="diagnostics.show" max-width="940" scrollable>
      <VCard>
        <VToolbar density="compact" color="transparent">
          <div class="text-subtitle-1 ms-4 diagnostics-title">
            {{ diagnostics.title }}
          </div>
          <VSpacer />
          <VBtn icon="mdi-close" variant="text" @click="diagnostics.show = false" />
        </VToolbar>
        <VDivider />
        <VCardText class="pa-4">
          <div class="text-body-2">{{ diagnostics.summary }}</div>
          <div class="text-body-2 text-medium-emphasis">{{ diagnostics.reason }}</div>
          <section v-for="(row, index) in diagnostics.candidates" :key="index" class="score-item">
            <div class="d-flex flex-wrap align-center ga-2">
              <strong>{{ index === 0 ? '最高候选' : `备选 ${index}` }} · {{ row.score }} 分</strong>
              <span>{{ row.candidate.title || row.candidate.original_title || '未记录剧名' }}</span>
              <span class="text-caption">
                TMDB {{ row.candidate.tmdb_id }} / S{{ String(row.candidate.season).padStart(2, '0') }}
              </span>
            </div>
            <div class="text-caption text-medium-emphasis">
              首播 {{ row.candidate.year || '未知' }} · 季年份 {{ row.candidate.season_year || '未知' }}
              · 本季 {{ row.candidate.season_episode_count ?? '未知' }} 集
              · 身份 {{ row.identity_score }} 分 / 结构 {{ row.structure_score }} 分
            </div>
            <div v-if="row.score_details?.length" class="d-flex flex-wrap ga-2 mt-1">
              <span v-for="([label, points], i) in row.score_details" :key="i" class="text-caption">
                {{ label }} <b :class="points < 0 ? 'text-error' : 'text-primary'">{{ points > 0 ? '+' : '' }}{{ points }}</b>
              </span>
            </div>
            <div v-else class="text-caption">{{ row.evidence?.join('、') || '旧记录未保存评分明细' }}</div>
          </section>
          <h4 class="mt-4 mb-2">查询过程</h4>
          <VTable density="compact" class="diagnostics-table">
            <thead>
              <tr>
                <th>查询词</th>
                <th>模式</th>
                <th>年份</th>
                <th>结果</th>
                <th>详情</th>
                <th>请求</th>
                <th>说明</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(attempt, index) in diagnostics.attempts" :key="index">
                <td>{{ attempt.query }}</td>
                <td>
                  {{ queryModes[attempt.mode] || attempt.mode }}
                  <div class="text-caption">{{ queryStages[attempt.stage] || (attempt.raw_fallback ? 'TMDB 原始' : '') }}</div>
                </td>
                <td>{{ attempt.query_year === null ? '不限' : attempt.query_year || '-' }}</td>
                <td>{{ attempt.result_count }}</td>
                <td>{{ attempt.hydrated_count }}</td>
                <td>{{ attempt.request_count }}</td>
                <td class="error-cell">{{ attempt.error || (attempt.limit_reached ? '已达候选详情上限' : '-') }}</td>
              </tr>
            </tbody>
          </VTable>
        </VCardText>
      </VCard>
    </VDialog>

    <VSnackbar v-model="snackbar.show" :color="snackbar.color" timeout="3500">
      {{ snackbar.text }}
    </VSnackbar>

    <VTooltip text="插件设置" location="start">
      <template #activator="{ props: tooltipProps }">
        <VBtn
          v-bind="tooltipProps"
          icon="mdi-cog-outline"
          color="primary"
          elevation="4"
          class="settings-fab"
          aria-label="插件设置"
          @click="emit('switch')"
        />
      </template>
    </VTooltip>
  </div>
</template>

<style scoped>
.page-root {
  min-width: 0;
  padding-bottom: 72px;
}

.page-toolbar {
  position: sticky;
  top: 0;
  z-index: 10;
  background: rgb(var(--v-theme-surface));
}

.settings-fab {
  position: fixed;
  right: 22px;
  bottom: 22px;
  z-index: 20;
}

.history-tools {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 16px;
}

.search-row,
.filter-row,
.row-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.search-row {
  flex: 1 1 420px;
  max-width: 680px;
}

.filter-row {
  flex: 1 1 auto;
  justify-content: flex-end;
  flex-wrap: wrap;
}

.category-select {
  width: 150px;
  flex: 0 0 150px;
}

.result-count {
  min-width: 76px;
  text-align: right;
}

.history-table {
  border-top: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
}

.title-cell {
  min-width: 0;
  padding-block: 6px;
}

.managed-table :deep(table) {
  min-width: 1328px;
  table-layout: fixed;
}

.managed-table :deep(th) {
  white-space: nowrap;
}

.managed-table :deep(td) {
  white-space: normal;
  overflow-wrap: anywhere;
}

.managed-title-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 32px;
  align-items: center;
  gap: 8px;
}

.managed-title-copy {
  overflow: hidden;
}

.managed-recheck {
  display: inline-flex;
  width: 32px;
  height: 32px;
}

.row-actions {
  justify-content: flex-end;
  min-width: 36px;
}

.supplement-status {
  margin: 12px 16px 0;
}

.diagnostics-title {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.diagnostics-table {
  overflow-x: auto;
}

.score-item {
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
  overflow-wrap: anywhere;
}

.error-cell {
  min-width: 180px;
  white-space: normal;
  overflow-wrap: anywhere;
}

@media (max-width: 720px) {
  .history-tools {
    align-items: stretch;
    padding: 12px;
  }

  .search-row,
  .filter-row {
    width: 100%;
  }

  .filter-row {
    justify-content: flex-start;
  }

  .category-select {
    flex: 1 1 140px;
  }

  .result-count {
    margin-left: auto;
  }
}
</style>
