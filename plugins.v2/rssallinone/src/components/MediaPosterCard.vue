<script setup>
import { computed } from 'vue'

const props = defineProps({
  item: { type: Object, required: true },
  mode: { type: String, default: 'qb' },
  selected: Boolean,
  busy: Boolean,
  analysisTask: { type: Object, default: null },
})

const emit = defineEmits(['toggle', 'refresh', 'edit', 'delete', 'mark-unidentified', 'analyze'])

const details = computed(() => props.item.details || {})
const analysisId = computed(() => (props.mode === 'qb' ? props.item.media_id : props.item.id) || '')
const analysisRunning = computed(() => ['running', 'queued'].includes(props.analysisTask?.state))
const sha1Badge = computed(() => {
  const stage = details.value.sha1_status || {}
  const message = { ready: '计算完成', failed: '计算失败' }[stage.state] || '尚未计算完成'
  const count = stage.total ? `（${stage.completed || 0}/${stage.total} 个文件）` : ''
  const running = analysisRunning.value
    && props.analysisTask?.result?.media_id === analysisId.value
    && props.analysisTask?.result?.kind === 'sha1'
  const disabled = !analysisId.value || props.busy || analysisRunning.value || props.item.state === 'importing'
  const tooltip = `SHA1：${message}${count}${stage.failed ? `；失败 ${stage.failed}` : ''}${stage.skipped
    ? `；库存已存在，跳过 ${stage.skipped}` : ''}${stage.error ? `；${stage.error}` : ''}`
  return {
    running, disabled,
    color: { ready: 'success', failed: 'error' }[stage.state] || 'neutral',
    tooltip: running
      ? `SHA1：正在逐文件计算（${props.analysisTask?.processed || 0}/${props.analysisTask?.total || stage.total || 0}）`
      : `${tooltip}${disabled ? '' : '；点击计算，已有结果直接复用'}`,
  }
})
const analysisBadges = computed(() => {
  const analysis = details.value.media_analysis || {}
  return [['metadata', 'M', '媒体信息'], ['intro', 'I', '片头']].map(([key, letter, name]) => {
    const stage = analysis[key] || {}
    const state = key === 'intro' && mediaType.value === 'movie' ? 'not_applicable' : stage.state
    const message = {
      ready: '提取成功',
      failed: '提取失败',
      not_applicable: '电影无需提取片头',
      disabled: '未启用片头检测',
      no_intro: '检测完成，存在未匹配到片头的文件',
      pending: key === 'intro' ? '等待分析或尚未匹配到片头' : '等待提取或尚未全部完成',
    }[state] || '尚未提取'
    const count = stage.total && !['not_applicable', 'disabled'].includes(state)
      ? `（${stage.completed || 0}/${stage.total} 个文件）` : ''
    const progress = key === 'intro' && count
      ? `已检测 ${stage.completed || 0}/${stage.total} · 匹配 ${stage.matched || 0} · 未匹配 ${stage.unmatched || 0}`
      : ''
    const tooltip = `${name}：${progress
      ? `${progress}${['ready', 'no_intro'].includes(state) ? '' : `；${message}`}`
      : `${message}${count}`}${stage.error ? `；${stage.error}` : ''}`
    const running = analysisRunning.value
      && props.analysisTask?.result?.media_id === analysisId.value
      && props.analysisTask?.result?.kind === key
    const disabled = !analysisId.value || props.busy || analysisRunning.value
      || props.item.state === 'importing' || analysis.enabled === false
      || (key === 'intro' && ['not_applicable', 'disabled'].includes(state))
    return {
      key, letter, tooltip, running, disabled,
      actionTooltip: running ? `${name}：正在逐文件提取` : `${tooltip}${disabled ? '' : '；点击重新提取'}`,
      color: state === 'ready' ? 'success' : state === 'failed' ? 'error' : 'neutral',
    }
  })
})
const yearBadge = computed(() => {
  const check = props.item.year_check || {}
  const source = (check.source_years || []).join('、') || '未识别'
  const target = check.expected_year || '未识别'
  const season = check.season === null || check.season === undefined ? '' : `第 ${check.season} 季`
  const result = { match: '一致', mismatch: '不一致', unknown: '无法核对' }[check.state] || '无法核对'
  return {
    color: { match: 'success', mismatch: 'error' }[check.state] || 'neutral',
    tooltip: `年份${result}：文件 ${source} / ${season ? `${season} ` : ''}识别 ${target}${check.total > 1
      ? `；一致 ${check.matched || 0} · 不一致 ${check.mismatched || 0} · 未知 ${check.unknown || 0}` : ''}`,
  }
})
const showEpisodeBadge = computed(() => ['tv', 'series', '电视剧', '剧集'].includes(mediaType.value))
const episodeBadge = computed(() => {
  const check = props.item.episode_check || {}
  const local = check.local_count ?? '未知'
  const target = check.tmdb_count ?? '未知'
  const result = { match: '一致', mismatch: '不一致' }[check.state] || '无法核对'
  return {
    color: { match: 'success', mismatch: 'error' }[check.state] || 'neutral',
    tooltip: `集数${result}：本地 ${local} 集 / TMDB ${target} 集`,
  }
})
const inventory = computed(() => details.value.inventory || {})
const media = computed(() => details.value.media || {})
const override = computed(() => details.value.manual_override || {})
const title = computed(() => props.item.media_title || props.item.title || props.item.source_name || props.item.name || '未识别')
const sourceName = computed(() => props.item.source_name || props.item.name || '')
const poster = computed(() => props.item.poster || media.value.poster_path || media.value.poster || '')
const sourceUrl = computed(() => {
  const value = props.item.comment_url
    || props.item.source_url_masked
    || details.value.rss_source?.detail_url_masked
    || details.value.comment_url
    || details.value.source_url
    || ''
  return usableSourceUrl(value)
})
const mediaType = computed(() => props.item.media_type || override.value.media_type || '')
const tmdbUrl = computed(() => {
  const tmdbId = Number(props.item.tmdb_id || override.value.tmdb_id || 0)
  if (!tmdbId) return ''
  return `https://www.themoviedb.org/${mediaType.value === 'movie' ? 'movie' : 'tv'}/${tmdbId}`
})
const totalFiles = computed(() => Number(inventory.value.total_files ?? inventory.value.total ?? 0))
const existsCount = computed(() => Number(inventory.value.exists_count ?? inventory.value.exists ?? 0))
const customization = computed(() => {
  if (props.item.card_summary) return props.item.card_summary.customizations.join('@')
  const expected = details.value.inventory_plan?.expected_files || []
  return [...new Set(expected.map(file => file.recognition?.customization).filter(Boolean))].join('@')
})
const customizationLabel = computed(() => customization.value.replaceAll('@', '@\u200b'))
const resourceTokens = computed(() => {
  if (props.item.card_summary) return props.item.card_summary.resource_tokens
  const expected = details.value.inventory_plan?.expected_files || []
  return [...new Set(expected.flatMap(file => file.recognition?.resource_tokens || []).filter(Boolean))]
})
const resolution = computed(() => resourceTokens.value.find(value => /^\d{3,4}p$/i.test(value)) || '')
const mediaCategory = computed(() => props.item.media_category || props.item.card_summary?.media_category || details.value.path_plan?.category || props.item.category || '')
const plannedName = computed(() => props.item.card_summary?.expected_directory || details.value.inventory_plan?.expected_directory || props.item.target_name || '')
const sizeText = computed(() => formatSize(Number(props.item.size || details.value.torrent?.size || 0)))
const isImported = computed(() => props.mode === 'imported')
const inventoryCompared = computed(() => isImported.value
  && inventory.value.refresh_mode === 'saved_file_mappings'
  && Boolean(inventory.value.refreshed_at))
