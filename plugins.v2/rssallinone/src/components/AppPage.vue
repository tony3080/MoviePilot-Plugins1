<script setup>
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import RssTaskEditor from './RssTaskEditor.vue'
import MediaPosterCard from './MediaPosterCard.vue'
import ManualIdentifyDialog from './ManualIdentifyDialog.vue'
import FileManagerBrowser from './FileManagerBrowser.vue'
import CardPagination from './CardPagination.vue'

const props = defineProps({
  api: {
    type: Object,
    default: () => ({}),
  },
})

const activeTab = ref('overview')
const vtTab = ref('rss_tasks')
const loading = ref(false)
const errorMessage = ref('')
const successMessage = ref('')
const overview = ref({ plugin: {}, counts: {}, capabilities: {} })
const rows = shallowRef([])
const total = ref(0)
const cardPage = ref(1)
const cardPageSize = 30
const mediaStateCounts = ref({})
const qbViewCounts = ref({})
const rssTasks = ref([])
const allQbDownloaders = ref([])
const siteIdentities = ref([])
const categoryOptions = ref([])
const selectedKeys = ref([])
const itemBusyKey = ref('')
const batchAction = ref('')
const identifyDialog = ref(false)
const identifyItem = ref(null)
const mediaState = ref(readStoredView(
  'rssallinone.library-state',
  ['identified', 'unidentified', 'existing', 'pending', 'imported', 'rolled_back'],
  'identified',
))
const mediaType = ref('')
const mediaRssTaskIds = ref([])
const libraryMobileFiltersOpen = ref(false)
const qbDownloaders = ref([])
const qbDownloader = ref('')
const qbView = ref(readStoredView(
  'rssallinone.qb-view',
  ['existing', 'pending'],
  'pending',
))
const qbKeyword = ref('')
const qbMobileFiltersOpen = ref(false)
const qbTask = ref(null)
const analysisTask = ref(null)
const qbPresenceChecking = ref(false)
const rssTestingTaskId = ref('')
const rssRunningTaskId = ref('')
const manualRunningMode = ref('')
const manualStoppingTaskId = ref('')
const rssBackgroundTask = ref(null)
const rssControlLoading = ref(false)
const rssTestDialog = ref(false)
const rssTestResult = ref(null)
const pendingImport = ref({ running: false, batch: null, pending: 0, importing: 0, active_watches: 0 })
const pendingImportStarting = ref(false)
const pendingImportEndingWait = ref(false)
const catchupState = ref(null)
const scanState = ref(null)
const catchupBusy = ref(false)
const scanBusy = ref(false)
const clearingTasks = ref(false)
let qbPollTimer = null
let rssPollTimer = null
let pendingImportPollTimer = null
let analysisPollTimer = null
let disposed = false
let activeLoadId = 0

const tabs = [
  { title: '总览', value: 'overview', icon: 'mdi-view-dashboard-outline' },
  { title: '文件管理', value: 'files', icon: 'mdi-folder-multiple-outline' },
  { title: '入库管理', value: 'library', icon: 'mdi-database-import-outline' },
  { title: 'QB 管理', value: 'qb', icon: 'mdi-download-box-outline' },
  { title: 'VT+', value: 'vt', icon: 'mdi-rss-box' },
  { title: '后台任务', value: 'tasks', icon: 'mdi-progress-clock' },
]

const mediaHeaders = [
  { title: '标题', key: 'title', minWidth: 190 },
  { title: '状态', key: 'state', width: 120 },
  { title: '类型', key: 'media_type', width: 100 },
  { title: 'TMDB', key: 'tmdb_id', width: 100 },
  { title: '季', key: 'season', width: 70 },
  { title: '分类', key: 'category', width: 120 },
  { title: '更新时间', key: 'updated_at', minWidth: 170 },
]

const torrentHeaders = [
  { title: '识别结果', key: 'media_title', minWidth: 210 },
  { title: '源名称', key: 'name', minWidth: 250 },
  { title: '资源信息', key: 'resource_info', minWidth: 280 },
  { title: '库存', key: 'inventory_state', width: 110 },
  { title: '识别', key: 'recognition_state', width: 110 },
  { title: '下载状态', key: 'state', width: 120 },
  { title: '进度', key: 'progress', width: 100 },
  { title: '节点', key: 'downloader_id', width: 130 },
  { title: '分类', key: 'category', width: 110 },
  { title: '双阶段映射', key: 'mapping_summary', width: 150 },
  { title: '库存路径', key: 'target_name', minWidth: 280 },
  { title: '硬链接路径', key: 'link_target', minWidth: 280 },
  { title: 'Hash', key: 'info_hash', width: 120 },
]

const rssHistoryHeaders = [
  { title: '标题', key: 'title', minWidth: 220 },
  { title: '任务', key: 'task_id', width: 150 },
  { title: '状态', key: 'status', width: 120 },
  { title: '原因', key: 'reason', minWidth: 220 },
  { title: '时间', key: 'updated_at', minWidth: 170 },
]

const rssTestHeaders = [
  { title: '状态', key: 'status', width: 130 },
  { title: '标题', key: 'title', minWidth: 300 },
  { title: '种子 ID', key: 'torrent_id', width: 100 },
  { title: '发布时间', key: 'published', minWidth: 180 },
  { title: '种子链接', key: 'enclosure_url_masked', minWidth: 300 },
  { title: '详情链接', key: 'detail_url_masked', minWidth: 300 },
  { title: '原因', key: 'reason', minWidth: 220 },
]

const siteHeaders = [
  { title: '站点', key: 'name', minWidth: 180 },
  { title: '地址', key: 'domain', minWidth: 260 },
  { title: '认证方式', key: 'auth_mode', width: 120 },
  { title: '启用', key: 'enabled', width: 90 },
  { title: '状态', key: 'ready', width: 100 },
]

const taskHeaders = [
  { title: '任务类型', key: 'task_type_text', minWidth: 160 },
  { title: '任务名称', key: 'task_name_text', minWidth: 180 },
  { title: '状态', key: 'state_text', width: 110 },
  { title: '当前项目', key: 'current_item', minWidth: 180 },
  { title: '进度', key: 'progress_text', width: 120 },
  { title: '结果 / 错误', key: 'result_text', minWidth: 260 },
  { title: '更新时间', key: 'updated_at', minWidth: 170 },
]

const capabilityNameLabels = {
  moviepilot: 'MoviePilot 本机能力',
  qbittorrent: 'qBittorrent 下载器',
  clouddrive: 'CloudDrive2 上传监控',
  catchup: 'Emby 追更控制',
  scanner: 'SA 扫库控制',
  rss_reader: 'RSS 读取与推送',
  local_inventory: '本地库存检查',
  hardlink_import: '硬链接入库',
}

const capabilityPhaseLabels = {
  current_instance: '当前 MoviePilot 实例',
  host_runtime: '使用 MoviePilot 内置能力',
  enqueue: '读取 RSS 并推送 qB',
  moviepilot_media_type_layout: '按 MoviePilot 类型规划目录',
  upload_monitoring: '监控 CloudDrive2 上传状态',
  connection_pending: '等待连接配置',
  batch_switch_guard: '入库批次开关保护',
  refresh_callback_restore: '扫库回调后恢复开关',
  manual_and_cd2_monitored_queue: '手动及 CD2 监控入库队列',
  local_os_link: '本机文件系统硬链接',
  completion_lifecycle: '下载完成回调闭环',
  runtime_error: '运行异常',
}

const taskTypeLabels = {
  rss_run: 'RSS 任务执行',
  qb_refresh: 'QB 刷新识别',
  file_batch_recognition: '文件批量识别',
  manual_local_init: '手动添加本地初始化',
  media_analysis: '媒体分析',
}

