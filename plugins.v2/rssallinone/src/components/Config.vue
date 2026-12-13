<script setup>
import { computed, onMounted, ref } from 'vue'

const props = defineProps({
  initialConfig: {
    type: Object,
    default: () => ({}),
  },
})

const emit = defineEmits(['save', 'close'])

const defaultRoutes = [
  {
    name: 'UP',
    prefix: '/MP',
    link_roots: {
      movie: '/MP/电影UP',
      series: '/MP/剧集UP',
      default: '',
    },
    enabled: true,
  },
  {
    name: 'SSD',
    prefix: '/SSD',
    link_roots: {
      movie: '',
      series: '',
      default: '/SSD/云盘/l',
    },
    enabled: true,
  },
]

const defaults = {
  enabled: false,
  database_filename: 'rssallinone.db',
  inventory_root: '/SSD/云盘/strm/影视库',
  media_analysis_enabled: false,
  intro_detection_enabled: true,
  mediainfo_path_mappings: [],
  mediainfo_ffmpeg: '',
  mediainfo_ffprobe: '',
  source_routes: defaultRoutes,
  cd2_grpc_addr: '',
  cd2_token: '',
  cd2_dest_root: '',
  pending_import_cron: '0 1 * * *',
  cd2_discovery_timeout: 180,
  cd2_card_timeout: 7200,
  cd2_poll_interval: 10,
  cd2_transfer_grace: 20,
  cd2_risk_cooldown: 1800,
  cd2_risk_retry_limit: 3,
  catchup_base_url: '',
  catchup_page_id: '',
  catchup_token: '',
  scan_base_url: '',
  scan_username: '',
  scan_password: '',
  scan_setting_name: '',
  scan_target_name: '',
  emby_scan_base_url: '',
  emby_scan_api_key: '',
  scan_callback_secret: '',
  scan_callback_server_name: '',
  scan_callback_server_id: '',
  scan_callback_task_id: '',
  scan_callback_task_name: '',
  scan_callback_timeout: 7200,
}

const config = ref({ ...defaults })
const section = ref('general')
const stagingRoots = computed(() => {
  const roots = []
  for (const route of config.value.source_routes || []) {
    if (route.enabled === false) continue
    for (const value of Object.values(route.link_roots || {})) {
      const path = String(value || '').trim()
      if (path && !roots.includes(path)) roots.push(path)
    }
  }
  return roots
})

function clone(value) {
  return JSON.parse(JSON.stringify(value))
}

function parseStructured(value, fallback) {
  if (typeof value !== 'string') return value ?? fallback
  try {
    return JSON.parse(value)
  } catch {
    return fallback
  }
}

function normalizeRoute(route = {}, index = 0) {
  return {
    name: route.name || `路由${index + 1}`,
    prefix: route.prefix || '',
    link_roots: {
      movie: route.link_roots?.movie || '',
      series: route.link_roots?.series || '',
      default: route.link_roots?.default || '',
    },
    enabled: route.enabled !== false,
  }
}

function normalizeConfig(initial = {}) {
  const next = {
    ...clone(defaults),
    ...clone(initial),
  }
  const routeValue = parseStructured(initial.source_routes, defaultRoutes)
  const routes = Array.isArray(routeValue) ? routeValue : defaultRoutes
  next.source_routes = routes.map(normalizeRoute)
  const mappings = parseStructured(initial.mediainfo_path_mappings, [])
  next.mediainfo_path_mappings = Array.isArray(mappings)
    ? mappings.map(row => ({ strm_root: row.strm_root || '', json_root: row.json_root || '' }))
    : []
  delete next.category_groups
  delete next.cd2_plugin_staging_root
  return next
}

function save() {
  emit('save', clone(config.value))
}

function addRoute() {
  config.value.source_routes.push(normalizeRoute({}, config.value.source_routes.length))
}

function removeRoute(index) {
  config.value.source_routes.splice(index, 1)
}

onMounted(() => {
  config.value = normalizeConfig(props.initialConfig || {})
})
</script>