const showInventory = computed(() => !isImported.value || inventoryCompared.value)
const inventoryComplete = computed(() => {
  if (!inventoryCompared.value || totalFiles.value <= 0) return false
  const folderStatus = inventory.value.folder_status || inventory.value.folder?.status || ''
  const folderExists = folderStatus === 'exists'
    || ['exists', 'partial'].includes(props.item.inventory_state)
  return folderExists && existsCount.value === totalFiles.value
})
const inventoryIncomplete = computed(() => {
  if (!inventoryCompared.value || totalFiles.value <= 0) return false
  const folderStatus = inventory.value.folder_status || inventory.value.folder?.status || ''
  const folderExists = folderStatus === 'exists'
    || ['exists', 'partial'].includes(props.item.inventory_state)
  return !folderExists || existsCount.value < totalFiles.value
})
const showDelete = computed(() => props.mode === 'pending')
const showEdit = computed(() => !isImported.value)
const showMarkUnidentified = computed(() => props.mode === 'qb'
  ? ['identified', 'error'].includes(props.item.recognition_state)
  : ['identified', 'existing', 'rolled_back'].includes(props.item.state))
const isRolledBack = computed(() => props.item.state !== 'unidentified'
  && (Boolean(props.item.rolled_back) || props.item.state === 'rolled_back'))