const taskStateLabels = {
  queued: '排队中',
  running: '运行中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

const capabilityRows = computed(() => Object.entries(
  overview.value.capabilities || {},
).map(([name, value]) => ({
  key: name,
  name: capabilityNameLabels[name] || name,
  ready: Boolean(value?.ready),
  phase: capabilityPhaseLabels[value?.phase || value?.mode]
    || value?.phase
    || value?.mode
    || '-',
})))

const qbRefreshing = computed(() => ['queued', 'running'].includes(qbTask.value?.state))
const rssEnabled = computed(() => overview.value.plugin?.rss_enabled !== false)
const pendingImportState = computed(() => pendingImport.value?.batch?.state || '')
const pendingImportActive = computed(() => Boolean(pendingImport.value?.running))
const pendingImportStateText = computed(() => ({
  starting: '正在关闭外部开关',
  running: '正在处理',
  paused_risk: '风控暂停',
  waiting_scan_callback: '等待 Emby 扫库完成',
  restore_failed: '恢复开关失败',
}[pendingImportState.value] || (pendingImportActive.value ? '队列运行中' : '队列空闲')))
const rssTaskFilterOptions = computed(() => (rssTasks.value || []).map(task => ({
  title: `${task.config?.task_type === 'manual' ? '手动添加' : 'RSS'} · ${task.name || task.id}`,
  value: String(task.id || ''),
})).filter(item => item.value))
const mediaStateOptions = [
  { title: '已识别', value: 'identified' },
  { title: '未识别', value: 'unidentified' },
  { title: '已存在', value: 'existing' },
  { title: '待入库', value: 'pending' },
  { title: '已入库', value: 'imported' },
  { title: '已回退', value: 'rolled_back' },
]
const selectedItems = computed(() => rows.value.filter(
  item => selectedKeys.value.includes(itemKey(item)),
))
const selectedStates = computed(() => selectedItems.value.map(item => item.state || ''))
const selectionAllImported = computed(() => (
  selectedItems.value.length > 0
  && selectedStates.value.every(state => state === 'imported')
))
const selectionCanQueue = computed(() => (
  selectedItems.value.length > 0
  && selectedStates.value.every(state => ['identified', 'rolled_back'].includes(state))
))
const selectionCanImport = computed(() => (
  selectedItems.value.length > 0
  && selectedStates.value.every(state => ['identified', 'pending', 'rolled_back'].includes(state))
))
const selectionCanDeleteSource = computed(() => (
  selectedItems.value.length > 0
  && selectedStates.value.every(state => state !== 'imported')
))
const qbProgress = computed(() => {
  const processed = Number(qbTask.value?.processed || 0)
  const taskTotal = Number(qbTask.value?.total || 0)
  return taskTotal > 0 ? Math.round((processed / taskTotal) * 100) : 0
})

const inventoryLabels = {
  exists: '已存在',
  partial: '不完整',
  missing: '不存在',
  empty: '空资源',
  ambiguous: '目录冲突',
  unconfigured: '未配置',
  unavailable: '不可访问',
  unknown: '未知',
}

const recognitionLabels = {
  identified: '已识别',
  unidentified: '未识别',
  error: '失败',
  pending: '待识别',
}

const rssTestLabels = {
  ready: '可处理',
  filtered: '已过滤',
  missing_enclosure: '缺少种子链接',
  duplicate: '重复',
  invalid: '无效',
}

function unwrap(response) {
  return response?.data ?? response
}

function normalizeTaskRows(items) {
  return (items || []).map(item => {
    const firstResultError = (item.result?.errors || []).find(error => error?.message)?.message || ''
    const hasFailures = Number(item.failed || item.result?.failed || 0) > 0
      || Boolean(item.error_message || item.result?.errors?.length)
    const resultText = conciseTaskError(
      item.error_message || firstResultError || (hasFailures ? '存在失败项目' : '-'),
    )
    return {
      ...item,
      task_type_text: taskTypeLabels[item.task_type] || item.task_type || '未知任务',
      task_name_text: item.task_name || item.result?.task_name || '-',
      state_text: item.state === 'succeeded' && hasFailures
        ? '部分失败' : taskStateLabels[item.state] || item.state || '未知状态',
      current_item: item.current_item || '-',
      progress_text: `${item.processed || 0}/${item.total || 0}`,
      result_text: resultText || (hasFailures ? '存在失败项目' : '-'),
    }
  })
}

function taskStateColor(state) {
  return {
    queued: 'info',
    running: 'primary',
    succeeded: 'success',
    failed: 'error',
    cancelled: 'warning',
  }[state] || 'default'
}

function readStoredView(key, allowedValues, fallback) {
  try {
    const value = window.localStorage.getItem(key)
    return allowedValues.includes(value) ? value : fallback
  } catch {
    return fallback
  }
}

function persistStoredView(key, value, allowedValues) {
  if (!allowedValues.includes(value)) return
  try {
    window.localStorage.setItem(key, value)
  } catch {
    // Keep filtering usable when browser storage is unavailable.
  }
}

function conciseTaskError(value) {
  return String(value || '')
    .replace(/\s*[:：]?\s*https?:\/\/[^\s"'<>]+/gi, '')
    .replace(/\b(?:for\s+)?url\s*[:=]?\s*\(?\s*$/i, '')
    .replace(/\s*[,;，；|]+\s*$/g, '')
    .replace(/\s+/g, ' ')
    .trim()
}

function uniqueTexts(values) {
  const result = []
  for (const value of values || []) {
    const text = String(value || '').trim()
    if (text && !result.some(item => item.toLocaleLowerCase() === text.toLocaleLowerCase())) {
      result.push(text)
    }
  }
  return result
}

function torrentRecognition(item) {
  const expectedFiles = item.details?.inventory_plan?.expected_files || []
  return {
    tokens: uniqueTexts(expectedFiles.flatMap(file => file.recognition?.resource_tokens || [])),
    words: uniqueTexts(expectedFiles.flatMap(file => file.recognition?.apply_words || [])),
    customizations: uniqueTexts(expectedFiles.map(file => file.recognition?.customization || '')),
    inherited: uniqueTexts(expectedFiles.flatMap(file => file.recognition?.inherited_fields || [])),
  }
}

function itemKey(item) {
  return item.row_key || item.id || `${item.downloader_id}:${item.info_hash}`
}

function formatBeijingTime(value) {
  const date = new Date(value || '')
  if (Number.isNaN(date.getTime())) return value || '-'
  const parts = new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(date)
  const values = Object.fromEntries(parts.map(part => [part.type, part.value]))
  return `${values.year}-${values.month}-${values.day} ${values.hour}:${values.minute}:${values.second}`
}

function toggleSelected(item) {
  const key = itemKey(item)
  selectedKeys.value = selectedKeys.value.includes(key)
    ? selectedKeys.value.filter(value => value !== key)
    : [...selectedKeys.value, key]
}

function selectAllVisible() {
  selectedKeys.value = rows.value.map(itemKey)
}

function clearSelection() {
  selectedKeys.value = []
}

function externalStateColor(state) {
  if (state === true) return 'success'
  if (state === false) return 'error'
  return 'default'
}

async function controlCatchup(forceRead = false) {
  if (catchupBusy.value) return
  catchupBusy.value = true
  try {
    const action = forceRead || catchupState.value === null ? 'read' : 'toggle'
    const response = unwrap(await props.api.post(
      'plugin/RssAllInOne/external/catchup/control',
      { action },
    )) || {}
    if (!response.success) throw new Error(response.message || '追更开关操作失败')
    catchupState.value = Boolean(response.enabled)
    if (!forceRead) successMessage.value = response.message || '追更状态已更新'
  } catch (error) {
    catchupState.value = null
    errorMessage.value = error?.message || '追更开关操作失败'
  } finally {
    catchupBusy.value = false
  }
}

async function controlScan(forceRead = false) {
  if (scanBusy.value) return
  scanBusy.value = true
  try {
    const action = forceRead || scanState.value === null ? 'read' : 'toggle'
    const response = unwrap(await props.api.post(
      'plugin/RssAllInOne/external/scan/control',
      { action },
    )) || {}
    if (!response.success) throw new Error(response.message || 'SA 扫库开关操作失败')
    scanState.value = Boolean(response.enabled)
    if (!forceRead) successMessage.value = response.message || 'SA 扫库状态已更新'
  } catch (error) {
    scanState.value = null
    errorMessage.value = error?.message || 'SA 扫库开关操作失败'
  } finally {
    scanBusy.value = false
  }
}

async function refreshMainPage() {
  await Promise.allSettled([
    loadActive(),
    controlCatchup(true),
    controlScan(true),
  ])
}

async function reloadForFilter() {
  cardPage.value = 1
  rows.value = []
  clearSelection()
  await loadActive()
}

async function changeCardPage(value) {
  const page = Math.max(1, Math.min(Number(value) || 1, Math.max(1, Math.ceil(total.value / cardPageSize))))
  if (page === cardPage.value || loading.value || batchAction.value || itemBusyKey.value) return
  cardPage.value = page
  rows.value = []
  clearSelection()
  await loadActive()
}

async function clearBackgroundTasks() {
  if (clearingTasks.value) return
  clearingTasks.value = true
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/tasks/clear'),
    ) || {}
    if (!response.success) throw new Error(response.message || '清除后台任务失败')
    successMessage.value = response.message || '已清除后台任务'
    await loadActive()
  } catch (error) {
    errorMessage.value = error?.message || '清除后台任务失败'
  } finally {
    clearingTasks.value = false
  }
}

async function loadCategories(isCurrent = () => true) {
  const response = unwrap(await props.api.get('plugin/RssAllInOne/categories'))
  if (response?.success === false) throw new Error(response.message || '读取分类失败')
  if (!isCurrent()) return response
  categoryOptions.value = response?.items || []
  return response
}

async function loadOverview(isCurrent = () => true) {
  const response = unwrap(await props.api.get('plugin/RssAllInOne/overview'))
  if (response?.success === false) throw new Error(response.message || '读取总览失败')
  if (!isCurrent()) return response
  overview.value = response || overview.value
  if (response?.pending_import) pendingImport.value = response.pending_import
  if (response?.analysis_task?.id && !['queued', 'running'].includes(analysisTask.value?.state)) {
    analysisTask.value = response.analysis_task
    scheduleAnalysisPoll(response.analysis_task.id)
  }
  if (response?.qb_task?.id && !qbTask.value?.id) {
    qbTask.value = response.qb_task
    scheduleQbPoll(response.qb_task.id)
  }
  if (response?.manual_task?.id) {
    rssBackgroundTask.value = response.manual_task
    rssRunningTaskId.value = String(
      response.manual_task?.result?.rss_task_id || '',
    )
    manualRunningMode.value = String(
      response.manual_task?.result?.run_mode || 'all',
    )
    if (['queued', 'running'].includes(response.manual_task.state)) {
      scheduleRssPoll(response.manual_task.id)
    }
  }
  if (response?.rss_task?.id && !rssBackgroundTask.value?.id) {
    rssBackgroundTask.value = response.rss_task
    scheduleRssPoll(response.rss_task.id)
  }
  return response
}

async function loadPendingImportStatus({ reloadCards = false } = {}) {
  try {
    const response = unwrap(await props.api.get('plugin/RssAllInOne/import/status'))
    if (response?.success) {
      const wasRunning = pendingImportActive.value
      pendingImport.value = response
      if (reloadCards && activeTab.value === 'library' && (wasRunning || response.running)) {
        await loadActive()
      }
    }
  } catch (error) {
    errorMessage.value = error?.message || '读取待入库队列状态失败'
  }
}

function schedulePendingImportPoll() {
  window.clearTimeout(pendingImportPollTimer)
  pendingImportPollTimer = window.setTimeout(async () => {
    await loadPendingImportStatus({ reloadCards: true })
    schedulePendingImportPoll()
  }, pendingImportActive.value ? 5000 : 15000)
}

async function runPendingImport() {
  if (pendingImportStarting.value || pendingImportActive.value) return
  pendingImportStarting.value = true
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const response = unwrap(await props.api.post('plugin/RssAllInOne/import/run', {}))
    if (!response?.success) throw new Error(response?.message || '待入库队列启动失败')
    successMessage.value = response.message || '待入库队列已启动'
    await loadPendingImportStatus({ reloadCards: true })
  } catch (error) {
    errorMessage.value = error?.message || '待入库队列启动失败'
  } finally {
    pendingImportStarting.value = false
  }
}

async function cancelPendingImportWait() {
  if (pendingImportEndingWait.value || pendingImportState.value !== 'waiting_scan_callback') return
  pendingImportEndingWait.value = true
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const response = unwrap(await props.api.post('plugin/RssAllInOne/import/wait/cancel', {}))
    if (!response?.success) throw new Error(response?.message || '结束扫库等待失败')
    successMessage.value = response.message || '已结束扫库等待'
    await loadPendingImportStatus({ reloadCards: true })
  } catch (error) {
    errorMessage.value = error?.message || '结束扫库等待失败'
  } finally {
    pendingImportEndingWait.value = false
  }
}

async function loadQbDownloaders(isCurrent = () => true) {
  const response = unwrap(
    await props.api.get('plugin/RssAllInOne/qb/downloaders'),
  )
  if (response?.success === false) throw new Error(response.message || '读取 qB 节点失败')
  if (!isCurrent()) return response
  allQbDownloaders.value = response?.items || []
  qbDownloaders.value = allQbDownloaders.value
    .filter(item => (item.categories || []).length > 0)
    .map(item => ({
      title: `${item.name}${item.default ? ' · 默认' : ''}${item.ready ? '' : ' · 未就绪'} · ${item.categories?.join(', ') || '无管理分类'}`,
      value: item.name,
      disabled: !item.ready,
    }))
  return response
}

async function loadSites(strict = false, isCurrent = () => true) {
  const response = unwrap(await props.api.get('plugin/RssAllInOne/sites'))
  if (!isCurrent()) return response
  if (!response?.success) {
    siteIdentities.value = []
    if (strict) throw new Error(response?.message || '读取站点身份失败')
    return response
  }
  siteIdentities.value = response.items || []
  return response
}

async function loadRssTasks(isCurrent = () => true) {
  const response = unwrap(await props.api.get('plugin/RssAllInOne/rss/tasks', {
    params: { offset: 0, limit: 100 },
  }))
  if (response?.success === false) throw new Error(response.message || '读取 RSS 任务失败')
  if (!isCurrent()) return response
  rssTasks.value = response?.items || []
  return response
}