<template>
  <div class="config-root">
    <VToolbar density="comfortable" color="transparent">
      <div class="text-h6 ms-3">RSS一条龙配置</div>
      <VSpacer />
      <VTooltip text="保存">
        <template #activator="{ props: tooltipProps }">
          <VBtn
            v-bind="tooltipProps"
            icon="mdi-content-save"
            variant="text"
            color="primary"
            aria-label="保存"
            @click="save"
          />
        </template>
      </VTooltip>
      <VTooltip text="关闭">
        <template #activator="{ props: tooltipProps }">
          <VBtn
            v-bind="tooltipProps"
            icon="mdi-close"
            variant="text"
            aria-label="关闭"
            @click="emit('close')"
          />
        </template>
      </VTooltip>
    </VToolbar>
    <VDivider />

    <VTabs v-model="section" density="compact" color="primary" class="config-tabs">
      <VTab value="general">常规</VTab>
      <VTab value="cd2">CloudDrive2</VTab>
      <VTab value="analysis">媒体信息与片头</VTab>
      <VTab value="external">外部联动</VTab>
    </VTabs>

    <VWindow v-model="section" class="config-window">
      <VWindowItem value="general">
        <VRow>
          <VCol cols="12" md="4">
            <VSwitch v-model="config.enabled" label="启用插件" color="primary" />
          </VCol>
          <VCol cols="12" md="8">
            <VTextField
              v-model="config.database_filename"
              label="状态数据库文件名"
              hint="保存在 MoviePilot 分配的插件数据目录"
              persistent-hint
            />
          </VCol>
          <VCol cols="12">
            <VTextField
              v-model="config.inventory_root"
              label="最终媒体库根目录"
              placeholder="/SSD/云盘/strm/影视库"
            />
          </VCol>
          <VCol cols="12">
            <div class="config-section-header">
              <div class="text-subtitle-2">源路径路由</div>
              <VBtn
                size="small"
                variant="text"
                prepend-icon="mdi-plus"
                @click="addRoute"
              >
                添加路由
              </VBtn>
            </div>
            <VTable density="compact" class="route-table">
              <thead>
                <tr>
                  <th>启用</th>
                  <th>名称</th>
                  <th>源路径前缀</th>
                  <th>电影硬链接根目录</th>
                  <th>剧集硬链接根目录</th>
                  <th>默认硬链接根目录</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(route, index) in config.source_routes" :key="`${route.name}-${index}`">
                  <td><VSwitch v-model="route.enabled" density="compact" hide-details /></td>
                  <td><VTextField v-model="route.name" density="compact" hide-details /></td>
                  <td><VTextField v-model="route.prefix" density="compact" hide-details /></td>
                  <td><VTextField v-model="route.link_roots.movie" density="compact" hide-details /></td>
                  <td><VTextField v-model="route.link_roots.series" density="compact" hide-details /></td>
                  <td><VTextField v-model="route.link_roots.default" density="compact" hide-details /></td>
                  <td>
                    <VTooltip text="删除路由">
                      <template #activator="{ props: tooltipProps }">
                        <VBtn
                          v-bind="tooltipProps"
                          icon="mdi-delete-outline"
                          size="small"
                          variant="text"
                          color="error"
                          aria-label="删除路由"
                          @click="removeRoute(index)"
                        />
                      </template>
                    </VTooltip>
                  </td>
                </tr>
              </tbody>
            </VTable>
          </VCol>
        </VRow>
      </VWindowItem>

      <VWindowItem value="cd2">
        <div class="settings-section-title">CloudDrive2 连接与路径</div>
        <VRow>
          <VCol cols="12" md="6">
            <VTextField
              v-model="config.cd2_grpc_addr"
              label="CD2 gRPC 地址 *"
              placeholder="192.168.110.31:19798"
              hint="只填写 IP:端口，不包含 http://"
              persistent-hint
            />
          </VCol>
          <VCol cols="12" md="6">
            <VTextField
              v-model="config.cd2_token"
              label="CD2 访问令牌 *"
              type="password"
              autocomplete="new-password"
            />
          </VCol>
          <VCol cols="12" md="6">
            <VTextField
              v-model="config.cd2_dest_root"
              label="CD2 云端上传目标根目录 *"
              placeholder="/115/影视库"
              hint="优先填 CD2 gRPC 中的云盘路径；填写本机挂载路径时会自动校正"
              persistent-hint
            />
          </VCol>
          <VCol cols="12" md="6">
            <VTextField
              v-model="config.pending_import_cron"
              label="待入库 CRON *"
              placeholder="30 1 * * *"
              hint="五段 CRON；只在存在待入库卡片时启动处理"
              persistent-hint
            />
          </VCol>
          <VCol cols="12">
            <div class="text-caption text-medium-emphasis mb-2">自动使用的本地硬链接根目录</div>
            <div class="staging-root-list">
              <VChip
                v-for="root in stagingRoots"
                :key="root"
                size="small"
                variant="tonal"
                color="info"
              >
                {{ root }}
              </VChip>
              <span v-if="!stagingRoots.length" class="text-caption text-error">
                源路径路由中没有可用的硬链接根目录
              </span>
            </div>
          </VCol>
        </VRow>

        <VExpansionPanels variant="accordion" class="advanced-panels">
          <VExpansionPanel title="CD2 上传与恢复参数">
            <VExpansionPanelText>
              <VRow>
                <VCol cols="12" md="4">
                  <VTextField
                    v-model.number="config.cd2_discovery_timeout"
                    label="上传任务发现超时（秒）"
                    type="number"
                  />
                </VCol>
                <VCol cols="12" md="4">
                  <VTextField
                    v-model.number="config.cd2_card_timeout"
                    label="单卡最终超时（秒）"
                    type="number"
                  />
                </VCol>
                <VCol cols="12" md="4">
                  <VTextField
                    v-model.number="config.cd2_poll_interval"
                    label="CD2 活跃轮询（秒）"
                    type="number"
                  />
                </VCol>
                <VCol cols="12" md="4">
                  <VTextField
                    v-model.number="config.cd2_transfer_grace"
                    label="真实传输观察期（秒）"
                    type="number"
                  />
                </VCol>
                <VCol cols="12" md="4">
                  <VTextField
                    v-model.number="config.cd2_risk_cooldown"
                    label="风控暂停时间（秒）"
                    type="number"
                  />
                </VCol>
                <VCol cols="12" md="4">
                  <VTextField
                    v-model.number="config.cd2_risk_retry_limit"
                    label="连续风控停止阈值"
                    type="number"
                  />
                </VCol>
              </VRow>
            </VExpansionPanelText>
          </VExpansionPanel>
        </VExpansionPanels>
      </VWindowItem>

      <VWindowItem value="analysis">
        <VRow>
          <VCol cols="12" md="6">
            <VSwitch v-model="config.media_analysis_enabled" label="预计算媒体信息并生成 JSON" color="primary" />
          </VCol>
          <VCol cols="12" md="6">
            <VSwitch v-model="config.intro_detection_enabled" label="检测剧集片头（前 10 分钟，同季至少 2 集）" color="primary" :disabled="!config.media_analysis_enabled" />
          </VCol>
          <VCol cols="12">
            <div class="config-section-header">
              <div class="text-subtitle-2">NAS 目录映射</div>
              <VBtn size="small" variant="text" prepend-icon="mdi-plus" @click="config.mediainfo_path_mappings.push({ strm_root: config.inventory_root, json_root: '' })">添加映射</VBtn>
            </div>
            <VRow v-for="(mapping, index) in config.mediainfo_path_mappings" :key="index" align="center">
              <VCol cols="12" md="5">
                <VTextField v-model="mapping.strm_root" label="STRM 根目录" placeholder="/SSD/云盘/strm/影视库" />
              </VCol>
              <VCol cols="10" md="6">
                <VTextField v-model="mapping.json_root" label="JSON 根目录" placeholder="/SSD/云盘/json/SSD/云盘/strm/影视库" />
              </VCol>
              <VCol cols="2" md="1">
                <VTooltip text="删除映射">
                  <template #activator="{ props: tooltipProps }">
                    <VBtn v-bind="tooltipProps" icon="mdi-delete-outline" variant="text" aria-label="删除媒体信息目录映射" @click="config.mediainfo_path_mappings.splice(index, 1)" />
                  </template>
                </VTooltip>
              </VCol>
            </VRow>
          </VCol>
          <VCol cols="12" md="6">
            <VTextField v-model="config.mediainfo_ffmpeg" label="FFmpeg 可执行文件路径" placeholder="自动查找 ffmpeg" />
          </VCol>
          <VCol cols="12" md="6">
            <VTextField v-model="config.mediainfo_ffprobe" label="FFprobe 可执行文件路径" placeholder="自动查找 ffprobe" />
          </VCol>
        </VRow>
      </VWindowItem>

      <VWindowItem value="external">
        <div class="settings-section-title">追更控制（Emby）</div>
        <VRow>
          <VCol cols="12" md="5">
            <VTextField
              v-model="config.catchup_base_url"
              label="追更 Emby 地址 *"
              placeholder="http://192.168.110.31:8096"
            />
          </VCol>
          <VCol cols="12" md="3">
            <VTextField
              v-model="config.catchup_page_id"
              label="追更插件 PageId *"
              placeholder="63c322:Settings"
            />
          </VCol>
          <VCol cols="12" md="4">
            <VTextField
              v-model="config.catchup_token"
              label="追更 Emby Token *"
              type="password"
              autocomplete="new-password"
            />
          </VCol>
        </VRow>

        <VDivider class="settings-divider" />
        <div class="settings-section-title">外部扫库控制（SA）</div>
        <VRow>
          <VCol cols="12" md="4">
            <VTextField
              v-model="config.scan_base_url"
              label="SA 系统地址 *"
              placeholder="http://192.168.110.31:8095"
            />
          </VCol>
          <VCol cols="12" md="4">
            <VTextField v-model="config.scan_username" label="SA 登录账号 *" />
          </VCol>
          <VCol cols="12" md="4">
            <VTextField
              v-model="config.scan_password"
              label="SA 登录密码 *"
              type="password"
              autocomplete="new-password"
            />
          </VCol>
          <VCol cols="12" md="6">
            <VTextField
              v-model="config.scan_setting_name"
              label="SA 扫库配置名 *"
              placeholder="emby_server"
            />
          </VCol>
          <VCol cols="12" md="6">
            <VTextField
              v-model="config.scan_target_name"
              label="SA 扫库节点名 *"
              hint="必须和 SA 配置中的节点名称完全一致"
              persistent-hint
            />
          </VCol>
        </VRow>

        <VDivider class="settings-divider" />
        <div class="settings-section-title">Emby 扫库与完成回调</div>
        <VRow>
          <VCol cols="12" md="6">
            <VTextField
              v-model="config.emby_scan_base_url"
              label="扫库 Emby 地址 *"
              placeholder="http://192.168.110.31:8096"
              hint="待入库完成后直接调用此 Emby 刷新媒体库"
              persistent-hint
            />
          </VCol>
          <VCol cols="12" md="6">
            <VTextField
              v-model="config.emby_scan_api_key"
              label="扫库 Emby API Key *"
              type="password"
              autocomplete="new-password"
            />
          </VCol>
          <VCol cols="12" md="6">
            <VTextField
              v-model="config.scan_callback_secret"
              label="回调密钥 *"
              type="password"
              autocomplete="new-password"
            />
          </VCol>
          <VCol cols="12" md="6">
            <VTextField
              v-model="config.scan_callback_server_name"
              label="Emby 服务器名称 *"
              hint="必须与 Emby 回调 JSON 中的 Server.Name 完全一致"
              persistent-hint
            />
          </VCol>
          <VCol cols="12" md="6">
            <VTextField
              v-model="config.scan_callback_server_id"
              label="Emby 服务器 ID"
              hint="可选；填写后还会校验回调 JSON 中的 Server.Id"
              persistent-hint
            />
          </VCol>
          <VCol cols="12" md="6">
            <VTextField
              v-model="config.scan_callback_task_id"
              label="Emby 扫库任务 ID"
              hint="任务 ID 与任务名称至少填写一项；优先使用 ID"
              persistent-hint
            />
          </VCol>
          <VCol cols="12" md="6">
            <VTextField
              v-model="config.scan_callback_task_name"
              label="Emby 扫库任务名称"
              hint="任务 ID 与任务名称至少填写一项"
              persistent-hint
            />
          </VCol>
        </VRow>

        <VExpansionPanels variant="accordion" class="advanced-panels">
          <VExpansionPanel title="回调高级参数">
            <VExpansionPanelText>
              <VRow>
                <VCol cols="12" md="4">
                  <VTextField
                    v-model.number="config.scan_callback_timeout"
                    label="扫库状态检查间隔（秒）"
                    hint="到达间隔后查询 Emby；仍在扫库则按相同间隔继续等待"
                    persistent-hint
                    type="number"
                  />
                </VCol>
              </VRow>
            </VExpansionPanelText>
          </VExpansionPanel>
        </VExpansionPanels>
      </VWindowItem>
    </VWindow>
  </div>
</template>

<style scoped>
.config-root {
  min-width: 0;
}

.config-tabs {
  border-bottom: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
}

.config-window {
  padding: 16px;
}

.config-section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 6px;
}

.settings-section-title {
  margin: 2px 0 14px;
  font-size: 14px;
  font-weight: 700;
}

.settings-divider {
  margin: 10px 0 18px;
}

.advanced-panels {
  margin-top: 8px;
}

.staging-root-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.route-table {
  border: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
  border-radius: 6px;
  overflow-x: auto;
}

.route-table th {
  white-space: nowrap;
}

.route-table td {
  min-width: 150px;
  padding: 6px;
}

.route-table td:first-child,
.route-table td:last-child {
  min-width: 64px;
  width: 64px;
}
</style>