const failureMessage = computed(() => {
  const message = String(props.item.failure_message || props.item.recognition_error || '入库失败')
  if (/云端同路径文件(?:大小|\s*SHA1)\s*不一致|云端目标已存在|云盘中已存在/.test(message)) {
    return '云盘中已存在'
  }
  return message
})
const hasFailureMarker = computed(() => !isRolledBack.value && Boolean(
  props.item.failure_message || props.item.recognition_error,
))
const siteLabels = computed(() => details.value.site_labels || details.value.manual_labels || {})
const siteLabelFailure = computed(() => siteLabels.value.status === 'failed'
  ? String(siteLabels.value.reason || '站点标签获取失败，国配或特效标签可能缺失')
  : '')
const status = computed(() => {
  if (props.mode === 'qb') {
    if (props.item.recognition_state === 'unidentified') return { text: '未识别', color: 'error' }
    if (props.item.inventory_state === 'exists') return { text: '已存在', color: 'success' }
    if (details.value.import_control?.import_enabled === false) return { text: '仅下载', color: 'orange' }
    return { text: '待入库', color: 'info' }
  }
  const state = props.item.state || ''
  return {
    recognized: { text: '已识别', color: 'info' },
    identified: { text: '已识别', color: 'info' },
    existing: { text: '已存在', color: 'success' },
    imported: { text: '已入库', color: 'success' },
    rolled_back: { text: '已识别', color: 'info' },
    unidentified: { text: '未识别', color: 'error' },
    pending: { text: '待入库', color: 'purple' },
    pending_import: { text: '待入库', color: 'purple' },
  }[state] || { text: '待入库', color: 'info' }
})
const inventoryText = computed(() => {
  const folderStatus = inventory.value.folder_status || inventory.value.folder?.status || ''
  if (folderStatus === 'ambiguous' || props.item.inventory_state === 'ambiguous') return '目录冲突'
  if (folderStatus === 'exists' || ['exists', 'partial'].includes(props.item.inventory_state)) {
    return `目录已存在（${existsCount.value}/${totalFiles.value}）`
  }
  return `目录未建立${totalFiles.value ? `（0/${totalFiles.value}）` : ''}`
})
const inventoryClass = computed(() => {
  if (inventoryText.value === '目录冲突') return 'inventory-warning'
  if (inventoryIncomplete.value) return 'inventory-missing'
  if (inventoryComplete.value) return 'inventory-complete'
  return inventoryText.value.startsWith('目录已存在') ? 'inventory-ok' : 'inventory-missing'
})

function formatSize(bytes) {
  if (!bytes) return ''
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let value = bytes
  let unit = 0
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024
    unit += 1
  }
  return `${value.toFixed(unit >= 3 ? 2 : 1)} ${units[unit]}`
}

function openLink(url) {
  if (url) window.open(url, '_blank', 'noopener,noreferrer')
}