async function loadActive() {
  const loadId = ++activeLoadId
  const requestedTab = activeTab.value
  const requestedVtTab = vtTab.value
  const isStale = () => (
    loadId !== activeLoadId
    || activeTab.value !== requestedTab
    || (requestedTab === 'vt' && vtTab.value !== requestedVtTab)
  )
  const isCurrent = () => !isStale()
  let contextRefresh = Promise.resolve()
  const refreshContext = loaders => {
    contextRefresh = Promise.allSettled(loaders.map(load => load())).then(results => {
      if (isStale()) return
      const errors = results.filter(result => result.status === 'rejected')
      if (errors.length && !errorMessage.value) {
        errorMessage.value = errors.map(result => result.reason?.message || '辅助数据加载失败').join('；')
      }
    })
  }
  loading.value = true
  errorMessage.value = ''
  successMessage.value = ''
  try {
    if (requestedTab === 'overview') {
      await loadOverview(isCurrent)
      if (isStale()) return
      rows.value = []
      total.value = 0
      return
    }
    if (requestedTab === 'files') {
      await loadOverview(isCurrent)
      if (isStale()) return
      rows.value = []
      total.value = 0
      return
    }

    if (requestedTab === 'vt' && requestedVtTab === 'rss_tasks') {
      refreshContext([
        () => loadOverview(isCurrent),
        () => loadQbDownloaders(isCurrent),
        () => loadSites(false, isCurrent),
      ])
      const response = await loadRssTasks(isCurrent)
      if (isStale()) return
      rssTasks.value = response?.items || []
      rows.value = []
      total.value = Number(response?.total || 0)
      return
    }

    if (requestedTab === 'vt' && requestedVtTab === 'sites') {
      refreshContext([() => loadOverview(isCurrent)])
      await loadSites(true, isCurrent)
      if (isStale()) return
      rows.value = siteIdentities.value
      total.value = siteIdentities.value.length
      return
    }

    let path = ''
    let params = { offset: 0, limit: 100 }
    if (['library', 'qb'].includes(requestedTab)) {
      params = { offset: (cardPage.value - 1) * cardPageSize, limit: cardPageSize, compact: true }
    }
    if (requestedTab === 'library') {
      path = 'media'
      params = {
        ...params,
        state: mediaState.value,
        media_type: mediaType.value,
        rss_task_ids: mediaRssTaskIds.value.join(','),
      }
    } else if (requestedTab === 'qb') {
      path = 'torrents'
      params = {
        ...params,
        downloader_id: qbDownloader.value,
        view: qbView.value,
        keyword: (qbKeyword.value || '').trim(),
      }
    } else if (requestedTab === 'tasks') {
      path = 'tasks'
    } else if (requestedTab === 'vt' && requestedVtTab === 'rss_history') {
      path = 'rss/history'
    }

    if (!path) {
      await loadOverview(isCurrent)
      if (isStale()) return
      rows.value = []
      total.value = 0
      return
    }

    const contextLoaders = [() => loadOverview(isCurrent)]
    if (requestedTab === 'library') {
      contextLoaders.push(
        () => loadCategories(isCurrent),
        () => loadRssTasks(isCurrent),
      )
    } else if (requestedTab === 'qb') {
      contextLoaders.push(
        () => loadCategories(isCurrent),
        () => loadQbDownloaders(isCurrent),
      )
    }
    refreshContext(contextLoaders)
    const response = unwrap(await props.api.get(`plugin/RssAllInOne/${path}`, { params }))
    if (isStale()) return
    if (response?.success === false) throw new Error(response.message || '数据加载失败')
    if (['library', 'qb'].includes(requestedTab)) {
      const lastPage = Math.max(1, Math.ceil(Number(response?.total || 0) / cardPageSize))
      if (cardPage.value > lastPage) {
        cardPage.value = lastPage
        rows.value = []
        clearSelection()
        await loadActive()
        return
      }
    }
    const items = response?.items || []
    if (requestedTab === 'tasks') {
      rows.value = normalizeTaskRows(items)
    } else if (requestedTab === 'library') {
      mediaStateCounts.value = response?.state_counts || {}
      rows.value = items.map(item => ({
        ...item,
        row_key: item.id,
        media_category: item.card_summary?.media_category || item.details?.path_plan?.category || item.category,
        poster: item.poster || item.details?.media?.poster_path || '',
        inventory_state: item.details?.inventory?.folder_status === 'exists'
          ? (Number(item.details?.inventory?.missing_count || 0) ? 'partial' : 'exists')
          : item.details?.inventory?.folder_status || 'missing',
        recognition_state: item.state === 'unidentified' ? 'unidentified' : 'identified',
      }))
    } else if (requestedTab === 'qb') {
      qbViewCounts.value = response?.view_counts || {}
      rows.value = items.map(item => {
        if (item.card_summary) return {
          ...item,
          row_key: `${item.downloader_id}:${item.info_hash}`,
          qb_category: item.category,
          media_category: item.card_summary.media_category || item.details?.automatic_category || '',
          target_name: item.card_summary.target_name,
        }
        const recognition = torrentRecognition(item)
        const mappings = item.details?.file_mappings || []
        const pendingMappings = mappings.filter(mapping => !mapping.inventory_exists).length
        return {
          ...item,
          row_key: `${item.downloader_id}:${item.info_hash}`,
          qb_category: item.category,
          media_category: item.details?.path_plan?.category || item.details?.automatic_category || '',
          target_name: item.details?.path_plan?.inventory_files?.[0]?.path || '',
          link_target: item.details?.path_plan?.link_files?.[0]?.path || '',
          resource_tokens: recognition.tokens,
          applied_words: recognition.words,
          customizations: recognition.customizations,
          inherited_meta_fields: recognition.inherited,
          mapping_summary: mappings.length
            ? `${mappings.length} 个 · 待建 ${pendingMappings}`
            : '未生成',
        }
      })
    } else {
      rows.value = items
    }
    total.value = Number(response?.total || 0)
    selectedKeys.value = selectedKeys.value.filter(key => rows.value.some(item => itemKey(item) === key))
  } catch (error) {
    if (isStale()) return
    errorMessage.value = error?.message || '数据加载失败'
    rows.value = []
    total.value = 0
  } finally {
    if (loadId === activeLoadId) loading.value = false
    await contextRefresh
  }
}

async function saveRssTasks(items) {
  loading.value = true
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/rss/tasks', { items }),
    )
    if (!response?.success) {
      throw new Error(response?.message || 'RSS 任务保存失败')
    }
    rssTasks.value = response.items || []
    total.value = Number(response.total || 0)
    successMessage.value = response.message || 'RSS 任务已保存'
    await Promise.all([loadOverview(), loadQbDownloaders()])
  } catch (error) {
    errorMessage.value = error?.message || 'RSS 任务保存失败'
  } finally {
    loading.value = false
  }
}

async function testRssTask(task) {
  rssTestingTaskId.value = String(task?.id || '')
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/rss/test', { task }),
    )
    if (!response?.success || !response?.result) {
      throw new Error(response?.message || 'RSS 测试失败')
    }
    rssTestResult.value = response.result
    rssTestDialog.value = true
    successMessage.value = response.message || 'RSS 测试完成'
  } catch (error) {
    rssTestResult.value = null
    errorMessage.value = error?.message || 'RSS 测试失败'
  } finally {
    rssTestingTaskId.value = ''
  }
}

async function controlRss(enabled) {
  rssControlLoading.value = true
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/rss/control', { enabled }),
    )
    if (!response?.success) throw new Error(response?.message || 'RSS 调度开关保存失败')
    overview.value.plugin = {
      ...(overview.value.plugin || {}),
      rss_enabled: Boolean(response.enabled),
    }
    successMessage.value = response.message || 'RSS 调度状态已更新'
  } catch (error) {
    errorMessage.value = error?.message || 'RSS 调度开关保存失败'
  } finally {
    rssControlLoading.value = false
  }
}

async function runRssTask(request) {
  const task = request?.task || request
  const runMode = ['single', 'repair'].includes(request?.runMode)
    ? request.runMode
    : 'all'
  if (runMode === 'repair' && !window.confirm(
    `修复手动添加任务“${task?.name || task?.id || ''}”的存量元数据？\n\n` +
    '会逐张重新读取种子详情页，并修正本地文件、目录和 qB 任务名称。',
  )) return
  const configuredTaskId = String(task?.id || '')
  rssRunningTaskId.value = configuredTaskId
  manualRunningMode.value = task?.config?.task_type === 'manual' ? runMode : ''
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/rss/run', {
        task_id: configuredTaskId,
        run_mode: runMode,
      }),
    )
    if (!response?.success || !response?.task_id) {
      throw new Error(response?.message || 'RSS 执行启动失败')
    }
    rssBackgroundTask.value = {
      id: response.task_id,
      state: response.state || 'queued',
      processed: 0,
      total: 0,
      result: {
        mode: task?.config?.task_type === 'manual' ? 'manual' : 'rss',
        run_mode: runMode,
        rss_task_id: configuredTaskId,
      },
    }
    successMessage.value = response.message || 'RSS 执行已启动'
    scheduleRssPoll(response.task_id)
  } catch (error) {
    rssRunningTaskId.value = ''
    manualRunningMode.value = ''
    errorMessage.value = error?.message || 'RSS 执行启动失败'
  }
}

async function stopManualTask(task) {
  const configuredTaskId = String(task?.id || '')
  if (!configuredTaskId || manualStoppingTaskId.value) return
  manualStoppingTaskId.value = configuredTaskId
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/rss/manual/stop', {
        task_id: String(rssBackgroundTask.value?.id || ''),
      }),
    )
    if (!response?.success) throw new Error(response?.message || '停止手动添加处理失败')
    successMessage.value = response.message || '已请求停止手动添加处理'
    if (response.task_id) scheduleRssPoll(response.task_id)
  } catch (error) {
    manualStoppingTaskId.value = ''
    errorMessage.value = error?.message || '停止手动添加处理失败'
  }
}

async function clearManualTask(task) {
  const taskId = String(task?.id || '')
  if (!taskId) return
  const taskName = String(task?.name || taskId)
  if (!window.confirm(
    `只清理手动添加任务“${taskName}”的 qB 插件记录？\n\n` +
    '本地目录识别卡片、qB任务和本地文件都会保留。',
  )) return
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const response = unwrap(await props.api.post(
      'plugin/RssAllInOne/data/clear-task-records',
      {
        task_id: taskId,
        qb_category: String(task?.config?.qb_category || ''),
        confirm: 'CLEAR_MANUAL_TASK',
      },
    ))
    if (!response?.success) throw new Error(response?.message || '清理手动添加记录失败')
    const counts = response.counts || {}
    successMessage.value = response.message || (
      `已清理 qB 卡片 ${counts.media || 0} 条，历史 ${counts.history || 0} 条`
    )
    await loadActive()
  } catch (error) {
    errorMessage.value = error?.message || '清理手动添加记录失败'
  }
}

async function repairManualMandarin(task) {
  const taskId = String(task?.id || '')
  if (!taskId) return
  const taskName = String(task?.name || taskId)
  if (!window.confirm(
    `只修复手动添加任务“${taskName}”中已识别且明确命中国配的存量卡片？\n\n` +
    '允许国配的媒体分类不会修改，未识别卡片会跳过。',
  )) return
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const response = unwrap(await props.api.post(
      'plugin/RssAllInOne/data/repair-manual-mandarin',
      { task_id: taskId },
    ))
    if (!response?.success && !response?.partial) {
      throw new Error(response?.message || '修复存量国配失败')
    }
    successMessage.value = response.message || '存量国配修复完成'
    await loadActive()
  } catch (error) {
    errorMessage.value = error?.message || '修复存量国配失败'
  }
}

function scheduleRssPoll(taskId) {
  if (!taskId) return
  window.clearTimeout(rssPollTimer)
  rssPollTimer = window.setTimeout(() => pollRssTask(taskId), 1200)
}

async function pollRssTask(taskId) {
  try {
    const response = unwrap(
      await props.api.get(`plugin/RssAllInOne/tasks/${taskId}`),
    )
    if (!response?.success || !response?.task) return
    rssBackgroundTask.value = response.task
    if (['queued', 'running'].includes(response.task.state)) {
      scheduleRssPoll(taskId)
      return
    }
    const result = response.task.result || {}
    const manualMode = result.mode === 'manual'
    const singleMode = manualMode && result.run_mode === 'single'
    const repairMode = manualMode && result.run_mode === 'repair'
    successMessage.value = response.task.state === 'succeeded'
      ? (manualMode
          ? `${repairMode ? '手动添加存量元数据修复完成' : (singleMode ? '手动添加试跑完成' : '手动添加自动处理完成')}：本次处理 ${result.handled || 0} 项，失败 ${result.failed || 0} 项`
          : `RSS 执行完成：加入 ${result.queued || 0}，已存在 ${result.existing || 0}，来源重复 ${result.duplicate_source || 0}，失败 ${result.failed || 0}`)
      : `${manualMode ? '手动添加处理' : 'RSS 执行'}已${response.task.state === 'cancelled' ? '停止' : '结束'}`
    rssRunningTaskId.value = ''
    manualRunningMode.value = ''
    manualStoppingTaskId.value = ''
    await loadOverview()
  } catch (error) {
    rssRunningTaskId.value = ''
    manualRunningMode.value = ''
    manualStoppingTaskId.value = ''
    errorMessage.value = error?.message || '读取 RSS 执行进度失败'
  }
}

function scheduleQbPoll(taskId) {
  if (!taskId) return
  window.clearTimeout(qbPollTimer)
  qbPollTimer = window.setTimeout(() => pollQbTask(taskId), 1200)
}

async function pollQbTask(taskId) {
  try {
    const response = unwrap(
      await props.api.get(`plugin/RssAllInOne/tasks/${taskId}`),
    )
    if (!response?.success || !response?.task) return
    qbTask.value = response.task
    if (['queued', 'running'].includes(response.task.state)) {
      scheduleQbPoll(taskId)
    } else {
      await loadActive()
    }
  } catch (error) {
    errorMessage.value = error?.message || '读取 QB 刷新进度失败'
  }
}

async function refreshQb() {
  if (qbPresenceChecking.value) return
  errorMessage.value = ''
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/qb/refresh', {
        force_recognition: true,
      }),
    )
    if (!response?.success && !response?.task_id) {
      errorMessage.value = response?.message || 'QB 刷新启动失败'
      return
    }
    qbTask.value = {
      id: response.task_id,
      state: 'running',
      processed: 0,
      total: 0,
      current_item: '',
    }
    scheduleQbPoll(response.task_id)
  } catch (error) {
    errorMessage.value = error?.message || 'QB 刷新启动失败'
  }
}

async function checkQbPresence() {
  if (qbPresenceChecking.value || qbRefreshing.value || batchAction.value) return
  qbPresenceChecking.value = true
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/qb/check-presence', {
        downloader_id: qbDownloader.value,
        keyword: (qbKeyword.value || '').trim(),
      }),
    ) || {}
    clearSelection()
    await loadActive()
    if (response.success) {
      successMessage.value = response.message
    } else {
      const details = (response.errors || []).slice(0, 3)
        .map(item => `${item.downloader_id}：${item.message}`).join('；')
      errorMessage.value = `${response.message || '核对任务失败'}${details ? `；${details}` : ''}`
    }
  } catch (error) {
    errorMessage.value = error?.message || '核对任务失败'
  } finally {
    qbPresenceChecking.value = false
  }
}

async function deleteSelectedQbTasks() {
  if (!selectedItems.value.length || batchAction.value || qbPresenceChecking.value) return
  batchAction.value = 'delete_qb_task'
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/qb/delete', {
        items: selectedItems.value.map(item => ({
          downloader_id: item.downloader_id,
          info_hash: item.info_hash,
        })),
      }),
    )
    if (!response?.success && !response?.partial) {
      throw new Error(response?.message || 'QB 任务删除失败')
    }
    if (response.partial) {
      const failures = (response.results || [])
        .filter(item => !item.success)
        .slice(0, 3)
        .map(item => item.message)
        .join('；')
      errorMessage.value = `${response.message}${failures ? `：${failures}` : ''}`
    } else {
      successMessage.value = response.message || 'QB 任务已删除，下载文件已保留'
    }
    clearSelection()
    await loadActive()
  } catch (error) {
    errorMessage.value = error?.message || 'QB 任务删除失败'
  } finally {
    batchAction.value = ''
  }
}

function openIdentify(item) {
  identifyItem.value = item
  identifyDialog.value = true
}

function scheduleAnalysisPoll(taskId) {
  if (disposed || !taskId) return
  window.clearTimeout(analysisPollTimer)
  analysisPollTimer = window.setTimeout(() => pollAnalysisTask(taskId), 1500)
}

async function runAnalysis(item, kind) {
  if (['queued', 'running'].includes(analysisTask.value?.state)) return
  const mediaId = activeTab.value === 'qb' ? item.media_id : item.id
  if (!mediaId) return
  errorMessage.value = ''
  successMessage.value = ''
  analysisTask.value = { state: 'queued', result: { media_id: mediaId, kind } }
  try {
    const response = unwrap(await props.api.post('plugin/RssAllInOne/media/analysis/run', {
      media_id: mediaId, kind,
    }))
    if (disposed) return
    if (!response?.success || !response.task_id) throw new Error(response?.message || '启动提取失败')
    analysisTask.value = { id: response.task_id, state: 'queued', result: { media_id: mediaId, kind } }
    successMessage.value = response.message || '提取已启动'
    scheduleAnalysisPoll(response.task_id)
  } catch (error) {
    if (disposed) return
    analysisTask.value = null
    errorMessage.value = error?.message || '启动提取失败'
  }
}

async function pollAnalysisTask(taskId) {
  if (disposed) return
  try {
    const response = unwrap(await props.api.get(`plugin/RssAllInOne/tasks/${taskId}`))
    if (disposed || analysisTask.value?.id !== taskId) return
    if (!response?.success || !response.task) throw new Error(response?.message || '读取提取进度失败')
    analysisTask.value = response.task
    if (['queued', 'running'].includes(response.task.state)) {
      scheduleAnalysisPoll(taskId)
      return
    }
    const result = response.task.result || {}
    const label = { sha1: 'SHA1', intro: '片头', metadata: '媒体信息' }[result.kind] || '媒体信息'
    await loadActive()
    if (disposed) return
    if (response.task.state === 'succeeded') {
      const stage = result.summary?.[result.kind] || {}
      successMessage.value = result.kind === 'sha1'
        ? `SHA1 计算完成：${result.succeeded || 0}/${result.total || 0} 个文件${result.skipped ? `；库存已存在，跳过 ${result.skipped} 个文件` : ''}`
        : result.kind === 'intro'
        ? `片头提取完成：已检测 ${stage.completed || 0}/${stage.total || result.total || 0} · 匹配 ${stage.matched || 0} · 未匹配 ${stage.unmatched || 0}${stage.state === 'waiting_peers' || stage.state === 'pending' ? ' · 等待可比较的同季剧集' : ''}`
        : `${label}提取完成：${result.succeeded || 0}/${result.total || 0} 个文件`
    } else {
      errorMessage.value = response.task.error_message || `${label}${result.kind === 'sha1' ? '计算' : '提取'}失败，请查看后台任务`
    }
  } catch (error) {
    if (disposed) return
    errorMessage.value = error?.message || '读取提取进度失败'
    // Keep the running state and reconnect; a temporary request error must not allow duplicate work.
    scheduleAnalysisPoll(taskId)
  }
}

async function refreshItem(item) {
  const key = itemKey(item)
  if (activeTab.value === 'library' && !item.id) {
    errorMessage.value = '该记录缺少媒体 ID，暂时无法刷新'
    return
  }
  if (activeTab.value !== 'library' && (!item.downloader_id || !item.info_hash)) {
    errorMessage.value = '该记录没有关联的 qB 任务，暂时无法重新识别'
    return
  }
  itemBusyKey.value = key
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const response = activeTab.value === 'library'
      ? unwrap(await props.api.post('plugin/RssAllInOne/media/refresh', {
        media_id: item.id,
      }))
      : unwrap(await props.api.post('plugin/RssAllInOne/qb/item/refresh', {
        downloader_id: item.downloader_id,
        info_hash: item.info_hash,
      }))
    if (!response?.success) throw new Error(response?.message || '刷新失败')
    successMessage.value = response.message || '任务已刷新'
    await loadActive()
  } catch (error) {
    errorMessage.value = error?.message || '刷新失败'
  } finally {
    itemBusyKey.value = ''
  }
}

async function refreshSelectedInventory() {
  if (!selectedItems.value.length || batchAction.value) return
  batchAction.value = 'refresh_inventory'
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/media/inventory/refresh-batch', {
        media_ids: selectedItems.value.map(item => item.id),
      }),
    )
    if (!response?.success && !response?.partial) {
      throw new Error(response?.message || '批量库存复查失败')
    }
    if (response.partial) {
      const failures = (response.results || [])
        .filter(item => !item.success)
        .slice(0, 3)
        .map(item => item.message)
        .join('；')
      errorMessage.value = `${response.message}${failures ? `：${failures}` : ''}`
    } else {
      successMessage.value = response.message || '库存复查完成'
    }
    await loadActive()
  } catch (error) {
    errorMessage.value = error?.message || '批量库存复查失败'
  } finally {
    batchAction.value = ''
  }
}

async function saveManualIdentify(payload) {
  const key = itemKey(identifyItem.value || payload)
  itemBusyKey.value = key
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/qb/item/identify', payload),
    )
    if (!response?.success) throw new Error(response?.message || '人工识别失败')
    identifyDialog.value = false
    identifyItem.value = null
    successMessage.value = response.message || '已按指定信息重新识别'
    await loadActive()
  } catch (error) {
    errorMessage.value = error?.message || '人工识别失败'
  } finally {
    itemBusyKey.value = ''
  }
}