function usableSourceUrl(value) {
  const text = String(value || '').trim()
  if (!/^https?:\/\//i.test(text)) return ''
  try {
    const url = new URL(text)
    url.username = ''
    url.password = ''
    for (const [key, itemValue] of [...url.searchParams.entries()]) {
      if (itemValue.includes('***')) url.searchParams.delete(key)
    }
    return url.toString()
  } catch {
    return ''
  }
}
</script>

<template>
  <VCard
    class="media-poster-card"
    :class="{ selected, 'inventory-incomplete': inventoryIncomplete }"
    elevation="0"
    @click="emit('toggle', item)"
  >
    <div class="poster-area">
      <VImg v-if="poster" :src="poster" cover class="poster-image">
        <template #error>
          <div class="poster-placeholder"><VIcon icon="mdi-broken-image" size="42" /></div>
        </template>
      </VImg>
      <div v-else class="poster-placeholder">
        <VIcon :icon="item.recognition_state === 'unidentified' ? 'mdi-broken-image' : 'mdi-movie-open-outline'" size="42" />
      </div>

      <div class="poster-left-actions" @click.stop>
        <VTooltip v-if="isRolledBack" text="已回退">
          <template #activator="{ props: tooltipProps }">
            <span v-bind="tooltipProps" class="corner-badge rollback">R</span>
          </template>
        </VTooltip>
        <VTooltip v-if="hasFailureMarker" :text="failureMessage">
          <template #activator="{ props: tooltipProps }">
            <span v-bind="tooltipProps" class="corner-badge failure">!</span>
          </template>
        </VTooltip>
        <VTooltip :text="sourceUrl ? '打开来源页面' : '未获取到来源链接'">
          <template #activator="{ props: tooltipProps }">
            <span v-bind="tooltipProps">
              <button type="button" class="corner-badge source" :class="{ 'link-unavailable': !sourceUrl }"
                :disabled="!sourceUrl" :aria-label="sourceUrl ? '打开来源页面' : '未获取到来源链接'"
                @click="openLink(sourceUrl)">P</button>
            </span>
          </template>
        </VTooltip>
        <VTooltip :text="tmdbUrl ? '打开 TMDB' : '未获取到 TMDB 链接'">
          <template #activator="{ props: tooltipProps }">
            <span v-bind="tooltipProps">
              <button type="button" class="corner-badge tmdb" :class="{ 'link-unavailable': !tmdbUrl }"
                :disabled="!tmdbUrl" :aria-label="tmdbUrl ? '打开 TMDB' : '未获取到 TMDB 链接'"
                @click="openLink(tmdbUrl)">T</button>
            </span>
          </template>
        </VTooltip>
      </div>

      <div class="poster-right-actions" @click.stop>
        <VTooltip v-if="showDelete" text="删除插件记录">
          <template #activator="{ props: tooltipProps }">
            <VBtn v-bind="tooltipProps" icon="mdi-close" size="x-small" class="poster-action" :disabled="busy" @click="emit('delete', item)" />
          </template>
        </VTooltip>
        <VTooltip text="刷新">
          <template #activator="{ props: tooltipProps }">
            <VBtn v-bind="tooltipProps" icon="mdi-refresh" size="x-small" class="poster-action" :loading="busy" @click="emit('refresh', item)" />
          </template>
        </VTooltip>
        <VTooltip v-if="showEdit" text="人工识别">
          <template #activator="{ props: tooltipProps }">
            <VBtn v-bind="tooltipProps" icon="mdi-pencil" size="x-small" class="poster-action" :disabled="busy" @click="emit('edit', item)" />
          </template>
        </VTooltip>
        <VTooltip v-if="showMarkUnidentified" text="移入未识别">
          <template #activator="{ props: tooltipProps }">
            <VBtn v-bind="tooltipProps" icon="mdi-help-circle-outline" size="x-small" class="poster-action" aria-label="移入未识别" :disabled="busy" @click="emit('mark-unidentified', item)" />
          </template>
        </VTooltip>
      </div>

      <div class="poster-analysis-badges" @click.stop>
        <VTooltip :text="sha1Badge.tooltip" location="top">
          <template #activator="{ props: tooltipProps }">
            <span v-bind="tooltipProps">
              <button type="button" :aria-label="sha1Badge.tooltip" :aria-busy="sha1Badge.running"
                :disabled="sha1Badge.disabled"
                :class="['corner-badge', 'analysis-badge', `analysis-${sha1Badge.color}`]"
                @click="emit('analyze', item, 'sha1')">
                <VProgressCircular v-if="sha1Badge.running" indeterminate :size="16" :width="2" />
                <template v-else>S</template>
              </button>
            </span>
          </template>
        </VTooltip>
        <VTooltip v-for="badge in analysisBadges" :key="badge.letter" :text="badge.actionTooltip" location="top">
          <template #activator="{ props: tooltipProps }">
            <span v-bind="tooltipProps">
              <button type="button" :aria-label="badge.actionTooltip" :aria-busy="badge.running"
                :disabled="badge.disabled"
                :class="['corner-badge', 'analysis-badge', `analysis-${badge.color}`]"
                @click="emit('analyze', item, badge.key)">
                <VProgressCircular v-if="badge.running" indeterminate :size="16" :width="2" />
                <template v-else>{{ badge.letter }}</template>
              </button>
            </span>
          </template>
        </VTooltip>
      </div>

      <div class="poster-reference-badges" @click.stop>
        <VTooltip v-if="showEpisodeBadge" :text="episodeBadge.tooltip" location="top">
          <template #activator="{ props: tooltipProps }">
            <span v-bind="tooltipProps" role="img" tabindex="0" :aria-label="episodeBadge.tooltip"
              :class="['corner-badge', 'poster-episode-badge', `analysis-${episodeBadge.color}`]">E</span>
          </template>
        </VTooltip>

        <VTooltip :text="yearBadge.tooltip" location="top">
          <template #activator="{ props: tooltipProps }">
            <span v-bind="tooltipProps" tabindex="0" :aria-label="yearBadge.tooltip"
              :class="['corner-badge', 'poster-year-badge', `analysis-${yearBadge.color}`]">Y</span>
          </template>
        </VTooltip>
      </div>

      <VChip v-if="Number(details.version_count || 0) > 1" class="version-chip"
        :class="{ 'above-episode-badge': showEpisodeBadge }" size="x-small" color="info">
        {{ details.version_count }}in1
      </VChip>
    </div>

    <VCardText class="card-body">
      <div class="title-slot">
        <VTooltip :text="title">
          <template #activator="{ props: tooltipProps }">
            <h3 v-bind="tooltipProps">{{ title }}</h3>
          </template>
        </VTooltip>
      </div>
      <div class="tags-slot">
        <div class="chip-row">
          <VChip size="x-small" variant="flat" :class="['info-chip', 'status-chip', `tag-${status.color}`]">{{ status.text }}</VChip>
          <VChip v-if="mediaType !== 'movie' && item.season !== null && item.season !== undefined" size="x-small" variant="flat" class="info-chip season-chip">
            {{ Number(item.season) === 0 ? '特别篇(S00)' : `第${Number(item.season)}季` }}
          </VChip>
          <VChip v-if="resolution" size="x-small" variant="flat" class="info-chip resolution-chip">{{ resolution }}</VChip>
          <VChip v-if="mediaCategory" size="x-small" variant="flat" class="info-chip category-chip">{{ mediaCategory }}</VChip>
          <VTooltip v-if="customization" :text="customization">
            <template #activator="{ props: tooltipProps }">
              <VChip
                v-bind="tooltipProps"
                size="x-small"
                variant="flat"
                :class="['info-chip', 'customization-chip', { 'customization-chip-long': customization.length > 12 }]"
              >{{ customizationLabel }}</VChip>
            </template>
          </VTooltip>
          <VChip v-if="inventoryIncomplete" size="x-small" variant="flat" class="info-chip inventory-incomplete-chip">
            库存不完整
          </VChip>
        </div>
      </div>
      <VTooltip v-if="siteLabelFailure" :text="siteLabelFailure">
        <template #activator="{ props: tooltipProps }">
          <div v-bind="tooltipProps" class="site-label-warning" role="status" tabindex="0" :aria-label="`标签获取失败：${siteLabelFailure}`">
            <VIcon icon="mdi-alert-outline" size="15" />
            <span>标签获取失败</span>
          </div>
        </template>
      </VTooltip>
      <div v-if="sourceName" class="source-slot">
        <VTooltip :text="sourceName">
          <template #activator="{ props: tooltipProps }">
            <p v-bind="tooltipProps" class="source-name">源: {{ sourceName }}</p>
          </template>
        </VTooltip>
      </div>
      <div v-if="sizeText" class="size-slot">
        <span class="size-label">大小: {{ sizeText }}</span>
      </div>
      <div v-if="plannedName" class="destination-block">
        <div class="target-slot">
          <VTooltip v-if="item.recognition_state !== 'unidentified'" :text="plannedName">
            <template #activator="{ props: tooltipProps }">
              <p v-bind="tooltipProps" class="target-name">{{ plannedName }}</p>
            </template>
          </VTooltip>
        </div>
        <div v-if="showInventory" class="inventory-slot">
          <p class="inventory-line" :class="inventoryClass">{{ inventoryText }}</p>
        </div>
      </div>
    </VCardText>
  </VCard>
</template>

<style scoped>
.media-poster-card {
  display: flex;
  height: auto;
  flex-direction: column;
  overflow: hidden;
  border: 3px solid transparent;
  border-radius: 8px;
  background: rgb(var(--v-theme-surface));
  cursor: pointer;
  box-shadow: inset 0 0 0 1px rgba(var(--v-border-color), 0.55);
  transition: border-color 150ms ease, box-shadow 150ms ease, transform 150ms ease;
}

.media-poster-card:hover { transform: translateY(-2px); }
.media-poster-card.inventory-incomplete {
  border-color: #dc2626;
  box-shadow: 0 0 0 2px rgba(220,38,38,.42), 0 8px 20px rgba(127,29,29,.2);
}
.media-poster-card.selected {
  border-color: #22d3ee;
  box-shadow: 0 0 0 3px rgba(34,211,238,.48), 0 8px 22px rgba(8,145,178,.24);
}

.poster-area { position: relative; aspect-ratio: 2 / 3; background: #111722; container-type: inline-size; }
.poster-image, .poster-placeholder { width: 100%; height: 100%; }
.poster-placeholder { display: grid; place-items: center; color: rgba(255,255,255,.45); }
.poster-left-actions, .poster-right-actions { position: absolute; top: 10px; z-index: 2; display: flex; gap: 7px; }
.poster-left-actions { left: 10px; }
.poster-right-actions { right: 10px; flex-direction: column; }
.corner-badge { display: grid; width: 30px; height: 30px; place-items: center; border: 0; border-radius: 5px; color: #fff; font-weight: 800; line-height: 1; box-shadow: 0 2px 8px rgba(0,0,0,.32); }
button.corner-badge { cursor: pointer; }
.rollback { background: #8456e8; }
.failure { background: #df3c4f; }
.source { background: #f29a2e; }
.tmdb { background: #20b7cf; }
.link-unavailable { background: #6b7280; cursor: default !important; }
.source:focus-visible, .tmdb:focus-visible { outline: 2px solid #fff; outline-offset: 2px; }
.source:enabled:active, .tmdb:enabled:active { transform: scale(.97); }
.poster-analysis-badges { position: absolute; left: 10px; bottom: 10px; z-index: 2; display: flex; gap: 7px; }
.analysis-success { background: #15803d; }
.analysis-error { background: #dc2626; }
.analysis-neutral { background: #6b7280; }
.analysis-badge:focus-visible { outline: 2px solid #fff; outline-offset: 2px; }
.analysis-badge:enabled:active { transform: scale(.97); }
.analysis-badge:disabled { cursor: default; }
.poster-reference-badges { position: absolute; right: 10px; bottom: 10px; z-index: 2; display: flex; flex-direction: column; gap: 7px; }
.poster-year-badge:focus-visible, .poster-episode-badge:focus-visible { outline: 2px solid #fff; outline-offset: 2px; }
@container (max-width: 170px) {
  .poster-analysis-badges { left: 8px; bottom: 8px; gap: 4px; }
  .poster-analysis-badges .corner-badge, .poster-year-badge, .poster-episode-badge { width: 26px; height: 26px; }
  .poster-reference-badges { right: 8px; bottom: 8px; gap: 8px; }
}
.poster-action { background: rgba(5,10,15,.78) !important; color: #fff !important; border-radius: 5px !important; }
.version-chip { position: absolute; right: 10px; bottom: 48px; }
.version-chip.above-episode-badge { bottom: 85px; }
.card-body {
  display: flex;
  flex: 0 0 auto;
  flex-direction: column;
  padding: 12px 14px 14px;
}
.title-slot,
.tags-slot,
.source-slot,
.size-slot,
.target-slot,
.inventory-slot {
  min-width: 0;
  overflow: hidden;
}
.title-slot {
  display: flex;
  max-height: 42px;
  flex: 0 0 auto;
  align-items: flex-start;
}
.card-body h3 { display: -webkit-box; margin: 0; overflow: hidden; -webkit-box-orient: vertical; -webkit-line-clamp: 2; font-size: 1rem; line-height: 1.3; }
.tags-slot {
  max-height: 104px;
  flex: 0 0 auto;
  margin-top: 4px;
}
.chip-row { display: flex; min-width: 0; max-height: 104px; flex-wrap: wrap; align-items: flex-start; gap: 5px; overflow: hidden; }
.info-chip {
  width: fit-content;
  max-width: 100%;
  height: auto !important;
  min-height: 22px;
  padding: 2px 6px !important;
  border: 1px solid !important;
  border-radius: 4px !important;
  font-size: 11px !important;
  font-weight: 600 !important;
  letter-spacing: 0 !important;
  white-space: normal !important;
  overflow: hidden;
}
.info-chip :deep(.v-chip__content) { display: block; max-width: 100%; line-height: 16px; white-space: normal; overflow-wrap: anywhere; }
.tag-info { border-color: rgba(59,130,246,.30) !important; background: rgba(59,130,246,.20) !important; color: #60a5fa !important; }
.tag-success { border-color: rgba(34,197,94,.30) !important; background: rgba(34,197,94,.20) !important; color: #4ade80 !important; }
.tag-error { border-color: rgba(220,38,38,.30) !important; background: rgba(220,38,38,.20) !important; color: #f87171 !important; }
.tag-orange { border-color: rgba(249,115,22,.30) !important; background: rgba(249,115,22,.20) !important; color: #fb923c !important; }
.tag-purple, .season-chip { border-color: rgba(124,58,237,.30) !important; background: rgba(124,58,237,.20) !important; color: #a78bfa !important; }
.resolution-chip { border-color: rgba(8,145,178,.30) !important; background: rgba(8,145,178,.20) !important; color: #22d3ee !important; }
.category-chip { border-color: rgba(139,92,246,.30) !important; background: rgba(139,92,246,.20) !important; color: #a78bfa !important; }
.customization-chip { width: fit-content; max-width: 100%; border-color: rgba(13,148,136,.45) !important; background: rgba(13,148,136,.25) !important; color: #5eead4 !important; }
.customization-chip-long { width: 100%; flex-basis: 100%; }
.customization-chip :deep(.v-chip__content) { display: -webkit-box; overflow: hidden; -webkit-box-orient: vertical; -webkit-line-clamp: 2; }
.inventory-incomplete-chip { border-color: #b91c1c !important; background: #dc2626 !important; color: #fff !important; }
.site-label-warning {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 4px;
  margin-top: 6px;
  color: rgb(var(--v-theme-warning));
  font-size: 12px;
  line-height: 18px;
  overflow-wrap: anywhere;
}
.site-label-warning .v-icon { flex: 0 0 auto; }
.source-name, .target-name, .inventory-line { margin: 0; overflow-wrap: anywhere; }
.source-name,
.target-name {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
}
.source-slot {
  max-height: 54px;
  margin-top: 8px;
}
.source-name { color: rgba(var(--v-theme-on-surface), .58); font-size: .78rem; line-height: 1.4; -webkit-line-clamp: 3; }
.size-slot {
  display: flex;
  align-items: flex-start;
  margin-top: 6px;
}
.size-label { width: fit-content; max-width: 100%; padding: 2px 6px; border: 1px solid #4b5563; border-radius: 4px; background: #374151; color: #fff; font-size: 11px; font-weight: 600; overflow-wrap: anywhere; }
.destination-block {
  min-width: 0;
  margin-top: 8px;
}
.target-slot {
  max-height: 58px;
}
.target-name { color: rgb(var(--v-theme-info)); font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: .78rem; line-height: 1.4; -webkit-line-clamp: 3; }
.inventory-slot {
  display: flex;
  align-items: flex-start;
  margin-top: 4px;
}
.inventory-line { overflow: hidden; font-size: .78rem; font-weight: 600; text-overflow: ellipsis; white-space: nowrap; }
.inventory-complete { width: fit-content; padding: 2px 6px; border: 1px solid #15803d; border-radius: 4px; background: #16a34a; color: #fff; }
.inventory-ok { color: rgb(var(--v-theme-success)); }
.inventory-missing { color: rgb(var(--v-theme-error)); }
.inventory-warning { color: rgb(var(--v-theme-warning)); }
</style>