async function deleteMediaRecord(item) {
  if (!window.confirm(`只删除插件记录“${item.title || item.source_name || ''}”？`)) return
  itemBusyKey.value = itemKey(item)
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/media/delete', { media_id: item.id }),
    )
    if (!response?.success) throw new Error(response?.message || '删除记录失败')
    successMessage.value = response.message || '媒体记录已删除'
    selectedKeys.value = selectedKeys.value.filter(value => value !== itemKey(item))
    await loadActive()
  } catch (error) {
    errorMessage.value = error?.message || '删除记录失败'
  } finally {
    itemBusyKey.value = ''
  }
}

async function markUnidentified(item) {
  itemBusyKey.value = itemKey(item)
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const payload = activeTab.value === 'qb'
      ? { downloader_id: item.downloader_id, info_hash: item.info_hash }
      : { media_id: item.id }
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/media/mark-unidentified', payload),
    )
    if (!response?.success) throw new Error(response?.message || '移入未识别失败')
    successMessage.value = response.message || '卡片已移入未识别'
    selectedKeys.value = selectedKeys.value.filter(value => value !== itemKey(item))
    await loadActive()
  } catch (error) {
    errorMessage.value = error?.message || '移入未识别失败'
  } finally {
    itemBusyKey.value = ''
  }
}

const mediaActionLabels = {
  queue_import: '转待入库',
  import: '入库',
  force_upload: '强制上传',
  delete_source: '删源',
  delete_hardlinks: '只删硬链接',
  delete_both: '删除硬链接和源文件',
}

async function runMediaAction(action) {
  if (!selectedItems.value.length || batchAction.value) return
  const label = mediaActionLabels[action] || action
  const destructive = ['delete_source', 'delete_hardlinks', 'delete_both'].includes(action)
  if (action === 'force_upload') {
    if (!window.confirm(`对选中的 ${selectedItems.value.length} 项优先尝试秒传，无法秒传时继续真实上传，可能传输完整文件。\n\n确定执行“${label}”吗？`)) return
  }
  if (destructive) {
    const warning = action === 'delete_source'
      ? '将删除选中卡片持久化映射中的源文件，并移除插件记录；不会删除硬链接。'
      : action === 'delete_hardlinks'
        ? '只删除本插件实际创建的硬链接；库存已存在或非插件创建的目标会保留。项目将回退到识别列表。'
        : '将删除本插件实际创建的硬链接和映射中的源文件，并移除插件记录。此操作不可恢复。'
    if (!window.confirm(`${warning}\n\n确定对 ${selectedItems.value.length} 项执行“${label}”吗？`)) return
  }
  batchAction.value = action
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const payload = {
      action,
      media_ids: selectedItems.value.map(item => item.id),
    }
    if (destructive) payload.confirm = `CONFIRM_${action.toUpperCase()}`
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/media/action', payload),
    )
    if (!response?.success && !response?.partial) {
      throw new Error(response?.message || `${label}失败`)
    }
    clearSelection()
    await loadActive()
    if (response.partial) {
      const failures = (response.results || [])
        .filter(item => !item.success)
        .slice(0, 3)
        .map(item => item.message)
        .join('；')
      errorMessage.value = `${response.message}${failures ? `：${failures}` : ''}`
    } else {
      successMessage.value = response.message || `${label}完成`
    }
  } catch (error) {
    errorMessage.value = error?.message || `${label}失败`
  } finally {
    batchAction.value = ''
  }
}

function inventoryColor(state) {
  return {
    exists: 'success',
    partial: 'warning',
    missing: 'info',
    empty: 'warning',
    ambiguous: 'error',
    unavailable: 'error',
    unconfigured: 'warning',
  }[state] || 'default'
}

function inventoryText(item) {
  const label = inventoryLabels[item.inventory_state] || item.inventory_state
  const inventory = item.details?.inventory || {}
  const totalFiles = Number(inventory.total_files ?? inventory.total ?? 0)
  const existsCount = Number(inventory.exists_count ?? inventory.exists ?? 0)
  if (totalFiles > 0 && ['exists', 'partial'].includes(item.inventory_state)) {
    return `已存在 ${existsCount}/${totalFiles}`
  }
  if (totalFiles > 0 && item.inventory_state === 'missing') {
    return `${label} ${existsCount}/${totalFiles}`
  }
  return label
}

function recognitionColor(state) {
  return {
    identified: 'success',
    unidentified: 'warning',
    error: 'error',
  }[state] || 'default'
}

function rssTestColor(state) {
  return {
    ready: 'success',
    filtered: 'default',
    missing_enclosure: 'warning',
    duplicate: 'info',
    invalid: 'error',
  }[state] || 'default'
}

watch(activeTab, async value => {
  activeLoadId += 1
  cardPage.value = 1
  clearSelection()
  libraryMobileFiltersOpen.value = false
  qbMobileFiltersOpen.value = false
  rows.value = []
  total.value = 0
  loading.value = true
  if (activeTab.value !== value) return
  await loadActive()
}, { flush: 'sync' })
watch(vtTab, () => {
  if (activeTab.value !== 'vt') return
  activeLoadId += 1
  clearSelection()
  rows.value = []
  total.value = 0
  loading.value = true
  loadActive()
}, { flush: 'sync' })
watch([mediaState, mediaType, mediaRssTaskIds], () => {
  clearSelection()
  if (activeTab.value === 'library') {
    cardPage.value = 1
    rows.value = []
    total.value = 0
    loadActive()
  }
})
watch(mediaState, value => persistStoredView(
  'rssallinone.library-state',
  value,
  ['identified', 'unidentified', 'existing', 'pending', 'imported', 'rolled_back'],
))
watch([qbDownloader, qbView], () => {
  clearSelection()
  if (activeTab.value === 'qb') {
    cardPage.value = 1
    rows.value = []
    total.value = 0
    loadActive()
  }
})
watch(qbView, value => persistStoredView(
  'rssallinone.qb-view',
  value,
  ['existing', 'pending'],
))
onMounted(async () => {
  await refreshMainPage()
  schedulePendingImportPoll()
})
onBeforeUnmount(() => {
  disposed = true
  activeLoadId += 1
  window.clearTimeout(qbPollTimer)
  window.clearTimeout(rssPollTimer)
  window.clearTimeout(pendingImportPollTimer)
  window.clearTimeout(analysisPollTimer)
})
</script>

<template>
  <div class="app-page">
    <VToolbar density="comfortable" color="surface" class="topbar">
      <VIcon icon="tabler:dragon" color="primary" class="ms-3 me-3" />
      <div class="title-block">
        <div class="text-h6">RSS一条龙</div>
        <div class="text-caption text-medium-emphasis">
          {{ overview.plugin?.enabled ? '运行已启用' : '运行未启用' }}
        </div>
      </div>
      <VSpacer />
      <VChip color="info" variant="tonal" size="small" class="me-2">v{{ overview.plugin?.version || '0.4.0' }}</VChip>
      <VTooltip text="刷新">
        <template #activator="{ props: tooltipProps }">
          <VBtn
            v-bind="tooltipProps"
            icon="mdi-refresh"
            variant="text"
            :loading="loading"
            aria-label="刷新"
            @click="refreshMainPage"
          />
        </template>
      </VTooltip>
    </VToolbar>

    <div class="main-nav-row">
      <VTabs
        v-model="activeTab"
        color="primary"
        density="compact"
        show-arrows
        class="main-tabs"
      >
        <VTab v-for="tab in tabs" :key="tab.value" :value="tab.value">
          <VIcon :icon="tab.icon" size="18" class="me-2" />
          {{ tab.title }}
        </VTab>
      </VTabs>
      <div class="global-runtime-controls">
        <div class="global-queue-summary">
          <VChip
            size="small"
            :color="pendingImportState === 'paused_risk' || pendingImportState === 'restore_failed' ? 'error' : pendingImportActive ? 'primary' : 'default'"
            variant="tonal"
          >
            {{ pendingImportStateText }}
          </VChip>
          <span class="global-queue-counts">
            待入库 {{ pendingImport.pending || 0 }} · 入库中 {{ pendingImport.importing || 0 }} · CD2监控 {{ pendingImport.active_watches || 0 }}
          </span>
        </div>
        <VTooltip v-if="errorMessage" :text="errorMessage">
          <template #activator="{ props: tooltipProps }">
            <VChip
              v-bind="tooltipProps"
              color="error"
              variant="tonal"
              size="small"
              prepend-icon="mdi-alert-circle-outline"
              closable
              class="global-message-chip"
              @click:close="errorMessage = ''"
            >{{ errorMessage }}</VChip>
          </template>
        </VTooltip>
        <VTooltip v-if="successMessage" :text="successMessage">
          <template #activator="{ props: tooltipProps }">
            <VChip
              v-bind="tooltipProps"
              color="success"
              variant="tonal"
              size="small"
              prepend-icon="mdi-check-circle-outline"
              closable
              class="global-message-chip"
              @click:close="successMessage = ''"
            >{{ successMessage }}</VChip>
          </template>
        </VTooltip>
      </div>
      <div class="external-switch-controls">
        <VTooltip :text="catchupState === null ? '读取追更状态' : `点击${catchupState ? '关闭' : '开启'}追更`">
          <template #activator="{ props: tooltipProps }">
            <VBtn
              v-bind="tooltipProps"
              :color="externalStateColor(catchupState)"
              variant="tonal"
              size="small"
              :loading="catchupBusy"
              @click="controlCatchup(false)"
            >
              <VIcon
                icon="mdi-circle"
                :color="externalStateColor(catchupState)"
                size="12"
                class="me-2"
              />
              追更：{{ catchupState === null ? '检测' : (catchupState ? '开启' : '关闭') }}
            </VBtn>
          </template>
        </VTooltip>
        <VTooltip :text="scanState === null ? '读取 SA 扫库状态' : `点击${scanState ? '关闭' : '开启'} SA 扫库`">
          <template #activator="{ props: tooltipProps }">
            <VBtn
              v-bind="tooltipProps"
              :color="externalStateColor(scanState)"
              variant="tonal"
              size="small"
              :loading="scanBusy"
              @click="controlScan(false)"
            >
              <VIcon
                icon="mdi-circle"
                :color="externalStateColor(scanState)"
                size="12"
                class="me-2"
              />
              扫库：{{ scanState === null ? '检测' : (scanState ? '开启' : '关闭') }}
            </VBtn>
          </template>
        </VTooltip>
      </div>
    </div>

    <main class="workspace">
      <section v-if="activeTab === 'overview'" class="overview-section">
        <div class="metric-grid">
          <VSheet border class="metric-item">
            <span class="text-caption text-medium-emphasis">媒体记录</span>
            <strong>{{ overview.counts?.media || 0 }}</strong>
          </VSheet>
          <VSheet border class="metric-item">
            <span class="text-caption text-medium-emphasis">qB 快照</span>
            <strong>{{ overview.counts?.torrents || 0 }}</strong>
          </VSheet>
          <VSheet border class="metric-item">
            <span class="text-caption text-medium-emphasis">RSS 历史</span>
            <strong>{{ overview.counts?.rss_history || 0 }}</strong>
          </VSheet>
          <VSheet border class="metric-item">
            <span class="text-caption text-medium-emphasis">后台任务</span>
            <strong>{{ overview.counts?.background_tasks || 0 }}</strong>
          </VSheet>
        </div>

        <VTable density="compact" class="capability-table">
          <thead>
            <tr>
              <th>能力</th>
              <th>状态</th>
              <th>阶段</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in capabilityRows" :key="item.key">
              <td>{{ item.name }}</td>
              <td>
                <VChip :color="item.ready ? 'success' : 'warning'" size="small" variant="tonal">
                  {{ item.ready ? '就绪' : '待接入' }}
                </VChip>
              </td>
              <td>{{ item.phase }}</td>
            </tr>
          </tbody>
        </VTable>
      </section>

      <section v-else-if="activeTab === 'library'">
        <div class="sticky-control-stack management-toolbar">
          <div
            class="management-filter-row"
            :class="{ 'filters-expanded': libraryMobileFiltersOpen }"
          >
            <VSelect
              v-model="mediaType"
              :items="[
                { title: '全部类型', value: '' },
                { title: '电影', value: 'movie' },
                { title: '电视剧', value: 'tv' },
              ]"
              label="类型"
              density="compact"
              hide-details
              class="filter-control media-type-filter mobile-filter-detail"
            />
            <VBtnToggle
              v-model="mediaState"
              mandatory
              divided
              density="compact"
              variant="outlined"
              color="primary"
              class="state-filter-buttons"
              aria-label="状态"
            >
              <VBtn
                v-for="option in mediaStateOptions"
                :key="option.value"
                :value="option.value"
              >
                <span>{{ option.title }}</span>
                <span class="state-button-count">{{ Number(mediaStateCounts[option.value] || 0) }}</span>
              </VBtn>
            </VBtnToggle>
            <VTooltip :text="libraryMobileFiltersOpen ? '收起筛选' : '展开筛选'">
              <template #activator="{ props: tooltipProps }">
                <VBtn
                  v-bind="tooltipProps"
                  :icon="libraryMobileFiltersOpen ? 'mdi-filter-minus-outline' : 'mdi-filter-outline'"
                  size="small"
                  variant="tonal"
                  class="mobile-filter-toggle"
                  :aria-label="libraryMobileFiltersOpen ? '收起筛选' : '展开筛选'"
                  @click="libraryMobileFiltersOpen = !libraryMobileFiltersOpen"
                />
              </template>
            </VTooltip>
            <VSelect
              v-model="mediaRssTaskIds"
              :items="rssTaskFilterOptions"
              label="RSS任务"
              multiple
              clearable
              density="compact"
              hide-details
              class="rss-task-filter mobile-filter-detail"
            >
              <template #selection="{ item, index }">
                <span
                  v-if="index === 0"
                  class="rss-task-filter-summary"
                  :title="mediaRssTaskIds.length === 1 ? item.title : undefined"
                >{{ mediaRssTaskIds.length === 1 ? item.title : `已选 ${mediaRssTaskIds.length} 项` }}</span>
              </template>
            </VSelect>
            <VSpacer />
            <span class="management-total text-caption text-medium-emphasis">{{ total }} 项</span>
            <div class="toolbar-actions">
              <VBtn
                v-if="pendingImportState === 'waiting_scan_callback'"
                size="small"
                color="warning"
                variant="tonal"
                prepend-icon="mdi-stop-circle-outline"
                :loading="pendingImportEndingWait"
                :disabled="pendingImportEndingWait"
                class="desktop-action-button"
                @click="cancelPendingImportWait"
              >结束等待</VBtn>
              <VTooltip v-if="pendingImportState === 'waiting_scan_callback'" text="结束等待">
                <template #activator="{ props: tooltipProps }">
                  <VBtn
                    v-bind="tooltipProps"
                    icon="mdi-stop-circle-outline"
                    size="small"
                    color="warning"
                    variant="tonal"
                    class="mobile-action-button"
                    :loading="pendingImportEndingWait"
                    :disabled="pendingImportEndingWait"
                    aria-label="结束等待"
                    @click="cancelPendingImportWait"
                  />
                </template>
              </VTooltip>
              <VBtn
                size="small"
                color="primary"
                variant="tonal"
                prepend-icon="mdi-play"
                :loading="pendingImportStarting"
                :disabled="pendingImportActive || pendingImportStarting || Number(pendingImport.pending || 0) <= 0"
                class="desktop-action-button"
                @click="runPendingImport"
              >立即处理</VBtn>
              <VTooltip text="立即处理">
                <template #activator="{ props: tooltipProps }">
                  <VBtn
                    v-bind="tooltipProps"
                    icon="mdi-play"
                    size="small"
                    color="primary"
                    variant="tonal"
                    class="mobile-action-button"
                    :loading="pendingImportStarting"
                    :disabled="pendingImportActive || pendingImportStarting || Number(pendingImport.pending || 0) <= 0"
                    aria-label="立即处理"
                    @click="runPendingImport"
                  />
                </template>
              </VTooltip>
              <VTooltip text="刷新队列状态">
                <template #activator="{ props: tooltipProps }">
                  <VBtn
                    v-bind="tooltipProps"
                    icon="mdi-refresh"
                    size="small"
                    variant="text"
                    aria-label="刷新队列状态"
                    @click="loadPendingImportStatus({ reloadCards: true })"
                  />
                </template>
              </VTooltip>
            </div>
          </div>
          <div
            v-if="rows.length"
            class="selection-bar management-selection-row"
            :class="{ 'has-selection': selectedKeys.length > 0, 'has-pagination': total > cardPageSize }"
          >
          <span>已选 {{ selectedKeys.length }} 项</span>
          <VBtn size="small" variant="text" @click="selectAllVisible">全选本页</VBtn>
          <VBtn size="small" variant="text" :disabled="!selectedKeys.length" @click="selectedKeys = []">取消选择</VBtn>
          <VSpacer />
          <div v-if="!selectionAllImported" class="selection-actions">
            <VBtn
              size="small"
              variant="tonal"
              color="purple"
              prepend-icon="mdi-tray-arrow-down"
              :disabled="!selectionCanQueue || Boolean(batchAction)"
              :loading="batchAction === 'queue_import'"
              @click="runMediaAction('queue_import')"
            >转待入库</VBtn>
            <VBtn
              size="small"
              variant="tonal"
              color="primary"
              prepend-icon="mdi-link-variant-plus"
              :disabled="!selectionCanImport || Boolean(batchAction)"
              :loading="batchAction === 'import'"
              @click="runMediaAction('import')"
            >入库</VBtn>
            <VBtn
              size="small"
              variant="tonal"
              color="warning"
              prepend-icon="mdi-cloud-upload-outline"
              :disabled="!selectionCanImport || Boolean(batchAction)"
              :loading="batchAction === 'force_upload'"
              @click="runMediaAction('force_upload')"
            >强制上传</VBtn>
            <VBtn
              size="small"
              variant="tonal"
              color="error"
              prepend-icon="mdi-delete-alert-outline"
              :disabled="!selectionCanDeleteSource || Boolean(batchAction)"
              :loading="batchAction === 'delete_source'"
              @click="runMediaAction('delete_source')"
            >删源</VBtn>
          </div>
          <div v-else class="selection-actions">
            <VBtn
              size="small"
              variant="tonal"
              color="info"
              prepend-icon="mdi-database-refresh-outline"
              :disabled="Boolean(batchAction)"
              :loading="batchAction === 'refresh_inventory'"
              @click="refreshSelectedInventory"
            >对比库存</VBtn>
            <VBtn
              size="small"
              variant="tonal"
              color="warning"
              prepend-icon="mdi-link-variant-off"
              :disabled="Boolean(batchAction)"
              :loading="batchAction === 'delete_hardlinks'"
              @click="runMediaAction('delete_hardlinks')"
            >只删硬链接</VBtn>
            <VBtn
              size="small"
              variant="tonal"
              color="error"
              prepend-icon="mdi-delete-forever-outline"
              :disabled="Boolean(batchAction)"
              :loading="batchAction === 'delete_both'"
              @click="runMediaAction('delete_both')"
            >删除硬链接和源文件</VBtn>
          </div>
          <CardPagination
            v-if="total > cardPageSize"
            class="toolbar-pagination"
            :page="cardPage" :page-size="cardPageSize" :total="total"
            :disabled="loading || Boolean(batchAction) || Boolean(itemBusyKey)"
            @change="changeCardPage"
          />
          </div>
        </div>
        <div v-if="rows.length" class="poster-grid">
          <MediaPosterCard
            v-for="item in rows"
            :key="itemKey(item)"
            :item="item"
            :mode="item.state === 'imported' ? 'imported' : 'pending'"
            :selected="selectedKeys.includes(itemKey(item))"
            :busy="itemBusyKey === itemKey(item)"
            :analysis-task="analysisTask"
            @analyze="runAnalysis"
            @toggle="toggleSelected"
            @refresh="refreshItem"
            @edit="openIdentify"
            @delete="deleteMediaRecord"
            @mark-unidentified="markUnidentified"
          />
        </div>
        <VEmptyState v-else-if="!loading" icon="mdi-movie-open-outline" title="暂无媒体记录" />
        <VProgressLinear v-if="loading" indeterminate color="primary" />
        <CardPagination
          v-if="total > cardPageSize"
          :page="cardPage" :page-size="cardPageSize" :total="total"
          :disabled="loading || Boolean(batchAction) || Boolean(itemBusyKey)"
          @change="changeCardPage"
        />
      </section>

      <section v-else-if="activeTab === 'qb'">
        <div class="sticky-control-stack management-toolbar qb-sticky-controls">
          <div
            class="management-filter-row"
            :class="{ 'filters-expanded': qbMobileFiltersOpen }"
          >
          <VSelect
            v-model="qbDownloader"
            :items="[{ title: '全部节点', value: '' }, ...qbDownloaders]"
            label="QB 节点"
            density="compact"
            hide-details
            class="filter-control mobile-filter-detail"
          />
          <VBtnToggle
            v-model="qbView"
            mandatory
            divided
            density="compact"
            variant="outlined"
            color="primary"
            class="state-filter-buttons"
          >
            <VBtn value="existing">
              <span>已存在</span>
              <span class="state-button-count">{{ Number(qbViewCounts.existing || 0) }}</span>
            </VBtn>
            <VBtn value="pending">
              <span>待下载</span>
              <span class="state-button-count">{{ Number(qbViewCounts.pending || 0) }}</span>
            </VBtn>
          </VBtnToggle>
          <VTooltip :text="qbMobileFiltersOpen ? '收起筛选' : '展开筛选'">
            <template #activator="{ props: tooltipProps }">
              <VBtn
                v-bind="tooltipProps"
                :icon="qbMobileFiltersOpen ? 'mdi-filter-minus-outline' : 'mdi-filter-outline'"
                size="small"
                variant="tonal"
                class="mobile-filter-toggle"
                :aria-label="qbMobileFiltersOpen ? '收起筛选' : '展开筛选'"
                @click="qbMobileFiltersOpen = !qbMobileFiltersOpen"
              />
            </template>
          </VTooltip>
          <VTextField
            v-model="qbKeyword"
            label="搜索名称或 Hash"
            prepend-inner-icon="mdi-magnify"
            density="compact"
            hide-details
            clearable
            class="qb-search mobile-filter-detail"
            @keyup.enter="reloadForFilter"
            @click:clear="reloadForFilter"
          />
          <VSpacer />
          <span class="management-total text-caption text-medium-emphasis">{{ total }} 项</span>
          <VTooltip v-if="qbView === 'pending'" text="核对当前筛选范围内所有待下载卡片，仅清理 qB 中已不存在的任务卡片">
            <template #activator="{ props: tooltipProps }">
              <VBtn
                v-bind="tooltipProps"
                icon="mdi-list-status"
                size="small"
                variant="tonal"
                :loading="qbPresenceChecking"
                :disabled="qbPresenceChecking || qbRefreshing || Boolean(batchAction) || loading"
                aria-label="核对任务"
                @click="checkQbPresence"
              />
            </template>
          </VTooltip>
          <VBtn
            color="primary"
            variant="tonal"
            prepend-icon="mdi-refresh"
            :loading="qbRefreshing"
            :disabled="qbRefreshing || qbPresenceChecking || !overview.plugin?.enabled"
            class="desktop-action-button"
            @click="refreshQb"
          >
            刷新识别
          </VBtn>
          <VTooltip text="刷新识别">
            <template #activator="{ props: tooltipProps }">
              <VBtn
                v-bind="tooltipProps"
                icon="mdi-refresh"
                size="small"
                color="primary"
                variant="tonal"
                class="mobile-action-button"
                :loading="qbRefreshing"
                :disabled="qbRefreshing || qbPresenceChecking || !overview.plugin?.enabled"
                aria-label="刷新识别"
                @click="refreshQb"
              />
            </template>
          </VTooltip>
          </div>
          <VAlert
            v-if="qbTask"
            :type="qbTask.state === 'failed' ? 'error' : 'info'"
            variant="tonal"
            density="compact"
            class="qb-task-status"
            :class="{ 'qb-task-status-idle': !qbRefreshing && qbTask.state !== 'failed' }"
          >
            <div class="qb-task-line">
              <span>{{ qbRefreshing ? '正在读取 QB、识别并核对本地库存' : `任务状态：${qbTask.state}` }}</span>
              <span>{{ qbTask.processed || 0 }}/{{ qbTask.total || 0 }}</span>
            </div>
            <VProgressLinear
              v-if="qbRefreshing"
              :model-value="qbProgress"
              height="4"
              class="mt-2"
            />
            <div v-if="qbTask.current_item" class="text-caption mt-1 text-truncate">
              {{ qbTask.current_item }}
            </div>
          </VAlert>
          <div
            v-if="rows.length"
            class="selection-bar management-selection-row"
            :class="{ 'has-selection': selectedKeys.length > 0, 'has-pagination': total > cardPageSize }"
          >
            <span>已选 {{ selectedKeys.length }} 项</span>
            <VBtn size="small" variant="text" @click="selectAllVisible">全选本页</VBtn>
            <VBtn size="small" variant="text" :disabled="!selectedKeys.length" @click="selectedKeys = []">取消选择</VBtn>
            <VSpacer />
            <div class="selection-actions">
              <VTooltip text="只删除选中的 qB 任务，保留已下载文件">
                <template #activator="{ props: tooltipProps }">
                  <VBtn
                    v-bind="tooltipProps"
                    size="small"
                    color="error"
                    variant="tonal"
                    prepend-icon="mdi-delete-outline"
                    :loading="batchAction === 'delete_qb_task'"
                    :disabled="!selectedItems.length || Boolean(batchAction) || qbRefreshing || qbPresenceChecking"
                    @click="deleteSelectedQbTasks"
                  >删除任务</VBtn>
                </template>
              </VTooltip>
            </div>
          <CardPagination
            v-if="total > cardPageSize"
            class="toolbar-pagination"
            :page="cardPage" :page-size="cardPageSize" :total="total"
            :disabled="loading || Boolean(batchAction) || Boolean(itemBusyKey)"
            @change="changeCardPage"
          />
          </div>
        </div>
        <div v-if="rows.length" class="poster-grid">
          <MediaPosterCard
            v-for="item in rows"
            :key="itemKey(item)"
            :item="item"
            mode="qb"
            :selected="selectedKeys.includes(itemKey(item))"
            :busy="itemBusyKey === itemKey(item)"
            :analysis-task="analysisTask"
            @analyze="runAnalysis"
            @toggle="toggleSelected"
            @refresh="refreshItem"
            @edit="openIdentify"
            @mark-unidentified="markUnidentified"
          />
        </div>
        <VEmptyState v-else-if="!loading" icon="mdi-download-box-outline" title="暂无 qB 任务" />
        <VProgressLinear v-if="loading" indeterminate color="primary" />
        <CardPagination
          v-if="total > cardPageSize"
          :page="cardPage" :page-size="cardPageSize" :total="total"
          :disabled="loading || Boolean(batchAction) || Boolean(itemBusyKey)"
          @change="changeCardPage"
        />
      </section>

      <section v-else-if="activeTab === 'files'">
        <FileManagerBrowser :api="api" />
      </section>

      <section v-else-if="activeTab === 'vt'">
        <VTabs v-model="vtTab" density="compact" color="primary" class="sub-tabs">
          <VTab value="rss_tasks">RSS任务</VTab>
          <VTab value="rss_history">RSS历史</VTab>
          <VTab value="sites">站点访问身份</VTab>
        </VTabs>
        <RssTaskEditor
          v-if="vtTab === 'rss_tasks'"
          :items="rssTasks"
          :downloaders="allQbDownloaders"
          :sites="siteIdentities"
          :loading="loading"
          :testing-task-id="rssTestingTaskId"
          :running-task-id="rssRunningTaskId"
          :running-mode="manualRunningMode"
          :stopping-task-id="manualStoppingTaskId"
          :rss-enabled="rssEnabled"
          :controlling="rssControlLoading"
          @save="saveRssTasks"
          @reload="loadActive"
          @test="testRssTask"
          @run="runRssTask"
          @stop="stopManualTask"
          @clear-manual="clearManualTask"
          @repair-manual-mandarin="repairManualMandarin"
          @control="controlRss"
        />
        <VDataTable
          v-else-if="vtTab === 'rss_history'"
          :headers="rssHistoryHeaders"
          :items="rows"
          :loading="loading"
          density="compact"
          item-value="id"
          :items-per-page="-1"
          hide-default-footer
          class="data-table"
          no-data-text="暂无 RSS 历史"
        >
          <template #item.updated_at="{ item }">
            {{ formatBeijingTime(item.updated_at) }}
          </template>
        </VDataTable>
        <VDataTable
          v-else
          :headers="siteHeaders"
          :items="siteIdentities"
          :loading="loading"
          density="compact"
          item-value="id"
          :items-per-page="-1"
          hide-default-footer
          class="data-table"
          no-data-text="暂无可用站点身份"
        >
          <template #item.enabled="{ item }">
            <VChip :color="item.enabled ? 'success' : 'default'" size="small" variant="tonal">
              {{ item.enabled ? '已启用' : '未启用' }}
            </VChip>
          </template>
          <template #item.ready="{ item }">
            <VChip :color="item.ready ? 'success' : 'warning'" size="small" variant="tonal">
              {{ item.ready ? '可用' : '未就绪' }}
            </VChip>
          </template>
        </VDataTable>
      </section>

      <section v-else-if="activeTab === 'tasks'">
        <div class="section-toolbar">
          <div class="section-count">{{ total }} 个失败任务</div>
          <VBtn
            size="small"
            variant="tonal"
            color="error"
            prepend-icon="mdi-delete-sweep-outline"
            :loading="clearingTasks"
            :disabled="loading || total === 0"
            @click="clearBackgroundTasks"
          >
            清除失败任务
          </VBtn>
        </div>
        <VDataTable
          :headers="taskHeaders"
          :items="rows"
          :loading="loading"
          density="compact"
          item-value="id"
          :items-per-page="-1"
          hide-default-footer
          class="data-table"
          no-data-text="暂无失败任务"
        >
          <template #item.state_text="{ item }">
            <VChip :color="taskStateColor(item.state_text === '部分失败' ? 'partial' : item.state)" size="small" variant="tonal">
              {{ item.state_text }}
            </VChip>
          </template>
          <template #item.updated_at="{ item }">
            {{ formatBeijingTime(item.updated_at) }}
          </template>
        </VDataTable>
      </section>
    </main>

    <ManualIdentifyDialog
      v-model="identifyDialog"
      :item="identifyItem"
      :categories="categoryOptions"
      :loading="Boolean(itemBusyKey)"
      @save="saveManualIdentify"
    />

    <VDialog v-model="rssTestDialog" max-width="1280">
      <VCard>
        <VCardTitle class="rss-test-title">
          <VIcon icon="mdi-rss" color="primary" />
          <span>{{ rssTestResult?.task?.name || 'RSS 测试结果' }}</span>
          <VSpacer />
          <VBtn
            icon="mdi-close"
            variant="text"
            aria-label="关闭"
            @click="rssTestDialog = false"
          />
        </VCardTitle>
        <VDivider />
        <VCardText v-if="rssTestResult" class="rss-test-content">
          <div class="rss-test-summary">
            <VChip size="small" variant="tonal">
              {{ rssTestResult.feed?.type?.toUpperCase() || 'RSS' }}
            </VChip>
            <VChip size="small" variant="tonal">
              共 {{ rssTestResult.counts?.total || 0 }} 条
            </VChip>
            <VChip size="small" color="success" variant="tonal">
              可处理 {{ rssTestResult.counts?.ready || 0 }}
            </VChip>
            <VChip size="small" variant="tonal">
              已过滤 {{ rssTestResult.counts?.filtered || 0 }}
            </VChip>
            <VChip size="small" color="warning" variant="tonal">
              缺少种子链接 {{ rssTestResult.counts?.missing_enclosure || 0 }}
            </VChip>
            <VChip size="small" color="info" variant="tonal">
              重复 {{ rssTestResult.counts?.duplicate || 0 }}
            </VChip>
            <VChip v-if="rssTestResult.truncated" size="small" color="warning" variant="tonal">
              仅显示前 {{ rssTestResult.items?.length || 0 }} 条
            </VChip>
          </div>
          <div v-if="rssTestResult.feed?.title" class="rss-feed-title">
            {{ rssTestResult.feed.title }}
          </div>
          <code class="rss-feed-url">{{ rssTestResult.feed?.final_url_masked }}</code>
          <VDataTable
            :headers="rssTestHeaders"
            :items="rssTestResult.items || []"
            density="compact"
            item-value="row_key"
            :items-per-page="-1"
            hide-default-footer
            class="data-table rss-test-table"
            no-data-text="RSS 中没有可解析条目"
          >
            <template #item.status="{ item }">
              <VChip :color="rssTestColor(item.status)" size="small" variant="tonal">
                {{ rssTestLabels[item.status] || item.status }}
              </VChip>
            </template>
            <template #item.enclosure_url_masked="{ item }">
              <code class="url-cell">{{ item.enclosure_url_masked || '-' }}</code>
            </template>
            <template #item.detail_url_masked="{ item }">
              <code class="url-cell">{{ item.detail_url_masked || '-' }}</code>
            </template>
          </VDataTable>
        </VCardText>
      </VCard>
    </VDialog>
  </div>
</template>

<style scoped>
.app-page {
  min-height: 100%;
  min-width: 0;
  background: rgb(var(--v-theme-background));
}

.topbar {
  position: sticky;
  top: 0;
  z-index: 12;
  border-bottom: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
}

.title-block {
  min-width: 0;
  line-height: 1.2;
}

.main-nav-row,
.sub-tabs {
  border-bottom: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
  background: rgb(var(--v-theme-surface));
}

.main-nav-row {
  display: flex;
  align-items: stretch;
  min-width: 0;
}

.main-tabs {
  flex: 1 1 auto;
  min-width: 0;
}

.global-runtime-controls {
  display: flex;
  min-width: 0;
  flex: 1 1 520px;
  align-items: center;
  gap: 8px;
  padding: 4px 10px;
  border-left: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
}

.global-queue-summary {
  display: flex;
  min-width: 0;
  flex: 0 1 auto;
  align-items: center;
  gap: 7px;
}

.global-queue-counts {
  color: rgba(var(--v-theme-on-surface), 0.68);
  font-size: 0.75rem;
  white-space: nowrap;
}

.global-message-chip {
  min-width: 0;
  max-width: 280px;
}

.global-message-chip :deep(.v-chip__content) {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.external-switch-controls {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 6px;
  padding: 4px 12px;
  border-left: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
}

.workspace {
  width: 100%;
  padding: 16px;
}

.metric-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 16px;
}

.metric-item {
  display: flex;
  min-height: 78px;
  flex-direction: column;
  justify-content: center;
  gap: 4px;
  padding: 12px 14px;
  border-radius: 6px;
}

.metric-item strong {
  font-size: 1.45rem;
  font-weight: 600;
}

.capability-table,
.data-table {
  border: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
  border-radius: 6px;
  overflow: hidden;
}

.management-filter-row {
  display: flex;
  min-height: 44px;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

.sticky-control-stack {
  position: sticky;
  top: 64px;
  z-index: 10;
  max-height: calc(100vh - 72px);
  margin: -4px -4px 12px;
  padding: 4px;
  overflow-y: auto;
  border-bottom: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
  background: rgb(var(--v-theme-background));
  box-shadow: 0 8px 14px rgba(0, 0, 0, 0.08);
}

.sticky-control-stack > :last-child {
  margin-bottom: 0;
}

.management-toolbar {
  padding: 8px;
  border: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
  border-radius: 6px;
}

.toolbar-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.mobile-filter-toggle,
.mobile-action-button {
  display: none !important;
}

.management-selection-row {
  margin-top: 8px;
  margin-bottom: 0;
  padding-top: 8px;
  border-top: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
}

.qb-search {
  flex: 1 1 240px;
  min-width: 200px;
  max-width: 380px;
}

.qb-task-status {
  margin-bottom: 12px;
}

.rss-test-title,
.rss-test-summary {
  display: flex;
  align-items: center;
}

.rss-test-title {
  min-height: 56px;
  gap: 10px;
}

.rss-test-title span {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.rss-test-content {
  display: grid;
  gap: 10px;
}

.rss-test-summary {
  flex-wrap: wrap;
  gap: 8px;
}

.rss-feed-title {
  font-weight: 600;
}

.rss-feed-url,
.url-cell {
  overflow-wrap: anywhere;
  white-space: normal;
}

.rss-test-table {
  max-height: min(65vh, 720px);
  overflow: auto;
}

.qb-task-line,
.progress-cell,
.media-cell,
.resource-cell {
  display: flex;
  min-width: 0;
}

.qb-task-line {
  justify-content: space-between;
  gap: 12px;
}

.progress-cell {
  min-width: 80px;
  align-items: center;
  gap: 8px;
}

.progress-cell .v-progress-linear {
  min-width: 48px;
}

.media-cell {
  flex-direction: column;
  line-height: 1.35;
}

.media-cell strong {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.resource-cell {
  flex-direction: column;
  gap: 5px;
  line-height: 1.35;
}

.resource-token-line {
  overflow-wrap: anywhere;
}

.customization-line {
  overflow-wrap: anywhere;
  color: rgb(var(--v-theme-primary));
}

.customization-line strong {
  margin-right: 5px;
  font-weight: 600;
}

.resource-meta-line {
  display: flex;
  min-height: 20px;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.recognition-tooltip {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding-block: 4px;
}

.recognition-tooltip code {
  white-space: normal;
  overflow-wrap: anywhere;
}

.filter-control {
  flex: 0 1 190px;
  min-width: 150px;
}

.media-type-filter {
  flex-basis: 170px;
}

.state-filter-buttons {
  flex: 0 1 auto;
  min-width: 0;
  flex-wrap: wrap;
}

.state-filter-buttons .v-btn {
  min-width: 0;
  padding-inline: 9px;
}

.state-button-count {
  display: inline-flex;
  min-width: 18px;
  height: 18px;
  align-items: center;
  justify-content: center;
  margin-left: 6px;
  padding-inline: 5px;
  border: 1px solid rgba(var(--v-theme-on-surface), 0.2);
  border-radius: 9px;
  background: rgba(var(--v-theme-on-surface), 0.08);
  font-size: 0.68rem;
  font-variant-numeric: tabular-nums;
  line-height: 1;
}

.v-btn--active .state-button-count {
  border-color: rgba(var(--v-theme-primary), 0.5);
  background: rgba(var(--v-theme-primary), 0.2);
}

.rss-task-filter {
  flex: 0 1 300px;
  min-width: 220px;
  max-width: 340px;
}

.rss-task-filter-summary {
  display: block;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.section-count {
  color: rgba(var(--v-theme-on-surface), 0.68);
  font-size: 0.8rem;
}

.section-toolbar {
  display: flex;
  min-height: 36px;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 10px;
}

.selection-bar {
  display: flex;
  min-height: 38px;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 12px;
  color: rgba(var(--v-theme-on-surface), 0.68);
  font-size: 0.8rem;
}

.selection-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.management-selection-row.selection-bar {
  flex-wrap: nowrap;
  overflow-x: auto;
}

.management-selection-row > *,
.management-selection-row .selection-actions .v-btn {
  flex-shrink: 0;
}

.management-selection-row .selection-actions,
.management-selection-row .toolbar-pagination {
  flex-wrap: nowrap;
}

.management-selection-row .toolbar-pagination {
  margin-left: 8px;
  padding: 0;
}

.toolbar-pagination :deep(.v-pagination__list) {
  flex-wrap: nowrap;
}

.poster-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
  gap: 20px;
  align-items: start;
}

.sub-tabs {
  margin: -16px -16px 14px;
  padding-inline: 8px;
}

@media (max-width: 1400px) {
  .main-nav-row {
    flex-wrap: wrap;
  }

  .main-tabs {
    flex-basis: 100%;
  }

  .global-runtime-controls,
  .external-switch-controls {
    border-top: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
  }

  .global-runtime-controls {
    border-left: 0;
  }
}

@media (max-width: 760px) {
  .main-nav-row {
    flex-wrap: wrap;
  }

  .main-tabs {
    flex-basis: 100%;
  }

  .global-runtime-controls {
    width: 100%;
    flex-basis: 100%;
    flex-wrap: wrap;
    border-top: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
    border-left: 0;
  }

  .global-message-chip {
    max-width: min(100%, 360px);
  }

  .external-switch-controls {
    width: 100%;
    justify-content: flex-end;
    border-top: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
    border-left: 0;
  }

  .workspace {
    padding: 10px;
  }

  .metric-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .sub-tabs {
    margin: -10px -10px 10px;
  }

  .filter-control {
    flex: 1 1 160px;
  }

  .sticky-control-stack {
    top: 64px;
    max-height: none;
    margin-inline: 0;
    overflow: visible;
  }

  .management-toolbar {
    padding: 5px;
  }

  .management-filter-row {
    min-height: 38px;
    gap: 6px;
  }

  .management-filter-row > .v-spacer,
  .management-total,
  .desktop-action-button {
    display: none !important;
  }

  .mobile-filter-toggle,
  .mobile-action-button {
    display: inline-flex !important;
    flex: 0 0 auto;
  }

  .mobile-filter-toggle {
    order: 2;
  }

  .state-filter-buttons {
    width: calc(100% - 42px);
    max-width: calc(100% - 42px);
    flex: 1 1 calc(100% - 42px);
    order: 1;
    flex-wrap: nowrap;
    overflow-x: auto;
    overflow-y: hidden;
    scrollbar-width: none;
  }

  .state-filter-buttons::-webkit-scrollbar {
    display: none;
  }

  .state-filter-buttons .v-btn {
    flex: 0 0 auto;
    min-height: 34px;
    padding-inline: 8px;
  }

  .state-button-count {
    min-width: 16px;
    height: 16px;
    margin-left: 4px;
    padding-inline: 4px;
  }

  .management-filter-row .mobile-filter-detail {
    display: none !important;
  }

  .management-filter-row.filters-expanded .mobile-filter-detail {
    display: flex !important;
    width: 100%;
    max-width: none;
    flex: 1 1 100%;
    order: 5;
  }

  .rss-task-filter {
    flex: 1 1 100%;
    max-width: none;
  }

  .toolbar-actions {
    flex: 1 1 100%;
    justify-content: flex-end;
    order: 4;
    flex-wrap: nowrap;
  }

  .management-filter-row > .mobile-action-button {
    order: 4;
    margin-left: auto;
  }

  .management-selection-row:not(.has-selection):not(.has-pagination) {
    display: none;
  }

  .management-selection-row.has-selection {
    min-height: 38px;
    margin-top: 5px;
    padding-top: 5px;
    flex-wrap: nowrap;
    overflow-x: auto;
    overflow-y: hidden;
    scrollbar-width: none;
  }

  .management-selection-row.has-selection::-webkit-scrollbar {
    display: none;
  }

  .management-selection-row.has-selection > *,
  .management-selection-row .selection-actions,
  .management-selection-row .selection-actions .v-btn {
    flex: 0 0 auto;
  }

  .management-selection-row .selection-actions {
    flex-wrap: nowrap;
  }

  .qb-task-status-idle {
    display: none;
  }

  .poster-grid {
    grid-template-columns: repeat(auto-fill, minmax(165px, 1fr));
    gap: 12px;
  }
}
</style>
