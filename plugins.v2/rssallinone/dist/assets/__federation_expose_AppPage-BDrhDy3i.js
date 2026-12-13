import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { _ as _export_sfc } from './_plugin-vue_export-helper-pcqpp-6-.js';

const {toDisplayString:_toDisplayString$5,createElementVNode:_createElementVNode$5,resolveComponent:_resolveComponent$5,createVNode:_createVNode$5,createTextVNode:_createTextVNode$4,withCtx:_withCtx$4,mergeProps:_mergeProps$2,openBlock:_openBlock$5,createBlock:_createBlock$4,createCommentVNode:_createCommentVNode$4,renderList:_renderList$3,Fragment:_Fragment$3,createElementBlock:_createElementBlock$4,withModifiers:_withModifiers$1} = await importShared('vue');


const _hoisted_1$5 = { class: "rss-editor" };
const _hoisted_2$5 = { class: "rss-toolbar" };
const _hoisted_3$4 = { class: "text-caption text-medium-emphasis" };
const _hoisted_4$4 = { class: "task-title" };
const _hoisted_5$3 = { class: "switch-grid" };

const {computed: computed$5,nextTick,ref: ref$2,watch: watch$2} = await importShared('vue');



const _sfc_main$5 = {
  __name: 'RssTaskEditor',
  props: {
  items: { type: Array, default: () => [] },
  downloaders: { type: Array, default: () => [] },
  sites: { type: Array, default: () => [] },
  loading: { type: Boolean, default: false },
  testingTaskId: { type: String, default: '' },
  runningTaskId: { type: String, default: '' },
  runningMode: { type: String, default: '' },
  stoppingTaskId: { type: String, default: '' },
  rssEnabled: { type: Boolean, default: true },
  controlling: { type: Boolean, default: false },
},
  emits: ['save', 'reload', 'test', 'run', 'stop', 'clear-manual', 'repair-manual-mandarin', 'control'],
  setup(__props, { emit: __emit }) {

const props = __props;

const emit = __emit;

const tasks = ref$2([]);
const expanded = ref$2([]);
const hasSyncedProps = ref$2(false);
let lastPropsSignature = '';

const booleanOptions = [
  { key: 'pause_on_add', label: '添加种子时暂停' },
  { key: 'push_torrent_file', label: '推送种子文件' },
  { key: 'recognize_cn', label: '识别国语' },
  { key: 'recognize_fx', label: '识别特效' },
  { key: 'add_chinese_title', label: '添加中文标题' },
  { key: 'import_enabled', label: '入库' },
  { key: 'realtime_hardlink_enabled', label: '完成后创建实时硬链接' },
  { key: 'rename_enabled', label: '重命名' },
  { key: 'download_enabled', label: '下载' },
  { key: 'delete_files', label: '删除文件' },
  { key: 'hr_enabled', label: 'HR保护' },
];

const taskTypeOptions = [
  { title: 'RSS任务', value: 'rss' },
  { title: '手动添加', value: 'manual' },
];

const downloaderOptions = computed$5(() => props.downloaders.map(item => ({
  title: `${item.name}${item.default ? ' · 默认' : ''}${item.ready ? '' : ' · 未就绪'}`,
  value: item.name,
  disabled: !item.enabled,
})));

const siteOptions = computed$5(() => [
  { title: '不使用站点标签识别', value: '' },
  ...props.sites.map(item => ({
    title: `${item.name || item.domain}${item.enabled ? '' : ' · 未启用'}`,
    value: String(item.id || ''),
  })),
]);

function clone(value) {
  return JSON.parse(JSON.stringify(value))
}

function newId() {
  return globalThis.crypto?.randomUUID?.().replaceAll('-', '')
    || `rss-${Date.now()}-${Math.random().toString(16).slice(2)}`
}

function defaultConfig() {
  return {
    task_type: 'rss',
    rss_url: '',
    qb_downloader: '',
    rss_cron: '*/10 * * * *',
    save_path: '',
    qb_category: '',
    name_contains: '',
    start_cron: '*/5 * * * *',
    delete_after_minutes: 0,
    upload_limit_kbps: 0,
    rename_rules: '',
    site_id: '',
    cn_keywords: '国语,国配',
    pause_on_add: true,
    push_torrent_file: false,
    recognize_cn: false,
    recognize_fx: false,
    add_chinese_title: false,
    import_enabled: true,
    realtime_hardlink_enabled: false,
    realtime_source_root: '',
    realtime_link_root: '',
    rename_enabled: false,
    download_enabled: true,
    delete_files: false,
    hr_enabled: false,
    hr_cron: '30 3 * * *',
    local_path: '',
    process_local_files: false,
    force_reprocess_local: false,
    local_initialized: false,
    local_initialized_at: '',
    local_path_fingerprint: '',
    query_interval: 60,
  }
}

function normalizeTask(item = {}, index = 0) {
  return {
    ...clone(item),
    id: item.id || newId(),
    name: item.name || `RSS任务 ${index + 1}`,
    enabled: item.enabled !== false && item.enabled !== 0,
    position: index,
    config: {
      ...defaultConfig(),
      ...(clone(item.config || {})),
    },
  }
}

function addTask() {
  const task = normalizeTask({}, tasks.value.length);
  tasks.value.push(task);
  expanded.value = [...expanded.value, task.id];
}

function removeTask(index) {
  const [removed] = tasks.value.splice(index, 1);
  expanded.value = expanded.value.filter(id => id !== removed?.id);
  tasks.value.forEach((task, position) => { task.position = position; });
}

function saveTasks() {
  emit('save', tasks.value.map((task, position) => ({
    ...clone(task),
    position,
  })));
}

function testTask(task, position) {
  emit('test', {
    ...clone(task),
    position,
  });
}

function keepExpanded(taskId) {
  if (!taskId || expanded.value.includes(taskId)) return
  expanded.value = [...expanded.value, taskId];
}

function keepTaskExpanded(taskId) {
  // Vuetify may emit the panel model update after the select value update.
  // Re-apply the current task on the next tick so changing task type cannot
  // close the editor that is being edited.
  nextTick(() => keepExpanded(taskId));
}

watch$2(
  () => props.items,
  value => {
    const items = value || [];
    const signature = JSON.stringify(items);

    // Parent refreshes can replace the array while an editor is open. Ignore
    // equivalent snapshots so local, unsaved edits are not overwritten.
    if (hasSyncedProps.value && signature === lastPropsSignature) return

    const nextTasks = items.map(normalizeTask);
    const expandedIds = new Set(expanded.value);
    tasks.value = nextTasks;
    lastPropsSignature = signature;

    if (!hasSyncedProps.value) {
      expanded.value = [];
      hasSyncedProps.value = true;
      return
    }

    expanded.value = nextTasks
      .map(task => task.id)
      .filter(id => expandedIds.has(id));
  },
  { immediate: true },
);

return (_ctx, _cache) => {
  const _component_VSpacer = _resolveComponent$5("VSpacer");
  const _component_VBtn = _resolveComponent$5("VBtn");
  const _component_VTooltip = _resolveComponent$5("VTooltip");
  const _component_VAlert = _resolveComponent$5("VAlert");
  const _component_VSwitch = _resolveComponent$5("VSwitch");
  const _component_VChip = _resolveComponent$5("VChip");
  const _component_VExpansionPanelTitle = _resolveComponent$5("VExpansionPanelTitle");
  const _component_VTextField = _resolveComponent$5("VTextField");
  const _component_VCol = _resolveComponent$5("VCol");
  const _component_VSelect = _resolveComponent$5("VSelect");
  const _component_VTextarea = _resolveComponent$5("VTextarea");
  const _component_VRow = _resolveComponent$5("VRow");
  const _component_VDivider = _resolveComponent$5("VDivider");
  const _component_VExpansionPanelText = _resolveComponent$5("VExpansionPanelText");
  const _component_VExpansionPanel = _resolveComponent$5("VExpansionPanel");
  const _component_VExpansionPanels = _resolveComponent$5("VExpansionPanels");

  return (_openBlock$5(), _createElementBlock$4("div", _hoisted_1$5, [
    _createElementVNode$5("div", _hoisted_2$5, [
      _createElementVNode$5("span", _hoisted_3$4, _toDisplayString$5(tasks.value.length) + " 条任务", 1),
      _createVNode$5(_component_VSpacer),
      _createVNode$5(_component_VBtn, {
        "prepend-icon": __props.rssEnabled ? 'mdi-pause-circle-outline' : 'mdi-play-circle-outline',
        color: __props.rssEnabled ? 'warning' : 'success',
        variant: "tonal",
        loading: __props.controlling,
        onClick: _cache[0] || (_cache[0] = $event => (emit('control', !__props.rssEnabled)))
      }, {
        default: _withCtx$4(() => [
          _createTextVNode$4(_toDisplayString$5(__props.rssEnabled ? '暂停 RSS 调度' : '恢复 RSS 调度'), 1)
        ]),
        _: 1
      }, 8, ["prepend-icon", "color", "loading"]),
      _createVNode$5(_component_VTooltip, { text: "重新读取" }, {
        activator: _withCtx$4(({ props: tooltipProps }) => [
          _createVNode$5(_component_VBtn, _mergeProps$2(tooltipProps, {
            icon: "mdi-refresh",
            variant: "text",
            loading: __props.loading,
            "aria-label": "重新读取",
            onClick: _cache[1] || (_cache[1] = $event => (emit('reload')))
          }), null, 16, ["loading"])
        ]),
        _: 1
      }),
      _createVNode$5(_component_VBtn, {
        "prepend-icon": "mdi-plus",
        variant: "text",
        onClick: addTask
      }, {
        default: _withCtx$4(() => [...(_cache[10] || (_cache[10] = [
          _createTextVNode$4(" 添加任务 ", -1)
        ]))]),
        _: 1
      }),
      _createVNode$5(_component_VBtn, {
        "prepend-icon": "mdi-content-save",
        color: "primary",
        variant: "tonal",
        loading: __props.loading,
        onClick: saveTasks
      }, {
        default: _withCtx$4(() => [...(_cache[11] || (_cache[11] = [
          _createTextVNode$4(" 保存 ", -1)
        ]))]),
        _: 1
      }, 8, ["loading"])
    ]),
    (tasks.value.length === 0)
      ? (_openBlock$5(), _createBlock$4(_component_VAlert, {
          key: 0,
          type: "info",
          variant: "tonal"
        }, {
          default: _withCtx$4(() => [...(_cache[12] || (_cache[12] = [
            _createTextVNode$4(" 暂无 RSS 任务 ", -1)
          ]))]),
          _: 1
        }))
      : (_openBlock$5(), _createBlock$4(_component_VExpansionPanels, {
          key: 1,
          modelValue: expanded.value,
          "onUpdate:modelValue": _cache[9] || (_cache[9] = $event => ((expanded).value = $event)),
          multiple: "",
          class: "task-panels"
        }, {
          default: _withCtx$4(() => [
            (_openBlock$5(true), _createElementBlock$4(_Fragment$3, null, _renderList$3(tasks.value, (task, index) => {
              return (_openBlock$5(), _createBlock$4(_component_VExpansionPanel, {
                key: task.id,
                value: task.id
              }, {
                default: _withCtx$4(() => [
                  _createVNode$5(_component_VExpansionPanelTitle, null, {
                    default: _withCtx$4(() => [
                      _createElementVNode$5("div", _hoisted_4$4, [
                        _createVNode$5(_component_VSwitch, {
                          modelValue: task.enabled,
                          "onUpdate:modelValue": $event => ((task.enabled) = $event),
                          density: "compact",
                          "hide-details": "",
                          color: "primary",
                          onClick: _cache[2] || (_cache[2] = _withModifiers$1(() => {}, ["stop"]))
                        }, null, 8, ["modelValue", "onUpdate:modelValue"]),
                        _createElementVNode$5("strong", null, _toDisplayString$5(task.name || `RSS任务 ${index + 1}`), 1),
                        (task.config.qb_category)
                          ? (_openBlock$5(), _createBlock$4(_component_VChip, {
                              key: 0,
                              size: "small",
                              variant: "tonal"
                            }, {
                              default: _withCtx$4(() => [
                                _createTextVNode$4(_toDisplayString$5(task.config.qb_category), 1)
                              ]),
                              _: 2
                            }, 1024))
                          : _createCommentVNode$4("", true),
                        _createVNode$5(_component_VSpacer),
                        (task.config.task_type === 'rss')
                          ? (_openBlock$5(), _createBlock$4(_component_VTooltip, {
                              key: 1,
                              text: "立即执行已保存配置"
                            }, {
                              activator: _withCtx$4(({ props: tooltipProps }) => [
                                _createVNode$5(_component_VBtn, _mergeProps$2({ ref_for: true }, tooltipProps, {
                                  icon: "mdi-play-circle-outline",
                                  size: "small",
                                  variant: "text",
                                  color: "success",
                                  loading: __props.runningTaskId === task.id,
                                  disabled: !__props.rssEnabled || !task.enabled || !String(task.config.rss_url || '').trim(),
                                  "aria-label": "立即执行 RSS",
                                  onClick: _withModifiers$1($event => (emit('run', { task, runMode: 'all' })), ["stop"])
                                }), null, 16, ["loading", "disabled", "onClick"])
                              ]),
                              _: 2
                            }, 1024))
                          : _createCommentVNode$4("", true),
                        (task.config.task_type === 'manual')
                          ? (_openBlock$5(), _createBlock$4(_component_VTooltip, {
                              key: 2,
                              text: "试跑一条"
                            }, {
                              activator: _withCtx$4(({ props: tooltipProps }) => [
                                _createVNode$5(_component_VBtn, _mergeProps$2({ ref_for: true }, tooltipProps, {
                                  icon: "mdi-debug-step-over",
                                  size: "small",
                                  variant: "text",
                                  color: "primary",
                                  loading: __props.runningTaskId === task.id && __props.runningMode === 'single',
                                  disabled: !task.enabled || __props.runningTaskId === task.id,
                                  "aria-label": "试跑一条",
                                  onClick: _withModifiers$1($event => (emit('run', { task, runMode: 'single' })), ["stop"])
                                }), null, 16, ["loading", "disabled", "onClick"])
                              ]),
                              _: 2
                            }, 1024))
                          : _createCommentVNode$4("", true),
                        (task.config.task_type === 'manual')
                          ? (_openBlock$5(), _createBlock$4(_component_VTooltip, {
                              key: 3,
                              text: "自动处理剩余项目"
                            }, {
                              activator: _withCtx$4(({ props: tooltipProps }) => [
                                _createVNode$5(_component_VBtn, _mergeProps$2({ ref_for: true }, tooltipProps, {
                                  icon: "mdi-play-circle-outline",
                                  size: "small",
                                  variant: "text",
                                  color: "success",
                                  loading: __props.runningTaskId === task.id && __props.runningMode === 'all',
                                  disabled: !task.enabled || __props.runningTaskId === task.id,
                                  "aria-label": "自动处理剩余项目",
                                  onClick: _withModifiers$1($event => (emit('run', { task, runMode: 'all' })), ["stop"])
                                }), null, 16, ["loading", "disabled", "onClick"])
                              ]),
                              _: 2
                            }, 1024))
                          : _createCommentVNode$4("", true),
                        (task.config.task_type === 'manual' && __props.runningTaskId === task.id)
                          ? (_openBlock$5(), _createBlock$4(_component_VTooltip, {
                              key: 4,
                              text: "立刻停止手动处理"
                            }, {
                              activator: _withCtx$4(({ props: tooltipProps }) => [
                                _createVNode$5(_component_VBtn, _mergeProps$2({ ref_for: true }, tooltipProps, {
                                  icon: "mdi-stop-circle-outline",
                                  size: "small",
                                  variant: "text",
                                  color: "error",
                                  loading: __props.stoppingTaskId === task.id,
                                  disabled: __props.stoppingTaskId === task.id,
                                  "aria-label": "立刻停止手动处理",
                                  onClick: _withModifiers$1($event => (emit('stop', task)), ["stop"])
                                }), null, 16, ["loading", "disabled", "onClick"])
                              ]),
                              _: 2
                            }, 1024))
                          : _createCommentVNode$4("", true),
                        (task.config.task_type === 'manual')
                          ? (_openBlock$5(), _createBlock$4(_component_VTooltip, {
                              key: 5,
                              text: "清理手动添加 qB 记录"
                            }, {
                              activator: _withCtx$4(({ props: tooltipProps }) => [
                                _createVNode$5(_component_VBtn, _mergeProps$2({ ref_for: true }, tooltipProps, {
                                  icon: "mdi-broom-outline",
                                  size: "small",
                                  variant: "text",
                                  color: "warning",
                                  disabled: __props.runningTaskId === task.id,
                                  "aria-label": "清理手动添加 qB 记录",
                                  onClick: _withModifiers$1($event => (emit('clear-manual', task)), ["stop"])
                                }), null, 16, ["disabled", "onClick"])
                              ]),
                              _: 2
                            }, 1024))
                          : _createCommentVNode$4("", true),
                        (task.config.task_type === 'manual')
                          ? (_openBlock$5(), _createBlock$4(_component_VTooltip, {
                              key: 6,
                              text: "修复存量国配"
                            }, {
                              activator: _withCtx$4(({ props: tooltipProps }) => [
                                _createVNode$5(_component_VBtn, _mergeProps$2({ ref_for: true }, tooltipProps, {
                                  icon: "mdi-flag-remove-outline",
                                  size: "small",
                                  variant: "text",
                                  color: "info",
                                  disabled: __props.runningTaskId === task.id,
                                  "aria-label": "修复存量国配",
                                  onClick: _withModifiers$1($event => (emit('repair-manual-mandarin', task)), ["stop"])
                                }), null, 16, ["disabled", "onClick"])
                              ]),
                              _: 2
                            }, 1024))
                          : _createCommentVNode$4("", true),
                        (task.config.task_type === 'manual')
                          ? (_openBlock$5(), _createBlock$4(_component_VTooltip, {
                              key: 7,
                              text: "修复存量详情页、中文标题和标签位置"
                            }, {
                              activator: _withCtx$4(({ props: tooltipProps }) => [
                                _createVNode$5(_component_VBtn, _mergeProps$2({ ref_for: true }, tooltipProps, {
                                  icon: "mdi-database-refresh-outline",
                                  size: "small",
                                  variant: "text",
                                  color: "primary",
                                  loading: __props.runningTaskId === task.id && __props.runningMode === 'repair',
                                  disabled: !task.enabled || __props.runningTaskId === task.id,
                                  "aria-label": "修复存量元数据",
                                  onClick: _withModifiers$1($event => (emit('run', { task, runMode: 'repair' })), ["stop"])
                                }), null, 16, ["loading", "disabled", "onClick"])
                              ]),
                              _: 2
                            }, 1024))
                          : _createCommentVNode$4("", true),
                        _createVNode$5(_component_VTooltip, { text: "测试 RSS" }, {
                          activator: _withCtx$4(({ props: tooltipProps }) => [
                            _createVNode$5(_component_VBtn, _mergeProps$2({ ref_for: true }, tooltipProps, {
                              icon: "mdi-flask-outline",
                              size: "small",
                              variant: "text",
                              color: "primary",
                              loading: __props.testingTaskId === task.id,
                              disabled: task.config.task_type !== 'rss' || !String(task.config.rss_url || '').trim(),
                              "aria-label": "测试 RSS",
                              onClick: _withModifiers$1($event => (testTask(task, index)), ["stop"])
                            }), null, 16, ["loading", "disabled", "onClick"])
                          ]),
                          _: 2
                        }, 1024),
                        _createVNode$5(_component_VTooltip, { text: "删除任务" }, {
                          activator: _withCtx$4(({ props: tooltipProps }) => [
                            _createVNode$5(_component_VBtn, _mergeProps$2({ ref_for: true }, tooltipProps, {
                              icon: "mdi-delete-outline",
                              size: "small",
                              variant: "text",
                              color: "error",
                              "aria-label": "删除任务",
                              onClick: _withModifiers$1($event => (removeTask(index)), ["stop"])
                            }), null, 16, ["onClick"])
                          ]),
                          _: 2
                        }, 1024)
                      ])
                    ]),
                    _: 2
                  }, 1024),
                  _createVNode$5(_component_VExpansionPanelText, null, {
                    default: _withCtx$4(() => [
                      _createElementVNode$5("div", {
                        class: "task-editor-content",
                        onClick: _cache[5] || (_cache[5] = _withModifiers$1(() => {}, ["stop"])),
                        onMousedown: _cache[6] || (_cache[6] = _withModifiers$1(() => {}, ["stop"])),
                        onPointerdown: _cache[7] || (_cache[7] = _withModifiers$1(() => {}, ["stop"])),
                        onTouchstart: _cache[8] || (_cache[8] = _withModifiers$1(() => {}, ["stop"]))
                      }, [
                        _createVNode$5(_component_VRow, { dense: "" }, {
                          default: _withCtx$4(() => [
                            _createVNode$5(_component_VCol, {
                              cols: "12",
                              md: "4"
                            }, {
                              default: _withCtx$4(() => [
                                _createVNode$5(_component_VTextField, {
                                  modelValue: task.name,
                                  "onUpdate:modelValue": $event => ((task.name) = $event),
                                  label: "任务名称"
                                }, null, 8, ["modelValue", "onUpdate:modelValue"])
                              ]),
                              _: 2
                            }, 1024),
                            _createVNode$5(_component_VCol, {
                              cols: "12",
                              md: "4"
                            }, {
                              default: _withCtx$4(() => [
                                _createVNode$5(_component_VSelect, {
                                  modelValue: task.config.task_type,
                                  "onUpdate:modelValue": [$event => ((task.config.task_type) = $event), $event => (keepTaskExpanded(task.id))],
                                  items: taskTypeOptions,
                                  label: "任务类型",
                                  onClick: _cache[3] || (_cache[3] = _withModifiers$1(() => {}, ["stop"])),
                                  onMousedown: _cache[4] || (_cache[4] = _withModifiers$1(() => {}, ["stop"]))
                                }, null, 8, ["modelValue", "onUpdate:modelValue"])
                              ]),
                              _: 2
                            }, 1024),
                            (task.config.task_type === 'rss')
                              ? (_openBlock$5(), _createBlock$4(_component_VCol, {
                                  key: 0,
                                  cols: "12",
                                  md: "4"
                                }, {
                                  default: _withCtx$4(() => [
                                    _createVNode$5(_component_VTextField, {
                                      modelValue: task.config.rss_url,
                                      "onUpdate:modelValue": $event => ((task.config.rss_url) = $event),
                                      label: "RSS URL"
                                    }, null, 8, ["modelValue", "onUpdate:modelValue"])
                                  ]),
                                  _: 2
                                }, 1024))
                              : _createCommentVNode$4("", true),
                            _createVNode$5(_component_VCol, {
                              cols: "12",
                              md: "4"
                            }, {
                              default: _withCtx$4(() => [
                                _createVNode$5(_component_VSelect, {
                                  modelValue: task.config.qb_downloader,
                                  "onUpdate:modelValue": $event => ((task.config.qb_downloader) = $event),
                                  items: downloaderOptions.value,
                                  label: "QB下载器"
                                }, null, 8, ["modelValue", "onUpdate:modelValue", "items"])
                              ]),
                              _: 2
                            }, 1024),
                            _createVNode$5(_component_VCol, {
                              cols: "12",
                              md: "4"
                            }, {
                              default: _withCtx$4(() => [
                                _createVNode$5(_component_VTextField, {
                                  modelValue: task.config.qb_category,
                                  "onUpdate:modelValue": $event => ((task.config.qb_category) = $event),
                                  label: "QB分类"
                                }, null, 8, ["modelValue", "onUpdate:modelValue"])
                              ]),
                              _: 2
                            }, 1024),
                            (task.config.task_type === 'rss')
                              ? (_openBlock$5(), _createBlock$4(_component_VCol, {
                                  key: 1,
                                  cols: "12",
                                  md: "4"
                                }, {
                                  default: _withCtx$4(() => [
                                    _createVNode$5(_component_VTextField, {
                                      modelValue: task.config.save_path,
                                      "onUpdate:modelValue": $event => ((task.config.save_path) = $event),
                                      label: "保存路径"
                                    }, null, 8, ["modelValue", "onUpdate:modelValue"])
                                  ]),
                                  _: 2
                                }, 1024))
                              : _createCommentVNode$4("", true),
                            (task.config.task_type === 'rss')
                              ? (_openBlock$5(), _createBlock$4(_component_VCol, {
                                  key: 2,
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$4(() => [
                                    _createVNode$5(_component_VTextField, {
                                      modelValue: task.config.rss_cron,
                                      "onUpdate:modelValue": $event => ((task.config.rss_cron) = $event),
                                      label: "RSS Cron / 固定间隔（分钟）",
                                      placeholder: "19 或 */19 * * * *"
                                    }, null, 8, ["modelValue", "onUpdate:modelValue"])
                                  ]),
                                  _: 2
                                }, 1024))
                              : _createCommentVNode$4("", true),
                            (task.config.task_type === 'rss')
                              ? (_openBlock$5(), _createBlock$4(_component_VCol, {
                                  key: 3,
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$4(() => [
                                    _createVNode$5(_component_VTextField, {
                                      modelValue: task.config.start_cron,
                                      "onUpdate:modelValue": $event => ((task.config.start_cron) = $event),
                                      label: "开始任务 CRON"
                                    }, null, 8, ["modelValue", "onUpdate:modelValue"])
                                  ]),
                                  _: 2
                                }, 1024))
                              : _createCommentVNode$4("", true),
                            (task.config.task_type === 'rss')
                              ? (_openBlock$5(), _createBlock$4(_component_VCol, {
                                  key: 4,
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$4(() => [
                                    _createVNode$5(_component_VTextField, {
                                      modelValue: task.config.name_contains,
                                      "onUpdate:modelValue": $event => ((task.config.name_contains) = $event),
                                      label: "限制条件 (名称包含)"
                                    }, null, 8, ["modelValue", "onUpdate:modelValue"])
                                  ]),
                                  _: 2
                                }, 1024))
                              : _createCommentVNode$4("", true),
                            (task.config.task_type === 'manual')
                              ? (_openBlock$5(), _createElementBlock$4(_Fragment$3, { key: 5 }, [
                                  _createVNode$5(_component_VCol, {
                                    cols: "12",
                                    md: "6"
                                  }, {
                                    default: _withCtx$4(() => [
                                      _createVNode$5(_component_VTextField, {
                                        modelValue: task.config.local_path,
                                        "onUpdate:modelValue": $event => ((task.config.local_path) = $event),
                                        label: "本地目录",
                                        placeholder: "/MP/机械UB收藏"
                                      }, null, 8, ["modelValue", "onUpdate:modelValue"])
                                    ]),
                                    _: 2
                                  }, 1024),
                                  _createVNode$5(_component_VCol, {
                                    cols: "12",
                                    md: "3"
                                  }, {
                                    default: _withCtx$4(() => [
                                      _createVNode$5(_component_VTextField, {
                                        modelValue: task.config.query_interval,
                                        "onUpdate:modelValue": $event => ((task.config.query_interval) = $event),
                                        modelModifiers: { number: true },
                                        label: "查询间隔（秒）",
                                        type: "number",
                                        min: "1"
                                      }, null, 8, ["modelValue", "onUpdate:modelValue"])
                                    ]),
                                    _: 2
                                  }, 1024),
                                  _createVNode$5(_component_VCol, {
                                    cols: "12",
                                    md: "3",
                                    class: "d-flex align-center"
                                  }, {
                                    default: _withCtx$4(() => [
                                      _createVNode$5(_component_VSwitch, {
                                        modelValue: task.config.process_local_files,
                                        "onUpdate:modelValue": $event => ((task.config.process_local_files) = $event),
                                        label: "处理本地文件",
                                        density: "compact",
                                        color: "primary",
                                        "hide-details": ""
                                      }, null, 8, ["modelValue", "onUpdate:modelValue"]),
                                      _createVNode$5(_component_VSwitch, {
                                        modelValue: task.config.force_reprocess_local,
                                        "onUpdate:modelValue": $event => ((task.config.force_reprocess_local) = $event),
                                        label: "强制重新处理本地目录",
                                        density: "compact",
                                        color: "warning",
                                        "hide-details": "",
                                        hint: "忽略本地目录已初始化标记",
                                        "persistent-hint": ""
                                      }, null, 8, ["modelValue", "onUpdate:modelValue"])
                                    ]),
                                    _: 2
                                  }, 1024),
                                  _createVNode$5(_component_VCol, { cols: "12" }, {
                                    default: _withCtx$4(() => [
                                      (task.config.local_initialized)
                                        ? (_openBlock$5(), _createBlock$4(_component_VAlert, {
                                            key: 0,
                                            type: "success",
                                            variant: "tonal",
                                            density: "compact"
                                          }, {
                                            default: _withCtx$4(() => [
                                              _createTextVNode$4(" 本地目录已完成首次处理（" + _toDisplayString$5(task.config.local_initialized_at || '已初始化') + "） ", 1)
                                            ]),
                                            _: 2
                                          }, 1024))
                                        : _createCommentVNode$4("", true)
                                    ]),
                                    _: 2
                                  }, 1024)
                                ], 64))
                              : _createCommentVNode$4("", true),
                            (task.config.task_type === 'rss')
                              ? (_openBlock$5(), _createBlock$4(_component_VCol, {
                                  key: 6,
                                  cols: "12",
                                  md: "3"
                                }, {
                                  default: _withCtx$4(() => [
                                    _createVNode$5(_component_VTextField, {
                                      modelValue: task.config.delete_after_minutes,
                                      "onUpdate:modelValue": $event => ((task.config.delete_after_minutes) = $event),
                                      modelModifiers: { number: true },
                                      label: "完成后删除任务 (分钟)",
                                      type: "number",
                                      min: "0",
                                      disabled: task.config.hr_enabled,
                                      hint: task.config.hr_enabled ? '勾选 HR 后此项无效' : '',
                                      "persistent-hint": task.config.hr_enabled
                                    }, null, 8, ["modelValue", "onUpdate:modelValue", "disabled", "hint", "persistent-hint"])
                                  ]),
                                  _: 2
                                }, 1024))
                              : _createCommentVNode$4("", true),
                            (task.config.task_type === 'rss')
                              ? (_openBlock$5(), _createBlock$4(_component_VCol, {
                                  key: 7,
                                  cols: "12",
                                  md: "3"
                                }, {
                                  default: _withCtx$4(() => [
                                    _createVNode$5(_component_VTextField, {
                                      modelValue: task.config.hr_cron,
                                      "onUpdate:modelValue": $event => ((task.config.hr_cron) = $event),
                                      label: "HR扫描 CRON",
                                      placeholder: "30 3 * * *",
                                      disabled: !task.config.hr_enabled,
                                      hint: "勾选 HR 后按此 CRON 对照彩虹岛 HR 名单删除任务",
                                      "persistent-hint": task.config.hr_enabled
                                    }, null, 8, ["modelValue", "onUpdate:modelValue", "disabled", "persistent-hint"])
                                  ]),
                                  _: 2
                                }, 1024))
                              : _createCommentVNode$4("", true),
                            (task.config.task_type === 'rss')
                              ? (_openBlock$5(), _createBlock$4(_component_VCol, {
                                  key: 8,
                                  cols: "12",
                                  md: "3"
                                }, {
                                  default: _withCtx$4(() => [
                                    _createVNode$5(_component_VTextField, {
                                      modelValue: task.config.upload_limit_kbps,
                                      "onUpdate:modelValue": $event => ((task.config.upload_limit_kbps) = $event),
                                      modelModifiers: { number: true },
                                      label: "上传限速 (kb/s)",
                                      type: "number",
                                      min: "0"
                                    }, null, 8, ["modelValue", "onUpdate:modelValue"])
                                  ]),
                                  _: 2
                                }, 1024))
                              : _createCommentVNode$4("", true),
                            _createVNode$5(_component_VCol, {
                              cols: "12",
                              md: "6"
                            }, {
                              default: _withCtx$4(() => [
                                _createVNode$5(_component_VTextarea, {
                                  modelValue: task.config.rename_rules,
                                  "onUpdate:modelValue": $event => ((task.config.rename_rules) = $event),
                                  label: task.config.task_type === 'manual' ? '重命名规则（可选）' : '重命名规则',
                                  rows: "3",
                                  "auto-grow": ""
                                }, null, 8, ["modelValue", "onUpdate:modelValue", "label"])
                              ]),
                              _: 2
                            }, 1024),
                            _createVNode$5(_component_VCol, {
                              cols: "12",
                              md: "6"
                            }, {
                              default: _withCtx$4(() => [
                                _createVNode$5(_component_VSelect, {
                                  modelValue: task.config.site_id,
                                  "onUpdate:modelValue": $event => ((task.config.site_id) = $event),
                                  items: siteOptions.value,
                                  label: "站点访问身份"
                                }, null, 8, ["modelValue", "onUpdate:modelValue", "items"])
                              ]),
                              _: 2
                            }, 1024),
                            (task.config.task_type === 'rss')
                              ? (_openBlock$5(), _createBlock$4(_component_VCol, {
                                  key: 9,
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$4(() => [
                                    _createVNode$5(_component_VTextField, {
                                      modelValue: task.config.cn_keywords,
                                      "onUpdate:modelValue": $event => ((task.config.cn_keywords) = $event),
                                      label: "国语关键词"
                                    }, null, 8, ["modelValue", "onUpdate:modelValue"])
                                  ]),
                                  _: 2
                                }, 1024))
                              : _createCommentVNode$4("", true),
                            (task.config.task_type === 'rss')
                              ? (_openBlock$5(), _createBlock$4(_component_VCol, {
                                  key: 10,
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$4(() => [
                                    _createVNode$5(_component_VTextField, {
                                      modelValue: task.config.realtime_source_root,
                                      "onUpdate:modelValue": $event => ((task.config.realtime_source_root) = $event),
                                      label: "实时硬链接源根目录",
                                      placeholder: "/SSD/QB目录/REMUX/CHD",
                                      disabled: !task.config.realtime_hardlink_enabled
                                    }, null, 8, ["modelValue", "onUpdate:modelValue", "disabled"])
                                  ]),
                                  _: 2
                                }, 1024))
                              : _createCommentVNode$4("", true),
                            (task.config.task_type === 'rss')
                              ? (_openBlock$5(), _createBlock$4(_component_VCol, {
                                  key: 11,
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$4(() => [
                                    _createVNode$5(_component_VTextField, {
                                      modelValue: task.config.realtime_link_root,
                                      "onUpdate:modelValue": $event => ((task.config.realtime_link_root) = $event),
                                      label: "实时硬链接目标根目录",
                                      placeholder: "/SSD/QB目录/REMUX/CHDlink",
                                      disabled: !task.config.realtime_hardlink_enabled
                                    }, null, 8, ["modelValue", "onUpdate:modelValue", "disabled"])
                                  ]),
                                  _: 2
                                }, 1024))
                              : _createCommentVNode$4("", true)
                          ]),
                          _: 2
                        }, 1024),
                        _createVNode$5(_component_VDivider, { class: "mb-3" }),
                        _createElementVNode$5("div", _hoisted_5$3, [
                          (_openBlock$5(), _createElementBlock$4(_Fragment$3, null, _renderList$3(booleanOptions, (option) => {
                            return (_openBlock$5(), _createElementBlock$4(_Fragment$3, {
                              key: option.key
                            }, [
                              (task.config.task_type === 'rss' || !['pause_on_add','push_torrent_file','recognize_cn','recognize_fx','rename_enabled','download_enabled','delete_files','hr_enabled'].includes(option.key))
                                ? (_openBlock$5(), _createBlock$4(_component_VSwitch, {
                                    key: 0,
                                    modelValue: task.config[option.key],
                                    "onUpdate:modelValue": $event => ((task.config[option.key]) = $event),
                                    label: option.label,
                                    density: "compact",
                                    color: "primary",
                                    "hide-details": ""
                                  }, null, 8, ["modelValue", "onUpdate:modelValue", "label"]))
                                : _createCommentVNode$4("", true)
                            ], 64))
                          }), 64))
                        ])
                      ], 32)
                    ]),
                    _: 2
                  }, 1024)
                ]),
                _: 2
              }, 1032, ["value"]))
            }), 128))
          ]),
          _: 1
        }, 8, ["modelValue"]))
  ]))
}
}

};
const RssTaskEditor = /*#__PURE__*/_export_sfc(_sfc_main$5, [['__scopeId',"data-v-27e14bf3"]]);

const {resolveComponent:_resolveComponent$4,createVNode:_createVNode$4,createElementVNode:_createElementVNode$4,withCtx:_withCtx$3,openBlock:_openBlock$4,createBlock:_createBlock$3,createCommentVNode:_createCommentVNode$3,createElementBlock:_createElementBlock$3,mergeProps:_mergeProps$1,normalizeClass:_normalizeClass$1,normalizeProps:_normalizeProps,guardReactiveProps:_guardReactiveProps,withModifiers:_withModifiers,createTextVNode:_createTextVNode$3,Fragment:_Fragment$2,renderList:_renderList$2,toDisplayString:_toDisplayString$4} = await importShared('vue');


const _hoisted_1$4 = { class: "poster-area" };
const _hoisted_2$4 = { class: "poster-placeholder" };
const _hoisted_3$3 = {
  key: 1,
  class: "poster-placeholder"
};
const _hoisted_4$3 = ["disabled", "aria-label"];
const _hoisted_5$2 = ["disabled", "aria-label"];
const _hoisted_6$2 = ["aria-label", "aria-busy", "disabled"];
const _hoisted_7$2 = ["aria-label", "aria-busy", "disabled", "onClick"];
const _hoisted_8$1 = ["aria-label"];
const _hoisted_9$1 = ["aria-label"];
const _hoisted_10$1 = { class: "title-slot" };
const _hoisted_11$1 = { class: "tags-slot" };
const _hoisted_12$1 = { class: "chip-row" };
const _hoisted_13$1 = ["aria-label"];
const _hoisted_14$1 = {
  key: 1,
  class: "source-slot"
};
const _hoisted_15$1 = {
  key: 2,
  class: "size-slot"
};
const _hoisted_16$1 = { class: "size-label" };
const _hoisted_17$1 = {
  key: 3,
  class: "destination-block"
};
const _hoisted_18$1 = { class: "target-slot" };
const _hoisted_19$1 = {
  key: 0,
  class: "inventory-slot"
};

const {computed: computed$4} = await importShared('vue');



const _sfc_main$4 = {
  __name: 'MediaPosterCard',
  props: {
  item: { type: Object, required: true },
  mode: { type: String, default: 'qb' },
  selected: Boolean,
  busy: Boolean,
  analysisTask: { type: Object, default: null },
},
  emits: ['toggle', 'refresh', 'edit', 'delete', 'mark-unidentified', 'analyze'],
  setup(__props, { emit: __emit }) {

const props = __props;

const emit = __emit;

const details = computed$4(() => props.item.details || {});
const analysisId = computed$4(() => (props.mode === 'qb' ? props.item.media_id : props.item.id) || '');
const analysisRunning = computed$4(() => ['running', 'queued'].includes(props.analysisTask?.state));
const sha1Badge = computed$4(() => {
  const stage = details.value.sha1_status || {};
  const message = { ready: '计算完成', failed: '计算失败' }[stage.state] || '尚未计算完成';
  const count = stage.total ? `（${stage.completed || 0}/${stage.total} 个文件）` : '';
  const running = analysisRunning.value
    && props.analysisTask?.result?.media_id === analysisId.value
    && props.analysisTask?.result?.kind === 'sha1';
  const disabled = !analysisId.value || props.busy || analysisRunning.value || props.item.state === 'importing';
  const tooltip = `SHA1：${message}${count}${stage.failed ? `；失败 ${stage.failed}` : ''}${stage.skipped
    ? `；库存已存在，跳过 ${stage.skipped}` : ''}${stage.error ? `；${stage.error}` : ''}`;
  return {
    running, disabled,
    color: { ready: 'success', failed: 'error' }[stage.state] || 'neutral',
    tooltip: running
      ? `SHA1：正在逐文件计算（${props.analysisTask?.processed || 0}/${props.analysisTask?.total || stage.total || 0}）`
      : `${tooltip}${disabled ? '' : '；点击计算，已有结果直接复用'}`,
  }
});
const analysisBadges = computed$4(() => {
  const analysis = details.value.media_analysis || {};
  return [['metadata', 'M', '媒体信息'], ['intro', 'I', '片头']].map(([key, letter, name]) => {
    const stage = analysis[key] || {};
    const state = key === 'intro' && mediaType.value === 'movie' ? 'not_applicable' : stage.state;
    const message = {
      ready: '提取成功',
      failed: '提取失败',
      not_applicable: '电影无需提取片头',
      disabled: '未启用片头检测',
      no_intro: '检测完成，存在未匹配到片头的文件',
      pending: key === 'intro' ? '等待分析或尚未匹配到片头' : '等待提取或尚未全部完成',
    }[state] || '尚未提取';
    const count = stage.total && !['not_applicable', 'disabled'].includes(state)
      ? `（${stage.completed || 0}/${stage.total} 个文件）` : '';
    const progress = key === 'intro' && count
      ? `已检测 ${stage.completed || 0}/${stage.total} · 匹配 ${stage.matched || 0} · 未匹配 ${stage.unmatched || 0}`
      : '';
    const tooltip = `${name}：${progress
      ? `${progress}${['ready', 'no_intro'].includes(state) ? '' : `；${message}`}`
      : `${message}${count}`}${stage.error ? `；${stage.error}` : ''}`;
    const running = analysisRunning.value
      && props.analysisTask?.result?.media_id === analysisId.value
      && props.analysisTask?.result?.kind === key;
    const disabled = !analysisId.value || props.busy || analysisRunning.value
      || props.item.state === 'importing' || analysis.enabled === false
      || (key === 'intro' && ['not_applicable', 'disabled'].includes(state));
    return {
      key, letter, tooltip, running, disabled,
      actionTooltip: running ? `${name}：正在逐文件提取` : `${tooltip}${disabled ? '' : '；点击重新提取'}`,
      color: state === 'ready' ? 'success' : state === 'failed' ? 'error' : 'neutral',
    }
  })
});
const yearBadge = computed$4(() => {
  const check = props.item.year_check || {};
  const source = (check.source_years || []).join('、') || '未识别';
  const target = check.expected_year || '未识别';
  const season = check.season === null || check.season === undefined ? '' : `第 ${check.season} 季`;
  const result = { match: '一致', mismatch: '不一致', unknown: '无法核对' }[check.state] || '无法核对';
  return {
    color: { match: 'success', mismatch: 'error' }[check.state] || 'neutral',
    tooltip: `年份${result}：文件 ${source} / ${season ? `${season} ` : ''}识别 ${target}${check.total > 1
      ? `；一致 ${check.matched || 0} · 不一致 ${check.mismatched || 0} · 未知 ${check.unknown || 0}` : ''}`,
  }
});
const showEpisodeBadge = computed$4(() => ['tv', 'series', '电视剧', '剧集'].includes(mediaType.value));
const episodeBadge = computed$4(() => {
  const check = props.item.episode_check || {};
  const local = check.local_count ?? '未知';
  const target = check.tmdb_count ?? '未知';
  const result = { match: '一致', mismatch: '不一致' }[check.state] || '无法核对';
  return {
    color: { match: 'success', mismatch: 'error' }[check.state] || 'neutral',
    tooltip: `集数${result}：本地 ${local} 集 / TMDB ${target} 集`,
  }
});
const inventory = computed$4(() => details.value.inventory || {});
const media = computed$4(() => details.value.media || {});
const override = computed$4(() => details.value.manual_override || {});
const title = computed$4(() => props.item.media_title || props.item.title || props.item.source_name || props.item.name || '未识别');
const sourceName = computed$4(() => props.item.source_name || props.item.name || '');
const poster = computed$4(() => props.item.poster || media.value.poster_path || media.value.poster || '');
const sourceUrl = computed$4(() => {
  const value = props.item.comment_url
    || props.item.source_url_masked
    || details.value.rss_source?.detail_url_masked
    || details.value.comment_url
    || details.value.source_url
    || '';
  return usableSourceUrl(value)
});
const mediaType = computed$4(() => props.item.media_type || override.value.media_type || '');
const tmdbUrl = computed$4(() => {
  const tmdbId = Number(props.item.tmdb_id || override.value.tmdb_id || 0);
  if (!tmdbId) return ''
  return `https://www.themoviedb.org/${mediaType.value === 'movie' ? 'movie' : 'tv'}/${tmdbId}`
});
const totalFiles = computed$4(() => Number(inventory.value.total_files ?? inventory.value.total ?? 0));
const existsCount = computed$4(() => Number(inventory.value.exists_count ?? inventory.value.exists ?? 0));
const customization = computed$4(() => {
  if (props.item.card_summary) return props.item.card_summary.customizations.join('@')
  const expected = details.value.inventory_plan?.expected_files || [];
  return [...new Set(expected.map(file => file.recognition?.customization).filter(Boolean))].join('@')
});
const customizationLabel = computed$4(() => customization.value.replaceAll('@', '@\u200b'));
const resourceTokens = computed$4(() => {
  if (props.item.card_summary) return props.item.card_summary.resource_tokens
  const expected = details.value.inventory_plan?.expected_files || [];
  return [...new Set(expected.flatMap(file => file.recognition?.resource_tokens || []).filter(Boolean))]
});
const resolution = computed$4(() => resourceTokens.value.find(value => /^\d{3,4}p$/i.test(value)) || '');
const mediaCategory = computed$4(() => props.item.media_category || props.item.card_summary?.media_category || details.value.path_plan?.category || props.item.category || '');
const plannedName = computed$4(() => props.item.card_summary?.expected_directory || details.value.inventory_plan?.expected_directory || props.item.target_name || '');
const sizeText = computed$4(() => formatSize(Number(props.item.size || details.value.torrent?.size || 0)));
const isImported = computed$4(() => props.mode === 'imported');
const inventoryCompared = computed$4(() => isImported.value
  && inventory.value.refresh_mode === 'saved_file_mappings'
  && Boolean(inventory.value.refreshed_at));
const showInventory = computed$4(() => !isImported.value || inventoryCompared.value);
const inventoryComplete = computed$4(() => {
  if (!inventoryCompared.value || totalFiles.value <= 0) return false
  const folderStatus = inventory.value.folder_status || inventory.value.folder?.status || '';
  const folderExists = folderStatus === 'exists'
    || ['exists', 'partial'].includes(props.item.inventory_state);
  return folderExists && existsCount.value === totalFiles.value
});
const inventoryIncomplete = computed$4(() => {
  if (!inventoryCompared.value || totalFiles.value <= 0) return false
  const folderStatus = inventory.value.folder_status || inventory.value.folder?.status || '';
  const folderExists = folderStatus === 'exists'
    || ['exists', 'partial'].includes(props.item.inventory_state);
  return !folderExists || existsCount.value < totalFiles.value
});
const showDelete = computed$4(() => props.mode === 'pending');
const showEdit = computed$4(() => !isImported.value);
const showMarkUnidentified = computed$4(() => props.mode === 'qb'
  ? ['identified', 'error'].includes(props.item.recognition_state)
  : ['identified', 'existing', 'rolled_back'].includes(props.item.state));
const isRolledBack = computed$4(() => props.item.state !== 'unidentified'
  && (Boolean(props.item.rolled_back) || props.item.state === 'rolled_back'));
const failureMessage = computed$4(() => {
  const message = String(props.item.failure_message || props.item.recognition_error || '入库失败');
  if (/云端同路径文件(?:大小|\s*SHA1)\s*不一致|云端目标已存在|云盘中已存在/.test(message)) {
    return '云盘中已存在'
  }
  return message
});
const hasFailureMarker = computed$4(() => !isRolledBack.value && Boolean(
  props.item.failure_message || props.item.recognition_error,
));
const siteLabels = computed$4(() => details.value.site_labels || details.value.manual_labels || {});
const siteLabelFailure = computed$4(() => siteLabels.value.status === 'failed'
  ? String(siteLabels.value.reason || '站点标签获取失败，国配或特效标签可能缺失')
  : '');
const status = computed$4(() => {
  if (props.mode === 'qb') {
    if (props.item.recognition_state === 'unidentified') return { text: '未识别', color: 'error' }
    if (props.item.inventory_state === 'exists') return { text: '已存在', color: 'success' }
    if (details.value.import_control?.import_enabled === false) return { text: '仅下载', color: 'orange' }
    return { text: '待入库', color: 'info' }
  }
  const state = props.item.state || '';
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
});
const inventoryText = computed$4(() => {
  const folderStatus = inventory.value.folder_status || inventory.value.folder?.status || '';
  if (folderStatus === 'ambiguous' || props.item.inventory_state === 'ambiguous') return '目录冲突'
  if (folderStatus === 'exists' || ['exists', 'partial'].includes(props.item.inventory_state)) {
    return `目录已存在（${existsCount.value}/${totalFiles.value}）`
  }
  return `目录未建立${totalFiles.value ? `（0/${totalFiles.value}）` : ''}`
});
const inventoryClass = computed$4(() => {
  if (inventoryText.value === '目录冲突') return 'inventory-warning'
  if (inventoryIncomplete.value) return 'inventory-missing'
  if (inventoryComplete.value) return 'inventory-complete'
  return inventoryText.value.startsWith('目录已存在') ? 'inventory-ok' : 'inventory-missing'
});

function formatSize(bytes) {
  if (!bytes) return ''
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(unit >= 3 ? 2 : 1)} ${units[unit]}`
}

function openLink(url) {
  if (url) window.open(url, '_blank', 'noopener,noreferrer');
}

function usableSourceUrl(value) {
  const text = String(value || '').trim();
  if (!/^https?:\/\//i.test(text)) return ''
  try {
    const url = new URL(text);
    url.username = '';
    url.password = '';
    for (const [key, itemValue] of [...url.searchParams.entries()]) {
      if (itemValue.includes('***')) url.searchParams.delete(key);
    }
    return url.toString()
  } catch {
    return ''
  }
}

return (_ctx, _cache) => {
  const _component_VIcon = _resolveComponent$4("VIcon");
  const _component_VImg = _resolveComponent$4("VImg");
  const _component_VTooltip = _resolveComponent$4("VTooltip");
  const _component_VBtn = _resolveComponent$4("VBtn");
  const _component_VProgressCircular = _resolveComponent$4("VProgressCircular");
  const _component_VChip = _resolveComponent$4("VChip");
  const _component_VCardText = _resolveComponent$4("VCardText");
  const _component_VCard = _resolveComponent$4("VCard");

  return (_openBlock$4(), _createBlock$3(_component_VCard, {
    class: _normalizeClass$1(["media-poster-card", { selected: __props.selected, 'inventory-incomplete': inventoryIncomplete.value }]),
    elevation: "0",
    onClick: _cache[11] || (_cache[11] = $event => (emit('toggle', __props.item)))
  }, {
    default: _withCtx$3(() => [
      _createElementVNode$4("div", _hoisted_1$4, [
        (poster.value)
          ? (_openBlock$4(), _createBlock$3(_component_VImg, {
              key: 0,
              src: poster.value,
              cover: "",
              class: "poster-image"
            }, {
              error: _withCtx$3(() => [
                _createElementVNode$4("div", _hoisted_2$4, [
                  _createVNode$4(_component_VIcon, {
                    icon: "mdi-broken-image",
                    size: "42"
                  })
                ])
              ]),
              _: 1
            }, 8, ["src"]))
          : (_openBlock$4(), _createElementBlock$3("div", _hoisted_3$3, [
              _createVNode$4(_component_VIcon, {
                icon: __props.item.recognition_state === 'unidentified' ? 'mdi-broken-image' : 'mdi-movie-open-outline',
                size: "42"
              }, null, 8, ["icon"])
            ])),
        _createElementVNode$4("div", {
          class: "poster-left-actions",
          onClick: _cache[2] || (_cache[2] = _withModifiers(() => {}, ["stop"]))
        }, [
          (isRolledBack.value)
            ? (_openBlock$4(), _createBlock$3(_component_VTooltip, {
                key: 0,
                text: "已回退"
              }, {
                activator: _withCtx$3(({ props: tooltipProps }) => [
                  _createElementVNode$4("span", _mergeProps$1(tooltipProps, { class: "corner-badge rollback" }), "R", 16)
                ]),
                _: 1
              }))
            : _createCommentVNode$3("", true),
          (hasFailureMarker.value)
            ? (_openBlock$4(), _createBlock$3(_component_VTooltip, {
                key: 1,
                text: failureMessage.value
              }, {
                activator: _withCtx$3(({ props: tooltipProps }) => [
                  _createElementVNode$4("span", _mergeProps$1(tooltipProps, { class: "corner-badge failure" }), "!", 16)
                ]),
                _: 1
              }, 8, ["text"]))
            : _createCommentVNode$3("", true),
          _createVNode$4(_component_VTooltip, {
            text: sourceUrl.value ? '打开来源页面' : '未获取到来源链接'
          }, {
            activator: _withCtx$3(({ props: tooltipProps }) => [
              _createElementVNode$4("span", _normalizeProps(_guardReactiveProps(tooltipProps)), [
                _createElementVNode$4("button", {
                  type: "button",
                  class: _normalizeClass$1(["corner-badge source", { 'link-unavailable': !sourceUrl.value }]),
                  disabled: !sourceUrl.value,
                  "aria-label": sourceUrl.value ? '打开来源页面' : '未获取到来源链接',
                  onClick: _cache[0] || (_cache[0] = $event => (openLink(sourceUrl.value)))
                }, "P", 10, _hoisted_4$3)
              ], 16)
            ]),
            _: 1
          }, 8, ["text"]),
          _createVNode$4(_component_VTooltip, {
            text: tmdbUrl.value ? '打开 TMDB' : '未获取到 TMDB 链接'
          }, {
            activator: _withCtx$3(({ props: tooltipProps }) => [
              _createElementVNode$4("span", _normalizeProps(_guardReactiveProps(tooltipProps)), [
                _createElementVNode$4("button", {
                  type: "button",
                  class: _normalizeClass$1(["corner-badge tmdb", { 'link-unavailable': !tmdbUrl.value }]),
                  disabled: !tmdbUrl.value,
                  "aria-label": tmdbUrl.value ? '打开 TMDB' : '未获取到 TMDB 链接',
                  onClick: _cache[1] || (_cache[1] = $event => (openLink(tmdbUrl.value)))
                }, "T", 10, _hoisted_5$2)
              ], 16)
            ]),
            _: 1
          }, 8, ["text"])
        ]),
        _createElementVNode$4("div", {
          class: "poster-right-actions",
          onClick: _cache[7] || (_cache[7] = _withModifiers(() => {}, ["stop"]))
        }, [
          (showDelete.value)
            ? (_openBlock$4(), _createBlock$3(_component_VTooltip, {
                key: 0,
                text: "删除插件记录"
              }, {
                activator: _withCtx$3(({ props: tooltipProps }) => [
                  _createVNode$4(_component_VBtn, _mergeProps$1(tooltipProps, {
                    icon: "mdi-close",
                    size: "x-small",
                    class: "poster-action",
                    disabled: __props.busy,
                    onClick: _cache[3] || (_cache[3] = $event => (emit('delete', __props.item)))
                  }), null, 16, ["disabled"])
                ]),
                _: 1
              }))
            : _createCommentVNode$3("", true),
          _createVNode$4(_component_VTooltip, { text: "刷新" }, {
            activator: _withCtx$3(({ props: tooltipProps }) => [
              _createVNode$4(_component_VBtn, _mergeProps$1(tooltipProps, {
                icon: "mdi-refresh",
                size: "x-small",
                class: "poster-action",
                loading: __props.busy,
                onClick: _cache[4] || (_cache[4] = $event => (emit('refresh', __props.item)))
              }), null, 16, ["loading"])
            ]),
            _: 1
          }),
          (showEdit.value)
            ? (_openBlock$4(), _createBlock$3(_component_VTooltip, {
                key: 1,
                text: "人工识别"
              }, {
                activator: _withCtx$3(({ props: tooltipProps }) => [
                  _createVNode$4(_component_VBtn, _mergeProps$1(tooltipProps, {
                    icon: "mdi-pencil",
                    size: "x-small",
                    class: "poster-action",
                    disabled: __props.busy,
                    onClick: _cache[5] || (_cache[5] = $event => (emit('edit', __props.item)))
                  }), null, 16, ["disabled"])
                ]),
                _: 1
              }))
            : _createCommentVNode$3("", true),
          (showMarkUnidentified.value)
            ? (_openBlock$4(), _createBlock$3(_component_VTooltip, {
                key: 2,
                text: "移入未识别"
              }, {
                activator: _withCtx$3(({ props: tooltipProps }) => [
                  _createVNode$4(_component_VBtn, _mergeProps$1(tooltipProps, {
                    icon: "mdi-help-circle-outline",
                    size: "x-small",
                    class: "poster-action",
                    "aria-label": "移入未识别",
                    disabled: __props.busy,
                    onClick: _cache[6] || (_cache[6] = $event => (emit('mark-unidentified', __props.item)))
                  }), null, 16, ["disabled"])
                ]),
                _: 1
              }))
            : _createCommentVNode$3("", true)
        ]),
        _createElementVNode$4("div", {
          class: "poster-analysis-badges",
          onClick: _cache[9] || (_cache[9] = _withModifiers(() => {}, ["stop"]))
        }, [
          _createVNode$4(_component_VTooltip, {
            text: sha1Badge.value.tooltip,
            location: "top"
          }, {
            activator: _withCtx$3(({ props: tooltipProps }) => [
              _createElementVNode$4("span", _normalizeProps(_guardReactiveProps(tooltipProps)), [
                _createElementVNode$4("button", {
                  type: "button",
                  "aria-label": sha1Badge.value.tooltip,
                  "aria-busy": sha1Badge.value.running,
                  disabled: sha1Badge.value.disabled,
                  class: _normalizeClass$1(['corner-badge', 'analysis-badge', `analysis-${sha1Badge.value.color}`]),
                  onClick: _cache[8] || (_cache[8] = $event => (emit('analyze', __props.item, 'sha1')))
                }, [
                  (sha1Badge.value.running)
                    ? (_openBlock$4(), _createBlock$3(_component_VProgressCircular, {
                        key: 0,
                        indeterminate: "",
                        size: 16,
                        width: 2
                      }))
                    : (_openBlock$4(), _createElementBlock$3(_Fragment$2, { key: 1 }, [
                        _createTextVNode$3("S")
                      ], 64))
                ], 10, _hoisted_6$2)
              ], 16)
            ]),
            _: 1
          }, 8, ["text"]),
          (_openBlock$4(true), _createElementBlock$3(_Fragment$2, null, _renderList$2(analysisBadges.value, (badge) => {
            return (_openBlock$4(), _createBlock$3(_component_VTooltip, {
              key: badge.letter,
              text: badge.actionTooltip,
              location: "top"
            }, {
              activator: _withCtx$3(({ props: tooltipProps }) => [
                _createElementVNode$4("span", _mergeProps$1({ ref_for: true }, tooltipProps), [
                  _createElementVNode$4("button", {
                    type: "button",
                    "aria-label": badge.actionTooltip,
                    "aria-busy": badge.running,
                    disabled: badge.disabled,
                    class: _normalizeClass$1(['corner-badge', 'analysis-badge', `analysis-${badge.color}`]),
                    onClick: $event => (emit('analyze', __props.item, badge.key))
                  }, [
                    (badge.running)
                      ? (_openBlock$4(), _createBlock$3(_component_VProgressCircular, {
                          key: 0,
                          indeterminate: "",
                          size: 16,
                          width: 2
                        }))
                      : (_openBlock$4(), _createElementBlock$3(_Fragment$2, { key: 1 }, [
                          _createTextVNode$3(_toDisplayString$4(badge.letter), 1)
                        ], 64))
                  ], 10, _hoisted_7$2)
                ], 16)
              ]),
              _: 2
            }, 1032, ["text"]))
          }), 128))
        ]),
        _createElementVNode$4("div", {
          class: "poster-reference-badges",
          onClick: _cache[10] || (_cache[10] = _withModifiers(() => {}, ["stop"]))
        }, [
          (showEpisodeBadge.value)
            ? (_openBlock$4(), _createBlock$3(_component_VTooltip, {
                key: 0,
                text: episodeBadge.value.tooltip,
                location: "top"
              }, {
                activator: _withCtx$3(({ props: tooltipProps }) => [
                  _createElementVNode$4("span", _mergeProps$1(tooltipProps, {
                    role: "img",
                    tabindex: "0",
                    "aria-label": episodeBadge.value.tooltip,
                    class: ['corner-badge', 'poster-episode-badge', `analysis-${episodeBadge.value.color}`]
                  }), "E", 16, _hoisted_8$1)
                ]),
                _: 1
              }, 8, ["text"]))
            : _createCommentVNode$3("", true),
          _createVNode$4(_component_VTooltip, {
            text: yearBadge.value.tooltip,
            location: "top"
          }, {
            activator: _withCtx$3(({ props: tooltipProps }) => [
              _createElementVNode$4("span", _mergeProps$1(tooltipProps, {
                tabindex: "0",
                "aria-label": yearBadge.value.tooltip,
                class: ['corner-badge', 'poster-year-badge', `analysis-${yearBadge.value.color}`]
              }), "Y", 16, _hoisted_9$1)
            ]),
            _: 1
          }, 8, ["text"])
        ]),
        (Number(details.value.version_count || 0) > 1)
          ? (_openBlock$4(), _createBlock$3(_component_VChip, {
              key: 2,
              class: _normalizeClass$1(["version-chip", { 'above-episode-badge': showEpisodeBadge.value }]),
              size: "x-small",
              color: "info"
            }, {
              default: _withCtx$3(() => [
                _createTextVNode$3(_toDisplayString$4(details.value.version_count) + "in1 ", 1)
              ]),
              _: 1
            }, 8, ["class"]))
          : _createCommentVNode$3("", true)
      ]),
      _createVNode$4(_component_VCardText, { class: "card-body" }, {
        default: _withCtx$3(() => [
          _createElementVNode$4("div", _hoisted_10$1, [
            _createVNode$4(_component_VTooltip, { text: title.value }, {
              activator: _withCtx$3(({ props: tooltipProps }) => [
                _createElementVNode$4("h3", _normalizeProps(_guardReactiveProps(tooltipProps)), _toDisplayString$4(title.value), 17)
              ]),
              _: 1
            }, 8, ["text"])
          ]),
          _createElementVNode$4("div", _hoisted_11$1, [
            _createElementVNode$4("div", _hoisted_12$1, [
              _createVNode$4(_component_VChip, {
                size: "x-small",
                variant: "flat",
                class: _normalizeClass$1(['info-chip', 'status-chip', `tag-${status.value.color}`])
              }, {
                default: _withCtx$3(() => [
                  _createTextVNode$3(_toDisplayString$4(status.value.text), 1)
                ]),
                _: 1
              }, 8, ["class"]),
              (mediaType.value !== 'movie' && __props.item.season !== null && __props.item.season !== undefined)
                ? (_openBlock$4(), _createBlock$3(_component_VChip, {
                    key: 0,
                    size: "x-small",
                    variant: "flat",
                    class: "info-chip season-chip"
                  }, {
                    default: _withCtx$3(() => [
                      _createTextVNode$3(_toDisplayString$4(Number(__props.item.season) === 0 ? '特别篇(S00)' : `第${Number(__props.item.season)}季`), 1)
                    ]),
                    _: 1
                  }))
                : _createCommentVNode$3("", true),
              (resolution.value)
                ? (_openBlock$4(), _createBlock$3(_component_VChip, {
                    key: 1,
                    size: "x-small",
                    variant: "flat",
                    class: "info-chip resolution-chip"
                  }, {
                    default: _withCtx$3(() => [
                      _createTextVNode$3(_toDisplayString$4(resolution.value), 1)
                    ]),
                    _: 1
                  }))
                : _createCommentVNode$3("", true),
              (mediaCategory.value)
                ? (_openBlock$4(), _createBlock$3(_component_VChip, {
                    key: 2,
                    size: "x-small",
                    variant: "flat",
                    class: "info-chip category-chip"
                  }, {
                    default: _withCtx$3(() => [
                      _createTextVNode$3(_toDisplayString$4(mediaCategory.value), 1)
                    ]),
                    _: 1
                  }))
                : _createCommentVNode$3("", true),
              (customization.value)
                ? (_openBlock$4(), _createBlock$3(_component_VTooltip, {
                    key: 3,
                    text: customization.value
                  }, {
                    activator: _withCtx$3(({ props: tooltipProps }) => [
                      _createVNode$4(_component_VChip, _mergeProps$1(tooltipProps, {
                        size: "x-small",
                        variant: "flat",
                        class: ['info-chip', 'customization-chip', { 'customization-chip-long': customization.value.length > 12 }]
                      }), {
                        default: _withCtx$3(() => [
                          _createTextVNode$3(_toDisplayString$4(customizationLabel.value), 1)
                        ]),
                        _: 1
                      }, 16, ["class"])
                    ]),
                    _: 1
                  }, 8, ["text"]))
                : _createCommentVNode$3("", true),
              (inventoryIncomplete.value)
                ? (_openBlock$4(), _createBlock$3(_component_VChip, {
                    key: 4,
                    size: "x-small",
                    variant: "flat",
                    class: "info-chip inventory-incomplete-chip"
                  }, {
                    default: _withCtx$3(() => [...(_cache[12] || (_cache[12] = [
                      _createTextVNode$3(" 库存不完整 ", -1)
                    ]))]),
                    _: 1
                  }))
                : _createCommentVNode$3("", true)
            ])
          ]),
          (siteLabelFailure.value)
            ? (_openBlock$4(), _createBlock$3(_component_VTooltip, {
                key: 0,
                text: siteLabelFailure.value
              }, {
                activator: _withCtx$3(({ props: tooltipProps }) => [
                  _createElementVNode$4("div", _mergeProps$1(tooltipProps, {
                    class: "site-label-warning",
                    role: "status",
                    tabindex: "0",
                    "aria-label": `标签获取失败：${siteLabelFailure.value}`
                  }), [
                    _createVNode$4(_component_VIcon, {
                      icon: "mdi-alert-outline",
                      size: "15"
                    }),
                    _cache[13] || (_cache[13] = _createElementVNode$4("span", null, "标签获取失败", -1))
                  ], 16, _hoisted_13$1)
                ]),
                _: 1
              }, 8, ["text"]))
            : _createCommentVNode$3("", true),
          (sourceName.value)
            ? (_openBlock$4(), _createElementBlock$3("div", _hoisted_14$1, [
                _createVNode$4(_component_VTooltip, { text: sourceName.value }, {
                  activator: _withCtx$3(({ props: tooltipProps }) => [
                    _createElementVNode$4("p", _mergeProps$1(tooltipProps, { class: "source-name" }), "源: " + _toDisplayString$4(sourceName.value), 17)
                  ]),
                  _: 1
                }, 8, ["text"])
              ]))
            : _createCommentVNode$3("", true),
          (sizeText.value)
            ? (_openBlock$4(), _createElementBlock$3("div", _hoisted_15$1, [
                _createElementVNode$4("span", _hoisted_16$1, "大小: " + _toDisplayString$4(sizeText.value), 1)
              ]))
            : _createCommentVNode$3("", true),
          (plannedName.value)
            ? (_openBlock$4(), _createElementBlock$3("div", _hoisted_17$1, [
                _createElementVNode$4("div", _hoisted_18$1, [
                  (__props.item.recognition_state !== 'unidentified')
                    ? (_openBlock$4(), _createBlock$3(_component_VTooltip, {
                        key: 0,
                        text: plannedName.value
                      }, {
                        activator: _withCtx$3(({ props: tooltipProps }) => [
                          _createElementVNode$4("p", _mergeProps$1(tooltipProps, { class: "target-name" }), _toDisplayString$4(plannedName.value), 17)
                        ]),
                        _: 1
                      }, 8, ["text"]))
                    : _createCommentVNode$3("", true)
                ]),
                (showInventory.value)
                  ? (_openBlock$4(), _createElementBlock$3("div", _hoisted_19$1, [
                      _createElementVNode$4("p", {
                        class: _normalizeClass$1(["inventory-line", inventoryClass.value])
                      }, _toDisplayString$4(inventoryText.value), 3)
                    ]))
                  : _createCommentVNode$3("", true)
              ]))
            : _createCommentVNode$3("", true)
        ]),
        _: 1
      })
    ]),
    _: 1
  }, 8, ["class"]))
}
}

};
const MediaPosterCard = /*#__PURE__*/_export_sfc(_sfc_main$4, [['__scopeId',"data-v-d85c3b62"]]);

const {resolveComponent:_resolveComponent$3,createVNode:_createVNode$3,createElementVNode:_createElementVNode$3,withCtx:_withCtx$2,toDisplayString:_toDisplayString$3,createTextVNode:_createTextVNode$2,openBlock:_openBlock$3,createBlock:_createBlock$2,createCommentVNode:_createCommentVNode$2} = await importShared('vue');


const _hoisted_1$3 = { class: "source-title" };
const _hoisted_2$3 = { class: "automatic-category" };
const _hoisted_3$2 = { class: "manual-labels" };
const _hoisted_4$2 = { class: "manual-labels-options" };

const {computed: computed$3,reactive,watch: watch$1} = await importShared('vue');



const _sfc_main$3 = {
  __name: 'ManualIdentifyDialog',
  props: {
  modelValue: Boolean,
  item: { type: Object, default: null },
  categories: { type: Array, default: () => [] },
  loading: Boolean,
},
  emits: ['update:modelValue', 'save'],
  setup(__props, { emit: __emit }) {

const props = __props;

const emit = __emit;
const form = reactive({
  media_type: 'tv', tmdb_id: '', season: 1, category: '',
  mandarin: false, effects: false, extended: false, directors_cut: false,
});
let initialMandarin = false;
let mandarinWasManual = false;
const open = computed$3({
  get: () => props.modelValue,
  set: value => emit('update:modelValue', value),
});
const categoryItems = computed$3(() => [
  { title: '自动分类（MoviePilot）', value: '' },
  ...props.categories.map(value => ({ title: value, value })),
]);
const automaticCategory = computed$3(() => props.item?.details?.automatic_category || props.item?.category || '未分类');

watch$1(() => [props.modelValue, props.item], ([visible]) => {
  if (!visible || !props.item) return
  const override = props.item.details?.manual_override || {};
  form.media_type = override.media_type || props.item.media_type || 'tv';
  form.tmdb_id = override.tmdb_id || props.item.tmdb_id || '';
  form.season = override.season ?? props.item.season ?? 1;
  form.category = override.category || '';
  const labels = props.item.details?.site_labels || props.item.details?.manual_labels || {};
  form.mandarin = Boolean(labels.mandarin);
  initialMandarin = form.mandarin;
  mandarinWasManual = Boolean(labels.mandarin_manual_override);
  form.effects = Boolean(labels.effects);
  form.extended = Boolean(labels.extended);
  form.directors_cut = Boolean(labels.directors_cut);
}, { immediate: true });

function submit() {
  emit('save', {
    media_id: props.item?.id,
    downloader_id: props.item?.downloader_id,
    info_hash: props.item?.info_hash,
    media_type: form.media_type,
    tmdb_id: Number(form.tmdb_id || 0),
    season: form.media_type === 'tv' ? Number(form.season || 0) : null,
    category: form.category,
    manual_labels: {
      source: 'manual',
      manual_override: true,
      mandarin: Boolean(form.mandarin),
      mandarin_override: mandarinWasManual || form.mandarin !== initialMandarin,
      effects: Boolean(form.effects),
      extended: Boolean(form.extended),
      directors_cut: Boolean(form.directors_cut),
    },
  });
}

return (_ctx, _cache) => {
  const _component_VIcon = _resolveComponent$3("VIcon");
  const _component_VSpacer = _resolveComponent$3("VSpacer");
  const _component_VBtn = _resolveComponent$3("VBtn");
  const _component_VCardTitle = _resolveComponent$3("VCardTitle");
  const _component_VDivider = _resolveComponent$3("VDivider");
  const _component_VBtnToggle = _resolveComponent$3("VBtnToggle");
  const _component_VTextField = _resolveComponent$3("VTextField");
  const _component_VSelect = _resolveComponent$3("VSelect");
  const _component_VCheckbox = _resolveComponent$3("VCheckbox");
  const _component_VCardText = _resolveComponent$3("VCardText");
  const _component_VCardActions = _resolveComponent$3("VCardActions");
  const _component_VCard = _resolveComponent$3("VCard");
  const _component_VDialog = _resolveComponent$3("VDialog");

  return (_openBlock$3(), _createBlock$2(_component_VDialog, {
    modelValue: open.value,
    "onUpdate:modelValue": _cache[10] || (_cache[10] = $event => ((open).value = $event)),
    "max-width": "520",
    persistent: ""
  }, {
    default: _withCtx$2(() => [
      _createVNode$3(_component_VCard, { class: "identify-dialog" }, {
        default: _withCtx$2(() => [
          _createVNode$3(_component_VCardTitle, { class: "dialog-title" }, {
            default: _withCtx$2(() => [
              _createVNode$3(_component_VIcon, {
                icon: "mdi-movie-edit-outline",
                color: "primary"
              }),
              _cache[11] || (_cache[11] = _createElementVNode$3("span", null, "人工识别", -1)),
              _createVNode$3(_component_VSpacer),
              _createVNode$3(_component_VBtn, {
                icon: "mdi-close",
                variant: "text",
                disabled: __props.loading,
                "aria-label": "关闭",
                onClick: _cache[0] || (_cache[0] = $event => (open.value = false))
              }, null, 8, ["disabled"])
            ]),
            _: 1
          }),
          _createVNode$3(_component_VDivider),
          _createVNode$3(_component_VCardText, { class: "dialog-form" }, {
            default: _withCtx$2(() => [
              _createElementVNode$3("p", _hoisted_1$3, _toDisplayString$3(__props.item?.name || __props.item?.source_name || __props.item?.title), 1),
              _createVNode$3(_component_VBtnToggle, {
                modelValue: form.media_type,
                "onUpdate:modelValue": _cache[1] || (_cache[1] = $event => ((form.media_type) = $event)),
                mandatory: "",
                divided: "",
                color: "primary",
                variant: "outlined",
                class: "type-toggle"
              }, {
                default: _withCtx$2(() => [
                  _createVNode$3(_component_VBtn, { value: "movie" }, {
                    default: _withCtx$2(() => [
                      _createVNode$3(_component_VIcon, {
                        icon: "mdi-movie-outline",
                        class: "me-2"
                      }),
                      _cache[12] || (_cache[12] = _createTextVNode$2("电影", -1))
                    ]),
                    _: 1
                  }),
                  _createVNode$3(_component_VBtn, { value: "tv" }, {
                    default: _withCtx$2(() => [
                      _createVNode$3(_component_VIcon, {
                        icon: "mdi-television-classic",
                        class: "me-2"
                      }),
                      _cache[13] || (_cache[13] = _createTextVNode$2("电视剧", -1))
                    ]),
                    _: 1
                  })
                ]),
                _: 1
              }, 8, ["modelValue"]),
              _createVNode$3(_component_VTextField, {
                modelValue: form.tmdb_id,
                "onUpdate:modelValue": _cache[2] || (_cache[2] = $event => ((form.tmdb_id) = $event)),
                type: "number",
                min: "1",
                label: "TMDB ID",
                "prepend-inner-icon": "mdi-database-search-outline",
                "hide-details": "auto"
              }, null, 8, ["modelValue"]),
              (form.media_type === 'tv')
                ? (_openBlock$3(), _createBlock$2(_component_VTextField, {
                    key: 0,
                    modelValue: form.season,
                    "onUpdate:modelValue": _cache[3] || (_cache[3] = $event => ((form.season) = $event)),
                    type: "number",
                    min: "0",
                    label: "季号",
                    "prepend-inner-icon": "mdi-format-list-numbered",
                    hint: "特别篇填写 0",
                    "persistent-hint": ""
                  }, null, 8, ["modelValue"]))
                : _createCommentVNode$2("", true),
              _createVNode$3(_component_VSelect, {
                modelValue: form.category,
                "onUpdate:modelValue": _cache[4] || (_cache[4] = $event => ((form.category) = $event)),
                items: categoryItems.value,
                label: "分类",
                "prepend-inner-icon": "mdi-folder-outline",
                "hide-details": "auto"
              }, null, 8, ["modelValue", "items"]),
              _createElementVNode$3("div", _hoisted_2$3, [
                _cache[14] || (_cache[14] = _createElementVNode$3("span", null, "MoviePilot 自动分类", -1)),
                _createElementVNode$3("strong", null, _toDisplayString$3(automaticCategory.value), 1)
              ]),
              _createElementVNode$3("div", _hoisted_3$2, [
                _cache[15] || (_cache[15] = _createElementVNode$3("span", { class: "manual-labels-title" }, "手动添加标签", -1)),
                _createElementVNode$3("div", _hoisted_4$2, [
                  _createVNode$3(_component_VCheckbox, {
                    modelValue: form.mandarin,
                    "onUpdate:modelValue": _cache[5] || (_cache[5] = $event => ((form.mandarin) = $event)),
                    label: "国配",
                    "hide-details": "",
                    density: "compact"
                  }, null, 8, ["modelValue"]),
                  _createVNode$3(_component_VCheckbox, {
                    modelValue: form.effects,
                    "onUpdate:modelValue": _cache[6] || (_cache[6] = $event => ((form.effects) = $event)),
                    label: "特效",
                    "hide-details": "",
                    density: "compact"
                  }, null, 8, ["modelValue"]),
                  _createVNode$3(_component_VCheckbox, {
                    modelValue: form.extended,
                    "onUpdate:modelValue": _cache[7] || (_cache[7] = $event => ((form.extended) = $event)),
                    label: "加长版",
                    "hide-details": "",
                    density: "compact"
                  }, null, 8, ["modelValue"]),
                  _createVNode$3(_component_VCheckbox, {
                    modelValue: form.directors_cut,
                    "onUpdate:modelValue": _cache[8] || (_cache[8] = $event => ((form.directors_cut) = $event)),
                    label: "导剪版",
                    "hide-details": "",
                    density: "compact"
                  }, null, 8, ["modelValue"])
                ]),
                _cache[16] || (_cache[16] = _createElementVNode$3("small", null, "标签会写入文件名，顺序为国配、特效、加长版、导剪版、REMUX、制作组。", -1))
              ])
            ]),
            _: 1
          }),
          _createVNode$3(_component_VDivider),
          _createVNode$3(_component_VCardActions, { class: "dialog-actions" }, {
            default: _withCtx$2(() => [
              _createVNode$3(_component_VBtn, {
                variant: "text",
                disabled: __props.loading,
                onClick: _cache[9] || (_cache[9] = $event => (open.value = false))
              }, {
                default: _withCtx$2(() => [...(_cache[17] || (_cache[17] = [
                  _createTextVNode$2("取消", -1)
                ]))]),
                _: 1
              }, 8, ["disabled"]),
              _createVNode$3(_component_VBtn, {
                color: "primary",
                variant: "flat",
                "prepend-icon": "mdi-check",
                loading: __props.loading,
                disabled: !Number(form.tmdb_id || 0),
                onClick: submit
              }, {
                default: _withCtx$2(() => [...(_cache[18] || (_cache[18] = [
                  _createTextVNode$2(" 重新识别 ", -1)
                ]))]),
                _: 1
              }, 8, ["loading", "disabled"])
            ]),
            _: 1
          })
        ]),
        _: 1
      })
    ]),
    _: 1
  }, 8, ["modelValue"]))
}
}

};
const ManualIdentifyDialog = /*#__PURE__*/_export_sfc(_sfc_main$3, [['__scopeId',"data-v-d8891825"]]);

const {resolveComponent:_resolveComponent$2,createVNode:_createVNode$2,toDisplayString:_toDisplayString$2,createElementVNode:_createElementVNode$2,withCtx:_withCtx$1,createTextVNode:_createTextVNode$1,openBlock:_openBlock$2,createBlock:_createBlock$1,createCommentVNode:_createCommentVNode$1,renderList:_renderList$1,Fragment:_Fragment$1,createElementBlock:_createElementBlock$2} = await importShared('vue');


const _hoisted_1$2 = { class: "file-manager-browser" };
const _hoisted_2$2 = { class: "browser-toolbar" };
const _hoisted_3$1 = ["onClick"];
const _hoisted_4$1 = { class: "batch-progress-line" };
const _hoisted_5$1 = { class: "entry-list" };
const _hoisted_6$1 = ["onClick"];
const _hoisted_7$1 = {
  key: 1,
  class: "entry-name"
};

const {computed: computed$2,onBeforeUnmount: onBeforeUnmount$1,onMounted: onMounted$1,ref: ref$1} = await importShared('vue');



const _sfc_main$2 = {
  __name: 'FileManagerBrowser',
  props: {
  api: { type: Object, default: () => ({}) },
},
  setup(__props) {

const props = __props;

const currentPath = ref$1('/');
const parentPath = ref$1('');
const entries = ref$1([]);
const loading = ref$1(false);
const recognizingPath = ref$1('');
const batchTask = ref$1(null);
const errorMessage = ref$1('');
const successMessage = ref$1('');
let batchPollTimer = null;
const batchRunning = computed$2(() => batchTask.value?.state === 'running');
const batchProgress = computed$2(() => {
  const total = Number(batchTask.value?.total || 0);
  return total ? Math.round((Number(batchTask.value?.processed || 0) / total) * 100) : 0
});

const breadcrumbs = computed$2(() => {
  const path = String(currentPath.value || '/').replaceAll('\\', '/');
  const parts = path.split('/').filter(Boolean);
  const items = [{ title: '/', path: '/' }];
  let cursor = '';
  for (const part of parts) {
    cursor += `/${part}`;
    items.push({ title: part, path: cursor });
  }
  return items
});

function unwrap(response) {
  return response?.data ?? response
}

async function browse(path = '/') {
  loading.value = true;
  errorMessage.value = '';
  successMessage.value = '';
  try {
    const response = unwrap(await props.api.get('plugin/RssAllInOne/files/browse', {
      params: { path },
    }));
    if (!response?.success) throw new Error(response?.message || '读取文件夹失败')
    currentPath.value = response.path || path;
    parentPath.value = response.parent || '';
    entries.value = response.items || [];
  } catch (error) {
    errorMessage.value = error?.message || '读取文件夹失败';
  } finally {
    loading.value = false;
  }
}

async function recognize(entry) {
  recognizingPath.value = entry.path;
  errorMessage.value = '';
  successMessage.value = '';
  try {
    const response = unwrap(await props.api.post(
      'plugin/RssAllInOne/files/recognize',
      { path: entry.path },
    ));
    if (!response?.success) throw new Error(response?.message || '识别失败')
    successMessage.value = response.message || '识别完成';
  } catch (error) {
    errorMessage.value = error?.message || '识别失败';
  } finally {
    recognizingPath.value = '';
  }
}

async function recognizeCurrentDirectory() {
  if (currentPath.value === '/') return
  errorMessage.value = '';
  successMessage.value = '';
  try {
    const response = unwrap(await props.api.post(
      'plugin/RssAllInOne/files/recognize-batch',
      { path: currentPath.value },
    ));
    if (!response?.success) throw new Error(response?.message || '批量识别启动失败')
    batchTask.value = { id: response.task_id, state: 'running', processed: 0, total: 0 };
    pollBatchTask();
  } catch (error) {
    errorMessage.value = error?.message || '批量识别启动失败';
  }
}

async function pollBatchTask() {
  window.clearTimeout(batchPollTimer);
  const taskId = batchTask.value?.id;
  if (!taskId) return
  try {
    const response = unwrap(await props.api.get('plugin/RssAllInOne/files/task', {
      params: { task_id: taskId },
    }));
    if (!response?.success) throw new Error(response?.message || '读取批量识别进度失败')
    batchTask.value = response.task;
    if (response.task?.state === 'running') {
      batchPollTimer = window.setTimeout(pollBatchTask, 1200);
      return
    }
    const result = response.task?.result || {};
    if (response.task?.state === 'failed') {
      errorMessage.value = response.task?.error_message || '批量识别失败';
    } else {
      successMessage.value = result.message || '批量识别完成';
    }
  } catch (error) {
    errorMessage.value = error?.message || '读取批量识别进度失败';
  }
}

onMounted$1(() => browse('/'));
onBeforeUnmount$1(() => window.clearTimeout(batchPollTimer));

return (_ctx, _cache) => {
  const _component_VBtn = _resolveComponent$2("VBtn");
  const _component_VBreadcrumbs = _resolveComponent$2("VBreadcrumbs");
  const _component_VSpacer = _resolveComponent$2("VSpacer");
  const _component_VAlert = _resolveComponent$2("VAlert");
  const _component_VProgressLinear = _resolveComponent$2("VProgressLinear");
  const _component_VIcon = _resolveComponent$2("VIcon");
  const _component_VEmptyState = _resolveComponent$2("VEmptyState");

  return (_openBlock$2(), _createElementBlock$2("div", _hoisted_1$2, [
    _createElementVNode$2("div", _hoisted_2$2, [
      _createVNode$2(_component_VBtn, {
        icon: "mdi-arrow-up",
        variant: "text",
        disabled: !parentPath.value || loading.value,
        "aria-label": "返回上级",
        onClick: _cache[0] || (_cache[0] = $event => (browse(parentPath.value)))
      }, null, 8, ["disabled"]),
      _createVNode$2(_component_VBreadcrumbs, {
        items: breadcrumbs.value,
        density: "compact",
        class: "path-breadcrumbs"
      }, {
        item: _withCtx$1(({ item }) => [
          _createElementVNode$2("button", {
            type: "button",
            class: "breadcrumb-link",
            onClick: $event => (browse(item.path))
          }, _toDisplayString$2(item.title), 9, _hoisted_3$1)
        ]),
        _: 1
      }, 8, ["items"]),
      _createVNode$2(_component_VSpacer),
      _createVNode$2(_component_VBtn, {
        color: "primary",
        variant: "tonal",
        size: "small",
        "prepend-icon": "mdi-text-box-search-outline",
        loading: batchRunning.value,
        disabled: currentPath.value === '/' || Boolean(recognizingPath.value) || batchRunning.value,
        onClick: recognizeCurrentDirectory
      }, {
        default: _withCtx$1(() => [...(_cache[2] || (_cache[2] = [
          _createTextVNode$1(" 批量识别 ", -1)
        ]))]),
        _: 1
      }, 8, ["loading", "disabled"]),
      _createVNode$2(_component_VBtn, {
        icon: "mdi-refresh",
        variant: "text",
        loading: loading.value,
        "aria-label": "刷新目录",
        onClick: _cache[1] || (_cache[1] = $event => (browse(currentPath.value)))
      }, null, 8, ["loading"])
    ]),
    (errorMessage.value)
      ? (_openBlock$2(), _createBlock$1(_component_VAlert, {
          key: 0,
          type: "error",
          variant: "tonal",
          density: "compact",
          class: "browser-alert"
        }, {
          default: _withCtx$1(() => [
            _createTextVNode$1(_toDisplayString$2(errorMessage.value), 1)
          ]),
          _: 1
        }))
      : _createCommentVNode$1("", true),
    (successMessage.value)
      ? (_openBlock$2(), _createBlock$1(_component_VAlert, {
          key: 1,
          type: "success",
          variant: "tonal",
          density: "compact",
          class: "browser-alert"
        }, {
          default: _withCtx$1(() => [
            _createTextVNode$1(_toDisplayString$2(successMessage.value), 1)
          ]),
          _: 1
        }))
      : _createCommentVNode$1("", true),
    (batchRunning.value)
      ? (_openBlock$2(), _createBlock$1(_component_VAlert, {
          key: 2,
          type: "info",
          variant: "tonal",
          density: "compact",
          class: "browser-alert"
        }, {
          default: _withCtx$1(() => [
            _createElementVNode$2("div", _hoisted_4$1, [
              _createElementVNode$2("span", null, "正在识别：" + _toDisplayString$2(batchTask.value.current_item || '读取当前目录'), 1),
              _createElementVNode$2("span", null, _toDisplayString$2(batchTask.value.processed || 0) + "/" + _toDisplayString$2(batchTask.value.total || 0), 1)
            ]),
            _createVNode$2(_component_VProgressLinear, {
              "model-value": batchProgress.value,
              height: "4",
              class: "mt-2"
            }, null, 8, ["model-value"])
          ]),
          _: 1
        }))
      : _createCommentVNode$1("", true),
    _createElementVNode$2("div", _hoisted_5$1, [
      (_openBlock$2(true), _createElementBlock$2(_Fragment$1, null, _renderList$1(entries.value, (entry) => {
        return (_openBlock$2(), _createElementBlock$2("div", {
          key: entry.path,
          class: "entry-row"
        }, [
          (entry.type === 'dir')
            ? (_openBlock$2(), _createElementBlock$2("button", {
                key: 0,
                type: "button",
                class: "entry-name entry-link",
                onClick: $event => (browse(entry.path))
              }, [
                _createVNode$2(_component_VIcon, {
                  icon: "mdi-folder",
                  color: "amber",
                  size: "22"
                }),
                _createElementVNode$2("span", null, _toDisplayString$2(entry.name), 1)
              ], 8, _hoisted_6$1))
            : (_openBlock$2(), _createElementBlock$2("div", _hoisted_7$1, [
                _createVNode$2(_component_VIcon, {
                  icon: "mdi-file-outline",
                  color: "blue-grey-lighten-1",
                  size: "22"
                }),
                _createElementVNode$2("span", null, _toDisplayString$2(entry.name), 1)
              ])),
          _createVNode$2(_component_VBtn, {
            color: "primary",
            variant: "tonal",
            size: "small",
            "prepend-icon": "mdi-text-recognition",
            loading: recognizingPath.value === entry.path,
            disabled: Boolean(recognizingPath.value) || batchRunning.value,
            onClick: $event => (recognize(entry))
          }, {
            default: _withCtx$1(() => [...(_cache[3] || (_cache[3] = [
              _createTextVNode$1(" 识别 ", -1)
            ]))]),
            _: 1
          }, 8, ["loading", "disabled", "onClick"])
        ]))
      }), 128))
    ]),
    (loading.value)
      ? (_openBlock$2(), _createBlock$1(_component_VProgressLinear, {
          key: 3,
          indeterminate: "",
          color: "primary"
        }))
      : (!entries.value.length)
        ? (_openBlock$2(), _createBlock$1(_component_VEmptyState, {
            key: 4,
            icon: "mdi-folder-open-outline",
            title: "当前目录为空"
          }))
        : _createCommentVNode$1("", true)
  ]))
}
}

};
const FileManagerBrowser = /*#__PURE__*/_export_sfc(_sfc_main$2, [['__scopeId',"data-v-92edeb24"]]);

const {toDisplayString:_toDisplayString$1,createElementVNode:_createElementVNode$1,resolveComponent:_resolveComponent$1,createVNode:_createVNode$1,openBlock:_openBlock$1,createElementBlock:_createElementBlock$1} = await importShared('vue');


const _hoisted_1$1 = {
  class: "card-pagination",
  "aria-label": "卡片分页"
};
const _hoisted_2$1 = { class: "page-range" };

const {computed: computed$1} = await importShared('vue');



const _sfc_main$1 = {
  __name: 'CardPagination',
  props: {
  page: { type: Number, required: true },
  pageSize: { type: Number, required: true },
  total: { type: Number, required: true },
  disabled: Boolean,
},
  emits: ['change'],
  setup(__props, { emit: __emit }) {

const props = __props;
const emit = __emit;
const pageCount = computed$1(() => Math.max(1, Math.ceil(props.total / props.pageSize)));
const first = computed$1(() => props.total ? (props.page - 1) * props.pageSize + 1 : 0);

return (_ctx, _cache) => {
  const _component_VPagination = _resolveComponent$1("VPagination");

  return (_openBlock$1(), _createElementBlock$1("nav", _hoisted_1$1, [
    _createElementVNode$1("span", _hoisted_2$1, _toDisplayString$1(first.value) + "–" + _toDisplayString$1(Math.min(__props.page * __props.pageSize, __props.total)) + " / " + _toDisplayString$1(__props.total), 1),
    _createVNode$1(_component_VPagination, {
      "model-value": __props.page,
      length: pageCount.value,
      "total-visible": 3,
      disabled: __props.disabled,
      density: "compact",
      size: "small",
      "first-aria-label": "第一页",
      "previous-aria-label": "上一页",
      "next-aria-label": "下一页",
      "last-aria-label": "最后一页",
      "page-aria-label": "第 {0} 页",
      "current-page-aria-label": "第 {0} 页，当前页",
      "onUpdate:modelValue": _cache[0] || (_cache[0] = $event => (emit('change', $event)))
    }, null, 8, ["model-value", "length", "disabled"])
  ]))
}
}

};
const CardPagination = /*#__PURE__*/_export_sfc(_sfc_main$1, [['__scopeId',"data-v-18b23643"]]);

const {resolveComponent:_resolveComponent,createVNode:_createVNode,createElementVNode:_createElementVNode,toDisplayString:_toDisplayString,createTextVNode:_createTextVNode,withCtx:_withCtx,mergeProps:_mergeProps,renderList:_renderList,Fragment:_Fragment,openBlock:_openBlock,createElementBlock:_createElementBlock,createBlock:_createBlock,createCommentVNode:_createCommentVNode,normalizeClass:_normalizeClass,withKeys:_withKeys} = await importShared('vue');


const _hoisted_1 = { class: "app-page" };
const _hoisted_2 = { class: "title-block" };
const _hoisted_3 = { class: "text-caption text-medium-emphasis" };
const _hoisted_4 = { class: "main-nav-row" };
const _hoisted_5 = { class: "global-runtime-controls" };
const _hoisted_6 = { class: "global-queue-summary" };
const _hoisted_7 = { class: "global-queue-counts" };
const _hoisted_8 = { class: "external-switch-controls" };
const _hoisted_9 = { class: "workspace" };
const _hoisted_10 = {
  key: 0,
  class: "overview-section"
};
const _hoisted_11 = { class: "metric-grid" };
const _hoisted_12 = { key: 1 };
const _hoisted_13 = { class: "sticky-control-stack management-toolbar" };
const _hoisted_14 = { class: "state-button-count" };
const _hoisted_15 = ["title"];
const _hoisted_16 = { class: "management-total text-caption text-medium-emphasis" };
const _hoisted_17 = { class: "toolbar-actions" };
const _hoisted_18 = {
  key: 0,
  class: "selection-actions"
};
const _hoisted_19 = {
  key: 1,
  class: "selection-actions"
};
const _hoisted_20 = {
  key: 0,
  class: "poster-grid"
};
const _hoisted_21 = { key: 2 };
const _hoisted_22 = { class: "sticky-control-stack management-toolbar qb-sticky-controls" };
const _hoisted_23 = { class: "state-button-count" };
const _hoisted_24 = { class: "state-button-count" };
const _hoisted_25 = { class: "management-total text-caption text-medium-emphasis" };
const _hoisted_26 = { class: "qb-task-line" };
const _hoisted_27 = {
  key: 1,
  class: "text-caption mt-1 text-truncate"
};
const _hoisted_28 = { class: "selection-actions" };
const _hoisted_29 = {
  key: 0,
  class: "poster-grid"
};
const _hoisted_30 = { key: 3 };
const _hoisted_31 = { key: 4 };
const _hoisted_32 = { key: 5 };
const _hoisted_33 = { class: "section-toolbar" };
const _hoisted_34 = { class: "section-count" };
const _hoisted_35 = { class: "rss-test-summary" };
const _hoisted_36 = {
  key: 0,
  class: "rss-feed-title"
};
const _hoisted_37 = { class: "rss-feed-url" };
const _hoisted_38 = { class: "url-cell" };
const _hoisted_39 = { class: "url-cell" };

const {computed,onBeforeUnmount,onMounted,ref,shallowRef,watch} = await importShared('vue');

const cardPageSize = 30;

const _sfc_main = {
  __name: 'AppPage',
  props: {
  api: {
    type: Object,
    default: () => ({}),
  },
},
  setup(__props) {

const props = __props;

const activeTab = ref('overview');
const vtTab = ref('rss_tasks');
const loading = ref(false);
const errorMessage = ref('');
const successMessage = ref('');
const overview = ref({ plugin: {}, counts: {}, capabilities: {} });
const rows = shallowRef([]);
const total = ref(0);
const cardPage = ref(1);
const mediaStateCounts = ref({});
const qbViewCounts = ref({});
const rssTasks = ref([]);
const allQbDownloaders = ref([]);
const siteIdentities = ref([]);
const categoryOptions = ref([]);
const selectedKeys = ref([]);
const itemBusyKey = ref('');
const batchAction = ref('');
const identifyDialog = ref(false);
const identifyItem = ref(null);
const mediaState = ref(readStoredView(
  'rssallinone.library-state',
  ['identified', 'unidentified', 'existing', 'pending', 'imported', 'rolled_back'],
  'identified',
));
const mediaType = ref('');
const mediaRssTaskIds = ref([]);
const libraryMobileFiltersOpen = ref(false);
const qbDownloaders = ref([]);
const qbDownloader = ref('');
const qbView = ref(readStoredView(
  'rssallinone.qb-view',
  ['existing', 'pending'],
  'pending',
));
const qbKeyword = ref('');
const qbMobileFiltersOpen = ref(false);
const qbTask = ref(null);
const analysisTask = ref(null);
const qbPresenceChecking = ref(false);
const rssTestingTaskId = ref('');
const rssRunningTaskId = ref('');
const manualRunningMode = ref('');
const manualStoppingTaskId = ref('');
const rssBackgroundTask = ref(null);
const rssControlLoading = ref(false);
const rssTestDialog = ref(false);
const rssTestResult = ref(null);
const pendingImport = ref({ running: false, batch: null, pending: 0, importing: 0, active_watches: 0 });
const pendingImportStarting = ref(false);
const pendingImportEndingWait = ref(false);
const catchupState = ref(null);
const scanState = ref(null);
const catchupBusy = ref(false);
const scanBusy = ref(false);
const clearingTasks = ref(false);
let qbPollTimer = null;
let rssPollTimer = null;
let pendingImportPollTimer = null;
let analysisPollTimer = null;
let disposed = false;
let activeLoadId = 0;

const tabs = [
  { title: '总览', value: 'overview', icon: 'mdi-view-dashboard-outline' },
  { title: '文件管理', value: 'files', icon: 'mdi-folder-multiple-outline' },
  { title: '入库管理', value: 'library', icon: 'mdi-database-import-outline' },
  { title: 'QB 管理', value: 'qb', icon: 'mdi-download-box-outline' },
  { title: 'VT+', value: 'vt', icon: 'mdi-rss-box' },
  { title: '后台任务', value: 'tasks', icon: 'mdi-progress-clock' },
];

const rssHistoryHeaders = [
  { title: '标题', key: 'title', minWidth: 220 },
  { title: '任务', key: 'task_id', width: 150 },
  { title: '状态', key: 'status', width: 120 },
  { title: '原因', key: 'reason', minWidth: 220 },
  { title: '时间', key: 'updated_at', minWidth: 170 },
];

const rssTestHeaders = [
  { title: '状态', key: 'status', width: 130 },
  { title: '标题', key: 'title', minWidth: 300 },
  { title: '种子 ID', key: 'torrent_id', width: 100 },
  { title: '发布时间', key: 'published', minWidth: 180 },
  { title: '种子链接', key: 'enclosure_url_masked', minWidth: 300 },
  { title: '详情链接', key: 'detail_url_masked', minWidth: 300 },
  { title: '原因', key: 'reason', minWidth: 220 },
];

const siteHeaders = [
  { title: '站点', key: 'name', minWidth: 180 },
  { title: '地址', key: 'domain', minWidth: 260 },
  { title: '认证方式', key: 'auth_mode', width: 120 },
  { title: '启用', key: 'enabled', width: 90 },
  { title: '状态', key: 'ready', width: 100 },
];

const taskHeaders = [
  { title: '任务类型', key: 'task_type_text', minWidth: 160 },
  { title: '任务名称', key: 'task_name_text', minWidth: 180 },
  { title: '状态', key: 'state_text', width: 110 },
  { title: '当前项目', key: 'current_item', minWidth: 180 },
  { title: '进度', key: 'progress_text', width: 120 },
  { title: '结果 / 错误', key: 'result_text', minWidth: 260 },
  { title: '更新时间', key: 'updated_at', minWidth: 170 },
];

const capabilityNameLabels = {
  moviepilot: 'MoviePilot 本机能力',
  qbittorrent: 'qBittorrent 下载器',
  clouddrive: 'CloudDrive2 上传监控',
  catchup: 'Emby 追更控制',
  scanner: 'SA 扫库控制',
  rss_reader: 'RSS 读取与推送',
  local_inventory: '本地库存检查',
  hardlink_import: '硬链接入库',
};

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
};

const taskTypeLabels = {
  rss_run: 'RSS 任务执行',
  qb_refresh: 'QB 刷新识别',
  file_batch_recognition: '文件批量识别',
  manual_local_init: '手动添加本地初始化',
  media_analysis: '媒体分析',
};

const taskStateLabels = {
  queued: '排队中',
  running: '运行中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
};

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
})));

const qbRefreshing = computed(() => ['queued', 'running'].includes(qbTask.value?.state));
const rssEnabled = computed(() => overview.value.plugin?.rss_enabled !== false);
const pendingImportState = computed(() => pendingImport.value?.batch?.state || '');
const pendingImportActive = computed(() => Boolean(pendingImport.value?.running));
const pendingImportStateText = computed(() => ({
  starting: '正在关闭外部开关',
  running: '正在处理',
  paused_risk: '风控暂停',
  waiting_scan_callback: '等待 Emby 扫库完成',
  restore_failed: '恢复开关失败',
}[pendingImportState.value] || (pendingImportActive.value ? '队列运行中' : '队列空闲')));
const rssTaskFilterOptions = computed(() => (rssTasks.value || []).map(task => ({
  title: `${task.config?.task_type === 'manual' ? '手动添加' : 'RSS'} · ${task.name || task.id}`,
  value: String(task.id || ''),
})).filter(item => item.value));
const mediaStateOptions = [
  { title: '已识别', value: 'identified' },
  { title: '未识别', value: 'unidentified' },
  { title: '已存在', value: 'existing' },
  { title: '待入库', value: 'pending' },
  { title: '已入库', value: 'imported' },
  { title: '已回退', value: 'rolled_back' },
];
const selectedItems = computed(() => rows.value.filter(
  item => selectedKeys.value.includes(itemKey(item)),
));
const selectedStates = computed(() => selectedItems.value.map(item => item.state || ''));
const selectionAllImported = computed(() => (
  selectedItems.value.length > 0
  && selectedStates.value.every(state => state === 'imported')
));
const selectionCanQueue = computed(() => (
  selectedItems.value.length > 0
  && selectedStates.value.every(state => ['identified', 'rolled_back'].includes(state))
));
const selectionCanImport = computed(() => (
  selectedItems.value.length > 0
  && selectedStates.value.every(state => ['identified', 'pending', 'rolled_back'].includes(state))
));
const selectionCanDeleteSource = computed(() => (
  selectedItems.value.length > 0
  && selectedStates.value.every(state => state !== 'imported')
));
const qbProgress = computed(() => {
  const processed = Number(qbTask.value?.processed || 0);
  const taskTotal = Number(qbTask.value?.total || 0);
  return taskTotal > 0 ? Math.round((processed / taskTotal) * 100) : 0
});

const rssTestLabels = {
  ready: '可处理',
  filtered: '已过滤',
  missing_enclosure: '缺少种子链接',
  duplicate: '重复',
  invalid: '无效',
};

function unwrap(response) {
  return response?.data ?? response
}

function normalizeTaskRows(items) {
  return (items || []).map(item => {
    const firstResultError = (item.result?.errors || []).find(error => error?.message)?.message || '';
    const hasFailures = Number(item.failed || item.result?.failed || 0) > 0
      || Boolean(item.error_message || item.result?.errors?.length);
    const resultText = conciseTaskError(
      item.error_message || firstResultError || (hasFailures ? '存在失败项目' : '-'),
    );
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
    const value = window.localStorage.getItem(key);
    return allowedValues.includes(value) ? value : fallback
  } catch {
    return fallback
  }
}

function persistStoredView(key, value, allowedValues) {
  if (!allowedValues.includes(value)) return
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Keep filtering usable when browser storage is unavailable.
  }
}

function conciseTaskError(value) {
  return String(value)
    .replace(/\s*[:：]?\s*https?:\/\/[^\s"'<>]+/gi, '')
    .replace(/\b(?:for\s+)?url\s*[:=]?\s*\(?\s*$/i, '')
    .replace(/\s*[,;，；|]+\s*$/g, '')
    .replace(/\s+/g, ' ')
    .trim()
}

function uniqueTexts(values) {
  const result = [];
  for (const value of values || []) {
    const text = String(value || '').trim();
    if (text && !result.some(item => item.toLocaleLowerCase() === text.toLocaleLowerCase())) {
      result.push(text);
    }
  }
  return result
}

function torrentRecognition(item) {
  const expectedFiles = item.details?.inventory_plan?.expected_files || [];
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
  const date = new Date(value || '');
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
  }).formatToParts(date);
  const values = Object.fromEntries(parts.map(part => [part.type, part.value]));
  return `${values.year}-${values.month}-${values.day} ${values.hour}:${values.minute}:${values.second}`
}

function toggleSelected(item) {
  const key = itemKey(item);
  selectedKeys.value = selectedKeys.value.includes(key)
    ? selectedKeys.value.filter(value => value !== key)
    : [...selectedKeys.value, key];
}

function selectAllVisible() {
  selectedKeys.value = rows.value.map(itemKey);
}

function clearSelection() {
  selectedKeys.value = [];
}

function externalStateColor(state) {
  if (state === true) return 'success'
  if (state === false) return 'error'
  return 'default'
}

async function controlCatchup(forceRead = false) {
  if (catchupBusy.value) return
  catchupBusy.value = true;
  try {
    const action = forceRead || catchupState.value === null ? 'read' : 'toggle';
    const response = unwrap(await props.api.post(
      'plugin/RssAllInOne/external/catchup/control',
      { action },
    )) || {};
    if (!response.success) throw new Error(response.message || '追更开关操作失败')
    catchupState.value = Boolean(response.enabled);
    if (!forceRead) successMessage.value = response.message || '追更状态已更新';
  } catch (error) {
    catchupState.value = null;
    errorMessage.value = error?.message || '追更开关操作失败';
  } finally {
    catchupBusy.value = false;
  }
}

async function controlScan(forceRead = false) {
  if (scanBusy.value) return
  scanBusy.value = true;
  try {
    const action = forceRead || scanState.value === null ? 'read' : 'toggle';
    const response = unwrap(await props.api.post(
      'plugin/RssAllInOne/external/scan/control',
      { action },
    )) || {};
    if (!response.success) throw new Error(response.message || 'SA 扫库开关操作失败')
    scanState.value = Boolean(response.enabled);
    if (!forceRead) successMessage.value = response.message || 'SA 扫库状态已更新';
  } catch (error) {
    scanState.value = null;
    errorMessage.value = error?.message || 'SA 扫库开关操作失败';
  } finally {
    scanBusy.value = false;
  }
}

async function refreshMainPage() {
  await Promise.allSettled([
    loadActive(),
    controlCatchup(true),
    controlScan(true),
  ]);
}

async function reloadForFilter() {
  cardPage.value = 1;
  rows.value = [];
  clearSelection();
  await loadActive();
}

async function changeCardPage(value) {
  const page = Math.max(1, Math.min(Number(value) || 1, Math.max(1, Math.ceil(total.value / cardPageSize))));
  if (page === cardPage.value || loading.value || batchAction.value || itemBusyKey.value) return
  cardPage.value = page;
  rows.value = [];
  clearSelection();
  await loadActive();
}

async function clearBackgroundTasks() {
  if (clearingTasks.value) return
  clearingTasks.value = true;
  errorMessage.value = '';
  successMessage.value = '';
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/tasks/clear'),
    ) || {};
    if (!response.success) throw new Error(response.message || '清除后台任务失败')
    successMessage.value = response.message || '已清除后台任务';
    await loadActive();
  } catch (error) {
    errorMessage.value = error?.message || '清除后台任务失败';
  } finally {
    clearingTasks.value = false;
  }
}

async function loadCategories(isCurrent = () => true) {
  const response = unwrap(await props.api.get('plugin/RssAllInOne/categories'));
  if (response?.success === false) throw new Error(response.message || '读取分类失败')
  if (!isCurrent()) return response
  categoryOptions.value = response?.items || [];
  return response
}

async function loadOverview(isCurrent = () => true) {
  const response = unwrap(await props.api.get('plugin/RssAllInOne/overview'));
  if (response?.success === false) throw new Error(response.message || '读取总览失败')
  if (!isCurrent()) return response
  overview.value = response || overview.value;
  if (response?.pending_import) pendingImport.value = response.pending_import;
  if (response?.analysis_task?.id && !['queued', 'running'].includes(analysisTask.value?.state)) {
    analysisTask.value = response.analysis_task;
    scheduleAnalysisPoll(response.analysis_task.id);
  }
  if (response?.qb_task?.id && !qbTask.value?.id) {
    qbTask.value = response.qb_task;
    scheduleQbPoll(response.qb_task.id);
  }
  if (response?.manual_task?.id) {
    rssBackgroundTask.value = response.manual_task;
    rssRunningTaskId.value = String(
      response.manual_task?.result?.rss_task_id || '',
    );
    manualRunningMode.value = String(
      response.manual_task?.result?.run_mode || 'all',
    );
    if (['queued', 'running'].includes(response.manual_task.state)) {
      scheduleRssPoll(response.manual_task.id);
    }
  }
  if (response?.rss_task?.id && !rssBackgroundTask.value?.id) {
    rssBackgroundTask.value = response.rss_task;
    scheduleRssPoll(response.rss_task.id);
  }
  return response
}

async function loadPendingImportStatus({ reloadCards = false } = {}) {
  try {
    const response = unwrap(await props.api.get('plugin/RssAllInOne/import/status'));
    if (response?.success) {
      const wasRunning = pendingImportActive.value;
      pendingImport.value = response;
      if (reloadCards && activeTab.value === 'library' && (wasRunning || response.running)) {
        await loadActive();
      }
    }
  } catch (error) {
    errorMessage.value = error?.message || '读取待入库队列状态失败';
  }
}

function schedulePendingImportPoll() {
  window.clearTimeout(pendingImportPollTimer);
  pendingImportPollTimer = window.setTimeout(async () => {
    await loadPendingImportStatus({ reloadCards: true });
    schedulePendingImportPoll();
  }, pendingImportActive.value ? 5000 : 15000);
}

async function runPendingImport() {
  if (pendingImportStarting.value || pendingImportActive.value) return
  pendingImportStarting.value = true;
  errorMessage.value = '';
  successMessage.value = '';
  try {
    const response = unwrap(await props.api.post('plugin/RssAllInOne/import/run', {}));
    if (!response?.success) throw new Error(response?.message || '待入库队列启动失败')
    successMessage.value = response.message || '待入库队列已启动';
    await loadPendingImportStatus({ reloadCards: true });
  } catch (error) {
    errorMessage.value = error?.message || '待入库队列启动失败';
  } finally {
    pendingImportStarting.value = false;
  }
}

async function cancelPendingImportWait() {
  if (pendingImportEndingWait.value || pendingImportState.value !== 'waiting_scan_callback') return
  pendingImportEndingWait.value = true;
  errorMessage.value = '';
  successMessage.value = '';
  try {
    const response = unwrap(await props.api.post('plugin/RssAllInOne/import/wait/cancel', {}));
    if (!response?.success) throw new Error(response?.message || '结束扫库等待失败')
    successMessage.value = response.message || '已结束扫库等待';
    await loadPendingImportStatus({ reloadCards: true });
  } catch (error) {
    errorMessage.value = error?.message || '结束扫库等待失败';
  } finally {
    pendingImportEndingWait.value = false;
  }
}

async function loadQbDownloaders(isCurrent = () => true) {
  const response = unwrap(
    await props.api.get('plugin/RssAllInOne/qb/downloaders'),
  );
  if (response?.success === false) throw new Error(response.message || '读取 qB 节点失败')
  if (!isCurrent()) return response
  allQbDownloaders.value = response?.items || [];
  qbDownloaders.value = allQbDownloaders.value
    .filter(item => (item.categories || []).length > 0)
    .map(item => ({
      title: `${item.name}${item.default ? ' · 默认' : ''}${item.ready ? '' : ' · 未就绪'} · ${item.categories?.join(', ') || '无管理分类'}`,
      value: item.name,
      disabled: !item.ready,
    }));
  return response
}

async function loadSites(strict = false, isCurrent = () => true) {
  const response = unwrap(await props.api.get('plugin/RssAllInOne/sites'));
  if (!isCurrent()) return response
  if (!response?.success) {
    siteIdentities.value = [];
    if (strict) throw new Error(response?.message || '读取站点身份失败')
    return response
  }
  siteIdentities.value = response.items || [];
  return response
}

async function loadRssTasks(isCurrent = () => true) {
  const response = unwrap(await props.api.get('plugin/RssAllInOne/rss/tasks', {
    params: { offset: 0, limit: 100 },
  }));
  if (response?.success === false) throw new Error(response.message || '读取 RSS 任务失败')
  if (!isCurrent()) return response
  rssTasks.value = response?.items || [];
  return response
}

async function loadActive() {
  const loadId = ++activeLoadId;
  const requestedTab = activeTab.value;
  const requestedVtTab = vtTab.value;
  const isStale = () => (
    loadId !== activeLoadId
    || activeTab.value !== requestedTab
    || (requestedTab === 'vt' && vtTab.value !== requestedVtTab)
  );
  const isCurrent = () => !isStale();
  let contextRefresh = Promise.resolve();
  const refreshContext = loaders => {
    contextRefresh = Promise.allSettled(loaders.map(load => load())).then(results => {
      if (isStale()) return
      const errors = results.filter(result => result.status === 'rejected');
      if (errors.length && !errorMessage.value) {
        errorMessage.value = errors.map(result => result.reason?.message || '辅助数据加载失败').join('；');
      }
    });
  };
  loading.value = true;
  errorMessage.value = '';
  successMessage.value = '';
  try {
    if (requestedTab === 'overview') {
      await loadOverview(isCurrent);
      if (isStale()) return
      rows.value = [];
      total.value = 0;
      return
    }
    if (requestedTab === 'files') {
      await loadOverview(isCurrent);
      if (isStale()) return
      rows.value = [];
      total.value = 0;
      return
    }

    if (requestedTab === 'vt' && requestedVtTab === 'rss_tasks') {
      refreshContext([
        () => loadOverview(isCurrent),
        () => loadQbDownloaders(isCurrent),
        () => loadSites(false, isCurrent),
      ]);
      const response = await loadRssTasks(isCurrent);
      if (isStale()) return
      rssTasks.value = response?.items || [];
      rows.value = [];
      total.value = Number(response?.total || 0);
      return
    }

    if (requestedTab === 'vt' && requestedVtTab === 'sites') {
      refreshContext([() => loadOverview(isCurrent)]);
      await loadSites(true, isCurrent);
      if (isStale()) return
      rows.value = siteIdentities.value;
      total.value = siteIdentities.value.length;
      return
    }

    let path = '';
    let params = { offset: 0, limit: 100 };
    if (['library', 'qb'].includes(requestedTab)) {
      params = { offset: (cardPage.value - 1) * cardPageSize, limit: cardPageSize, compact: true };
    }
    if (requestedTab === 'library') {
      path = 'media';
      params = {
        ...params,
        state: mediaState.value,
        media_type: mediaType.value,
        rss_task_ids: mediaRssTaskIds.value.join(','),
      };
    } else if (requestedTab === 'qb') {
      path = 'torrents';
      params = {
        ...params,
        downloader_id: qbDownloader.value,
        view: qbView.value,
        keyword: (qbKeyword.value || '').trim(),
      };
    } else if (requestedTab === 'tasks') {
      path = 'tasks';
    } else if (requestedTab === 'vt' && requestedVtTab === 'rss_history') {
      path = 'rss/history';
    }

    if (!path) {
      await loadOverview(isCurrent);
      if (isStale()) return
      rows.value = [];
      total.value = 0;
      return
    }

    const contextLoaders = [() => loadOverview(isCurrent)];
    if (requestedTab === 'library') {
      contextLoaders.push(
        () => loadCategories(isCurrent),
        () => loadRssTasks(isCurrent),
      );
    } else if (requestedTab === 'qb') {
      contextLoaders.push(
        () => loadCategories(isCurrent),
        () => loadQbDownloaders(isCurrent),
      );
    }
    refreshContext(contextLoaders);
    const response = unwrap(await props.api.get(`plugin/RssAllInOne/${path}`, { params }));
    if (isStale()) return
    if (response?.success === false) throw new Error(response.message || '数据加载失败')
    if (['library', 'qb'].includes(requestedTab)) {
      const lastPage = Math.max(1, Math.ceil(Number(response?.total || 0) / cardPageSize));
      if (cardPage.value > lastPage) {
        cardPage.value = lastPage;
        rows.value = [];
        clearSelection();
        await loadActive();
        return
      }
    }
    const items = response?.items || [];
    if (requestedTab === 'tasks') {
      rows.value = normalizeTaskRows(items);
    } else if (requestedTab === 'library') {
      mediaStateCounts.value = response?.state_counts || {};
      rows.value = items.map(item => ({
        ...item,
        row_key: item.id,
        media_category: item.card_summary?.media_category || item.details?.path_plan?.category || item.category,
        poster: item.poster || item.details?.media?.poster_path || '',
        inventory_state: item.details?.inventory?.folder_status === 'exists'
          ? (Number(item.details?.inventory?.missing_count || 0) ? 'partial' : 'exists')
          : item.details?.inventory?.folder_status || 'missing',
        recognition_state: item.state === 'unidentified' ? 'unidentified' : 'identified',
      }));
    } else if (requestedTab === 'qb') {
      qbViewCounts.value = response?.view_counts || {};
      rows.value = items.map(item => {
        if (item.card_summary) return {
          ...item,
          row_key: `${item.downloader_id}:${item.info_hash}`,
          qb_category: item.category,
          media_category: item.card_summary.media_category || item.details?.automatic_category || '',
          target_name: item.card_summary.target_name,
        }
        const recognition = torrentRecognition(item);
        const mappings = item.details?.file_mappings || [];
        const pendingMappings = mappings.filter(mapping => !mapping.inventory_exists).length;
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
      });
    } else {
      rows.value = items;
    }
    total.value = Number(response?.total || 0);
    selectedKeys.value = selectedKeys.value.filter(key => rows.value.some(item => itemKey(item) === key));
  } catch (error) {
    if (isStale()) return
    errorMessage.value = error?.message || '数据加载失败';
    rows.value = [];
    total.value = 0;
  } finally {
    if (loadId === activeLoadId) loading.value = false;
    await contextRefresh;
  }
}

async function saveRssTasks(items) {
  loading.value = true;
  errorMessage.value = '';
  successMessage.value = '';
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/rss/tasks', { items }),
    );
    if (!response?.success) {
      throw new Error(response?.message || 'RSS 任务保存失败')
    }
    rssTasks.value = response.items || [];
    total.value = Number(response.total || 0);
    successMessage.value = response.message || 'RSS 任务已保存';
    await Promise.all([loadOverview(), loadQbDownloaders()]);
  } catch (error) {
    errorMessage.value = error?.message || 'RSS 任务保存失败';
  } finally {
    loading.value = false;
  }
}

async function testRssTask(task) {
  rssTestingTaskId.value = String(task?.id || '');
  errorMessage.value = '';
  successMessage.value = '';
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/rss/test', { task }),
    );
    if (!response?.success || !response?.result) {
      throw new Error(response?.message || 'RSS 测试失败')
    }
    rssTestResult.value = response.result;
    rssTestDialog.value = true;
    successMessage.value = response.message || 'RSS 测试完成';
  } catch (error) {
    rssTestResult.value = null;
    errorMessage.value = error?.message || 'RSS 测试失败';
  } finally {
    rssTestingTaskId.value = '';
  }
}

async function controlRss(enabled) {
  rssControlLoading.value = true;
  errorMessage.value = '';
  successMessage.value = '';
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/rss/control', { enabled }),
    );
    if (!response?.success) throw new Error(response?.message || 'RSS 调度开关保存失败')
    overview.value.plugin = {
      ...(overview.value.plugin || {}),
      rss_enabled: Boolean(response.enabled),
    };
    successMessage.value = response.message || 'RSS 调度状态已更新';
  } catch (error) {
    errorMessage.value = error?.message || 'RSS 调度开关保存失败';
  } finally {
    rssControlLoading.value = false;
  }
}

async function runRssTask(request) {
  const task = request?.task || request;
  const runMode = ['single', 'repair'].includes(request?.runMode)
    ? request.runMode
    : 'all';
  if (runMode === 'repair' && !window.confirm(
    `修复手动添加任务“${task?.name || task?.id || ''}”的存量元数据？\n\n` +
    '会逐张重新读取种子详情页，并修正本地文件、目录和 qB 任务名称。',
  )) return
  const configuredTaskId = String(task?.id || '');
  rssRunningTaskId.value = configuredTaskId;
  manualRunningMode.value = task?.config?.task_type === 'manual' ? runMode : '';
  errorMessage.value = '';
  successMessage.value = '';
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/rss/run', {
        task_id: configuredTaskId,
        run_mode: runMode,
      }),
    );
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
    };
    successMessage.value = response.message || 'RSS 执行已启动';
    scheduleRssPoll(response.task_id);
  } catch (error) {
    rssRunningTaskId.value = '';
    manualRunningMode.value = '';
    errorMessage.value = error?.message || 'RSS 执行启动失败';
  }
}

async function stopManualTask(task) {
  const configuredTaskId = String(task?.id || '');
  if (!configuredTaskId || manualStoppingTaskId.value) return
  manualStoppingTaskId.value = configuredTaskId;
  errorMessage.value = '';
  successMessage.value = '';
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/rss/manual/stop', {
        task_id: String(rssBackgroundTask.value?.id || ''),
      }),
    );
    if (!response?.success) throw new Error(response?.message || '停止手动添加处理失败')
    successMessage.value = response.message || '已请求停止手动添加处理';
    if (response.task_id) scheduleRssPoll(response.task_id);
  } catch (error) {
    manualStoppingTaskId.value = '';
    errorMessage.value = error?.message || '停止手动添加处理失败';
  }
}

async function clearManualTask(task) {
  const taskId = String(task?.id || '');
  if (!taskId) return
  const taskName = String(task?.name || taskId);
  if (!window.confirm(
    `只清理手动添加任务“${taskName}”的 qB 插件记录？\n\n` +
    '本地目录识别卡片、qB任务和本地文件都会保留。',
  )) return
  errorMessage.value = '';
  successMessage.value = '';
  try {
    const response = unwrap(await props.api.post(
      'plugin/RssAllInOne/data/clear-task-records',
      {
        task_id: taskId,
        qb_category: String(task?.config?.qb_category || ''),
        confirm: 'CLEAR_MANUAL_TASK',
      },
    ));
    if (!response?.success) throw new Error(response?.message || '清理手动添加记录失败')
    const counts = response.counts || {};
    successMessage.value = response.message || (
      `已清理 qB 卡片 ${counts.media || 0} 条，历史 ${counts.history || 0} 条`
    );
    await loadActive();
  } catch (error) {
    errorMessage.value = error?.message || '清理手动添加记录失败';
  }
}

async function repairManualMandarin(task) {
  const taskId = String(task?.id || '');
  if (!taskId) return
  const taskName = String(task?.name || taskId);
  if (!window.confirm(
    `只修复手动添加任务“${taskName}”中已识别且明确命中国配的存量卡片？\n\n` +
    '允许国配的媒体分类不会修改，未识别卡片会跳过。',
  )) return
  errorMessage.value = '';
  successMessage.value = '';
  try {
    const response = unwrap(await props.api.post(
      'plugin/RssAllInOne/data/repair-manual-mandarin',
      { task_id: taskId },
    ));
    if (!response?.success && !response?.partial) {
      throw new Error(response?.message || '修复存量国配失败')
    }
    successMessage.value = response.message || '存量国配修复完成';
    await loadActive();
  } catch (error) {
    errorMessage.value = error?.message || '修复存量国配失败';
  }
}

function scheduleRssPoll(taskId) {
  if (!taskId) return
  window.clearTimeout(rssPollTimer);
  rssPollTimer = window.setTimeout(() => pollRssTask(taskId), 1200);
}

async function pollRssTask(taskId) {
  try {
    const response = unwrap(
      await props.api.get(`plugin/RssAllInOne/tasks/${taskId}`),
    );
    if (!response?.success || !response?.task) return
    rssBackgroundTask.value = response.task;
    if (['queued', 'running'].includes(response.task.state)) {
      scheduleRssPoll(taskId);
      return
    }
    const result = response.task.result || {};
    const manualMode = result.mode === 'manual';
    const singleMode = manualMode && result.run_mode === 'single';
    const repairMode = manualMode && result.run_mode === 'repair';
    successMessage.value = response.task.state === 'succeeded'
      ? (manualMode
          ? `${repairMode ? '手动添加存量元数据修复完成' : (singleMode ? '手动添加试跑完成' : '手动添加自动处理完成')}：本次处理 ${result.handled || 0} 项，失败 ${result.failed || 0} 项`
          : `RSS 执行完成：加入 ${result.queued || 0}，已存在 ${result.existing || 0}，来源重复 ${result.duplicate_source || 0}，失败 ${result.failed || 0}`)
      : `${manualMode ? '手动添加处理' : 'RSS 执行'}已${response.task.state === 'cancelled' ? '停止' : '结束'}`;
    rssRunningTaskId.value = '';
    manualRunningMode.value = '';
    manualStoppingTaskId.value = '';
    await loadOverview();
  } catch (error) {
    rssRunningTaskId.value = '';
    manualRunningMode.value = '';
    manualStoppingTaskId.value = '';
    errorMessage.value = error?.message || '读取 RSS 执行进度失败';
  }
}

function scheduleQbPoll(taskId) {
  if (!taskId) return
  window.clearTimeout(qbPollTimer);
  qbPollTimer = window.setTimeout(() => pollQbTask(taskId), 1200);
}

async function pollQbTask(taskId) {
  try {
    const response = unwrap(
      await props.api.get(`plugin/RssAllInOne/tasks/${taskId}`),
    );
    if (!response?.success || !response?.task) return
    qbTask.value = response.task;
    if (['queued', 'running'].includes(response.task.state)) {
      scheduleQbPoll(taskId);
    } else {
      await loadActive();
    }
  } catch (error) {
    errorMessage.value = error?.message || '读取 QB 刷新进度失败';
  }
}

async function refreshQb() {
  if (qbPresenceChecking.value) return
  errorMessage.value = '';
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/qb/refresh', {
        force_recognition: true,
      }),
    );
    if (!response?.success && !response?.task_id) {
      errorMessage.value = response?.message || 'QB 刷新启动失败';
      return
    }
    qbTask.value = {
      id: response.task_id,
      state: 'running',
      processed: 0,
      total: 0,
      current_item: '',
    };
    scheduleQbPoll(response.task_id);
  } catch (error) {
    errorMessage.value = error?.message || 'QB 刷新启动失败';
  }
}

async function checkQbPresence() {
  if (qbPresenceChecking.value || qbRefreshing.value || batchAction.value) return
  qbPresenceChecking.value = true;
  errorMessage.value = '';
  successMessage.value = '';
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/qb/check-presence', {
        downloader_id: qbDownloader.value,
        keyword: (qbKeyword.value || '').trim(),
      }),
    ) || {};
    clearSelection();
    await loadActive();
    if (response.success) {
      successMessage.value = response.message;
    } else {
      const details = (response.errors || []).slice(0, 3)
        .map(item => `${item.downloader_id}：${item.message}`).join('；');
      errorMessage.value = `${response.message || '核对任务失败'}${details ? `；${details}` : ''}`;
    }
  } catch (error) {
    errorMessage.value = error?.message || '核对任务失败';
  } finally {
    qbPresenceChecking.value = false;
  }
}

async function deleteSelectedQbTasks() {
  if (!selectedItems.value.length || batchAction.value || qbPresenceChecking.value) return
  batchAction.value = 'delete_qb_task';
  errorMessage.value = '';
  successMessage.value = '';
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/qb/delete', {
        items: selectedItems.value.map(item => ({
          downloader_id: item.downloader_id,
          info_hash: item.info_hash,
        })),
      }),
    );
    if (!response?.success && !response?.partial) {
      throw new Error(response?.message || 'QB 任务删除失败')
    }
    if (response.partial) {
      const failures = (response.results || [])
        .filter(item => !item.success)
        .slice(0, 3)
        .map(item => item.message)
        .join('；');
      errorMessage.value = `${response.message}${failures ? `：${failures}` : ''}`;
    } else {
      successMessage.value = response.message || 'QB 任务已删除，下载文件已保留';
    }
    clearSelection();
    await loadActive();
  } catch (error) {
    errorMessage.value = error?.message || 'QB 任务删除失败';
  } finally {
    batchAction.value = '';
  }
}

function openIdentify(item) {
  identifyItem.value = item;
  identifyDialog.value = true;
}

function scheduleAnalysisPoll(taskId) {
  if (disposed || !taskId) return
  window.clearTimeout(analysisPollTimer);
  analysisPollTimer = window.setTimeout(() => pollAnalysisTask(taskId), 1500);
}

async function runAnalysis(item, kind) {
  if (['queued', 'running'].includes(analysisTask.value?.state)) return
  const mediaId = activeTab.value === 'qb' ? item.media_id : item.id;
  if (!mediaId) return
  errorMessage.value = '';
  successMessage.value = '';
  analysisTask.value = { state: 'queued', result: { media_id: mediaId, kind } };
  try {
    const response = unwrap(await props.api.post('plugin/RssAllInOne/media/analysis/run', {
      media_id: mediaId, kind,
    }));
    if (disposed) return
    if (!response?.success || !response.task_id) throw new Error(response?.message || '启动提取失败')
    analysisTask.value = { id: response.task_id, state: 'queued', result: { media_id: mediaId, kind } };
    successMessage.value = response.message || '提取已启动';
    scheduleAnalysisPoll(response.task_id);
  } catch (error) {
    if (disposed) return
    analysisTask.value = null;
    errorMessage.value = error?.message || '启动提取失败';
  }
}

async function pollAnalysisTask(taskId) {
  if (disposed) return
  try {
    const response = unwrap(await props.api.get(`plugin/RssAllInOne/tasks/${taskId}`));
    if (disposed || analysisTask.value?.id !== taskId) return
    if (!response?.success || !response.task) throw new Error(response?.message || '读取提取进度失败')
    analysisTask.value = response.task;
    if (['queued', 'running'].includes(response.task.state)) {
      scheduleAnalysisPoll(taskId);
      return
    }
    const result = response.task.result || {};
    const label = { sha1: 'SHA1', intro: '片头', metadata: '媒体信息' }[result.kind] || '媒体信息';
    await loadActive();
    if (disposed) return
    if (response.task.state === 'succeeded') {
      const stage = result.summary?.[result.kind] || {};
      successMessage.value = result.kind === 'sha1'
        ? `SHA1 计算完成：${result.succeeded || 0}/${result.total || 0} 个文件${result.skipped ? `；库存已存在，跳过 ${result.skipped} 个文件` : ''}`
        : result.kind === 'intro'
        ? `片头提取完成：已检测 ${stage.completed || 0}/${stage.total || result.total || 0} · 匹配 ${stage.matched || 0} · 未匹配 ${stage.unmatched || 0}${stage.state === 'waiting_peers' || stage.state === 'pending' ? ' · 等待可比较的同季剧集' : ''}`
        : `${label}提取完成：${result.succeeded || 0}/${result.total || 0} 个文件`;
    } else {
      errorMessage.value = response.task.error_message || `${label}${result.kind === 'sha1' ? '计算' : '提取'}失败，请查看后台任务`;
    }
  } catch (error) {
    if (disposed) return
    errorMessage.value = error?.message || '读取提取进度失败';
    // Keep the running state and reconnect; a temporary request error must not allow duplicate work.
    scheduleAnalysisPoll(taskId);
  }
}

async function refreshItem(item) {
  const key = itemKey(item);
  if (activeTab.value === 'library' && !item.id) {
    errorMessage.value = '该记录缺少媒体 ID，暂时无法刷新';
    return
  }
  if (activeTab.value !== 'library' && (!item.downloader_id || !item.info_hash)) {
    errorMessage.value = '该记录没有关联的 qB 任务，暂时无法重新识别';
    return
  }
  itemBusyKey.value = key;
  errorMessage.value = '';
  successMessage.value = '';
  try {
    const response = activeTab.value === 'library'
      ? unwrap(await props.api.post('plugin/RssAllInOne/media/refresh', {
        media_id: item.id,
      }))
      : unwrap(await props.api.post('plugin/RssAllInOne/qb/item/refresh', {
        downloader_id: item.downloader_id,
        info_hash: item.info_hash,
      }));
    if (!response?.success) throw new Error(response?.message || '刷新失败')
    successMessage.value = response.message || '任务已刷新';
    await loadActive();
  } catch (error) {
    errorMessage.value = error?.message || '刷新失败';
  } finally {
    itemBusyKey.value = '';
  }
}

async function refreshSelectedInventory() {
  if (!selectedItems.value.length || batchAction.value) return
  batchAction.value = 'refresh_inventory';
  errorMessage.value = '';
  successMessage.value = '';
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/media/inventory/refresh-batch', {
        media_ids: selectedItems.value.map(item => item.id),
      }),
    );
    if (!response?.success && !response?.partial) {
      throw new Error(response?.message || '批量库存复查失败')
    }
    if (response.partial) {
      const failures = (response.results || [])
        .filter(item => !item.success)
        .slice(0, 3)
        .map(item => item.message)
        .join('；');
      errorMessage.value = `${response.message}${failures ? `：${failures}` : ''}`;
    } else {
      successMessage.value = response.message || '库存复查完成';
    }
    await loadActive();
  } catch (error) {
    errorMessage.value = error?.message || '批量库存复查失败';
  } finally {
    batchAction.value = '';
  }
}

async function saveManualIdentify(payload) {
  const key = itemKey(identifyItem.value || payload);
  itemBusyKey.value = key;
  errorMessage.value = '';
  successMessage.value = '';
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/qb/item/identify', payload),
    );
    if (!response?.success) throw new Error(response?.message || '人工识别失败')
    identifyDialog.value = false;
    identifyItem.value = null;
    successMessage.value = response.message || '已按指定信息重新识别';
    await loadActive();
  } catch (error) {
    errorMessage.value = error?.message || '人工识别失败';
  } finally {
    itemBusyKey.value = '';
  }
}

async function deleteMediaRecord(item) {
  if (!window.confirm(`只删除插件记录“${item.title || item.source_name || ''}”？`)) return
  itemBusyKey.value = itemKey(item);
  errorMessage.value = '';
  successMessage.value = '';
  try {
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/media/delete', { media_id: item.id }),
    );
    if (!response?.success) throw new Error(response?.message || '删除记录失败')
    successMessage.value = response.message || '媒体记录已删除';
    selectedKeys.value = selectedKeys.value.filter(value => value !== itemKey(item));
    await loadActive();
  } catch (error) {
    errorMessage.value = error?.message || '删除记录失败';
  } finally {
    itemBusyKey.value = '';
  }
}

async function markUnidentified(item) {
  itemBusyKey.value = itemKey(item);
  errorMessage.value = '';
  successMessage.value = '';
  try {
    const payload = activeTab.value === 'qb'
      ? { downloader_id: item.downloader_id, info_hash: item.info_hash }
      : { media_id: item.id };
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/media/mark-unidentified', payload),
    );
    if (!response?.success) throw new Error(response?.message || '移入未识别失败')
    successMessage.value = response.message || '卡片已移入未识别';
    selectedKeys.value = selectedKeys.value.filter(value => value !== itemKey(item));
    await loadActive();
  } catch (error) {
    errorMessage.value = error?.message || '移入未识别失败';
  } finally {
    itemBusyKey.value = '';
  }
}

const mediaActionLabels = {
  queue_import: '转待入库',
  import: '入库',
  force_upload: '强制上传',
  delete_source: '删源',
  delete_hardlinks: '只删硬链接',
  delete_both: '删除硬链接和源文件',
};

async function runMediaAction(action) {
  if (!selectedItems.value.length || batchAction.value) return
  const label = mediaActionLabels[action] || action;
  const destructive = ['delete_source', 'delete_hardlinks', 'delete_both'].includes(action);
  if (action === 'force_upload') {
    if (!window.confirm(`对选中的 ${selectedItems.value.length} 项优先尝试秒传，无法秒传时继续真实上传，可能传输完整文件。\n\n确定执行“${label}”吗？`)) return
  }
  if (destructive) {
    const warning = action === 'delete_source'
      ? '将删除选中卡片持久化映射中的源文件，并移除插件记录；不会删除硬链接。'
      : action === 'delete_hardlinks'
        ? '只删除本插件实际创建的硬链接；库存已存在或非插件创建的目标会保留。项目将回退到识别列表。'
        : '将删除本插件实际创建的硬链接和映射中的源文件，并移除插件记录。此操作不可恢复。';
    if (!window.confirm(`${warning}\n\n确定对 ${selectedItems.value.length} 项执行“${label}”吗？`)) return
  }
  batchAction.value = action;
  errorMessage.value = '';
  successMessage.value = '';
  try {
    const payload = {
      action,
      media_ids: selectedItems.value.map(item => item.id),
    };
    if (destructive) payload.confirm = `CONFIRM_${action.toUpperCase()}`;
    const response = unwrap(
      await props.api.post('plugin/RssAllInOne/media/action', payload),
    );
    if (!response?.success && !response?.partial) {
      throw new Error(response?.message || `${label}失败`)
    }
    clearSelection();
    await loadActive();
    if (response.partial) {
      const failures = (response.results || [])
        .filter(item => !item.success)
        .slice(0, 3)
        .map(item => item.message)
        .join('；');
      errorMessage.value = `${response.message}${failures ? `：${failures}` : ''}`;
    } else {
      successMessage.value = response.message || `${label}完成`;
    }
  } catch (error) {
    errorMessage.value = error?.message || `${label}失败`;
  } finally {
    batchAction.value = '';
  }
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
  activeLoadId += 1;
  cardPage.value = 1;
  clearSelection();
  libraryMobileFiltersOpen.value = false;
  qbMobileFiltersOpen.value = false;
  rows.value = [];
  total.value = 0;
  loading.value = true;
  if (activeTab.value !== value) return
  await loadActive();
}, { flush: 'sync' });
watch(vtTab, () => {
  if (activeTab.value !== 'vt') return
  activeLoadId += 1;
  clearSelection();
  rows.value = [];
  total.value = 0;
  loading.value = true;
  loadActive();
}, { flush: 'sync' });
watch([mediaState, mediaType, mediaRssTaskIds], () => {
  clearSelection();
  if (activeTab.value === 'library') {
    cardPage.value = 1;
    rows.value = [];
    total.value = 0;
    loadActive();
  }
});
watch(mediaState, value => persistStoredView(
  'rssallinone.library-state',
  value,
  ['identified', 'unidentified', 'existing', 'pending', 'imported', 'rolled_back'],
));
watch([qbDownloader, qbView], () => {
  clearSelection();
  if (activeTab.value === 'qb') {
    cardPage.value = 1;
    rows.value = [];
    total.value = 0;
    loadActive();
  }
});
watch(qbView, value => persistStoredView(
  'rssallinone.qb-view',
  value,
  ['existing', 'pending'],
));
onMounted(async () => {
  await refreshMainPage();
  schedulePendingImportPoll();
});
onBeforeUnmount(() => {
  disposed = true;
  activeLoadId += 1;
  window.clearTimeout(qbPollTimer);
  window.clearTimeout(rssPollTimer);
  window.clearTimeout(pendingImportPollTimer);
  window.clearTimeout(analysisPollTimer);
});

return (_ctx, _cache) => {
  const _component_VIcon = _resolveComponent("VIcon");
  const _component_VSpacer = _resolveComponent("VSpacer");
  const _component_VChip = _resolveComponent("VChip");
  const _component_VBtn = _resolveComponent("VBtn");
  const _component_VTooltip = _resolveComponent("VTooltip");
  const _component_VToolbar = _resolveComponent("VToolbar");
  const _component_VTab = _resolveComponent("VTab");
  const _component_VTabs = _resolveComponent("VTabs");
  const _component_VSheet = _resolveComponent("VSheet");
  const _component_VTable = _resolveComponent("VTable");
  const _component_VSelect = _resolveComponent("VSelect");
  const _component_VBtnToggle = _resolveComponent("VBtnToggle");
  const _component_VEmptyState = _resolveComponent("VEmptyState");
  const _component_VProgressLinear = _resolveComponent("VProgressLinear");
  const _component_VTextField = _resolveComponent("VTextField");
  const _component_VAlert = _resolveComponent("VAlert");
  const _component_VDataTable = _resolveComponent("VDataTable");
  const _component_VCardTitle = _resolveComponent("VCardTitle");
  const _component_VDivider = _resolveComponent("VDivider");
  const _component_VCardText = _resolveComponent("VCardText");
  const _component_VCard = _resolveComponent("VCard");
  const _component_VDialog = _resolveComponent("VDialog");

  return (_openBlock(), _createElementBlock("div", _hoisted_1, [
    _createVNode(_component_VToolbar, {
      density: "comfortable",
      color: "surface",
      class: "topbar"
    }, {
      default: _withCtx(() => [
        _createVNode(_component_VIcon, {
          icon: "tabler:dragon",
          color: "primary",
          class: "ms-3 me-3"
        }),
        _createElementVNode("div", _hoisted_2, [
          _cache[26] || (_cache[26] = _createElementVNode("div", { class: "text-h6" }, "RSS一条龙", -1)),
          _createElementVNode("div", _hoisted_3, _toDisplayString(overview.value.plugin?.enabled ? '运行已启用' : '运行未启用'), 1)
        ]),
        _createVNode(_component_VSpacer),
        _createVNode(_component_VChip, {
          color: "info",
          variant: "tonal",
          size: "small",
          class: "me-2"
        }, {
          default: _withCtx(() => [
            _createTextVNode("v" + _toDisplayString(overview.value.plugin?.version || '0.4.0'), 1)
          ]),
          _: 1
        }),
        _createVNode(_component_VTooltip, { text: "刷新" }, {
          activator: _withCtx(({ props: tooltipProps }) => [
            _createVNode(_component_VBtn, _mergeProps(tooltipProps, {
              icon: "mdi-refresh",
              variant: "text",
              loading: loading.value,
              "aria-label": "刷新",
              onClick: refreshMainPage
            }), null, 16, ["loading"])
          ]),
          _: 1
        })
      ]),
      _: 1
    }),
    _createElementVNode("div", _hoisted_4, [
      _createVNode(_component_VTabs, {
        modelValue: activeTab.value,
        "onUpdate:modelValue": _cache[0] || (_cache[0] = $event => ((activeTab).value = $event)),
        color: "primary",
        density: "compact",
        "show-arrows": "",
        class: "main-tabs"
      }, {
        default: _withCtx(() => [
          (_openBlock(), _createElementBlock(_Fragment, null, _renderList(tabs, (tab) => {
            return _createVNode(_component_VTab, {
              key: tab.value,
              value: tab.value
            }, {
              default: _withCtx(() => [
                _createVNode(_component_VIcon, {
                  icon: tab.icon,
                  size: "18",
                  class: "me-2"
                }, null, 8, ["icon"]),
                _createTextVNode(" " + _toDisplayString(tab.title), 1)
              ]),
              _: 2
            }, 1032, ["value"])
          }), 64))
        ]),
        _: 1
      }, 8, ["modelValue"]),
      _createElementVNode("div", _hoisted_5, [
        _createElementVNode("div", _hoisted_6, [
          _createVNode(_component_VChip, {
            size: "small",
            color: pendingImportState.value === 'paused_risk' || pendingImportState.value === 'restore_failed' ? 'error' : pendingImportActive.value ? 'primary' : 'default',
            variant: "tonal"
          }, {
            default: _withCtx(() => [
              _createTextVNode(_toDisplayString(pendingImportStateText.value), 1)
            ]),
            _: 1
          }, 8, ["color"]),
          _createElementVNode("span", _hoisted_7, " 待入库 " + _toDisplayString(pendingImport.value.pending || 0) + " · 入库中 " + _toDisplayString(pendingImport.value.importing || 0) + " · CD2监控 " + _toDisplayString(pendingImport.value.active_watches || 0), 1)
        ]),
        (errorMessage.value)
          ? (_openBlock(), _createBlock(_component_VTooltip, {
              key: 0,
              text: errorMessage.value
            }, {
              activator: _withCtx(({ props: tooltipProps }) => [
                _createVNode(_component_VChip, _mergeProps(tooltipProps, {
                  color: "error",
                  variant: "tonal",
                  size: "small",
                  "prepend-icon": "mdi-alert-circle-outline",
                  closable: "",
                  class: "global-message-chip",
                  "onClick:close": _cache[1] || (_cache[1] = $event => (errorMessage.value = ''))
                }), {
                  default: _withCtx(() => [
                    _createTextVNode(_toDisplayString(errorMessage.value), 1)
                  ]),
                  _: 1
                }, 16)
              ]),
              _: 1
            }, 8, ["text"]))
          : _createCommentVNode("", true),
        (successMessage.value)
          ? (_openBlock(), _createBlock(_component_VTooltip, {
              key: 1,
              text: successMessage.value
            }, {
              activator: _withCtx(({ props: tooltipProps }) => [
                _createVNode(_component_VChip, _mergeProps(tooltipProps, {
                  color: "success",
                  variant: "tonal",
                  size: "small",
                  "prepend-icon": "mdi-check-circle-outline",
                  closable: "",
                  class: "global-message-chip",
                  "onClick:close": _cache[2] || (_cache[2] = $event => (successMessage.value = ''))
                }), {
                  default: _withCtx(() => [
                    _createTextVNode(_toDisplayString(successMessage.value), 1)
                  ]),
                  _: 1
                }, 16)
              ]),
              _: 1
            }, 8, ["text"]))
          : _createCommentVNode("", true)
      ]),
      _createElementVNode("div", _hoisted_8, [
        _createVNode(_component_VTooltip, {
          text: catchupState.value === null ? '读取追更状态' : `点击${catchupState.value ? '关闭' : '开启'}追更`
        }, {
          activator: _withCtx(({ props: tooltipProps }) => [
            _createVNode(_component_VBtn, _mergeProps(tooltipProps, {
              color: externalStateColor(catchupState.value),
              variant: "tonal",
              size: "small",
              loading: catchupBusy.value,
              onClick: _cache[3] || (_cache[3] = $event => (controlCatchup(false)))
            }), {
              default: _withCtx(() => [
                _createVNode(_component_VIcon, {
                  icon: "mdi-circle",
                  color: externalStateColor(catchupState.value),
                  size: "12",
                  class: "me-2"
                }, null, 8, ["color"]),
                _createTextVNode(" 追更：" + _toDisplayString(catchupState.value === null ? '检测' : (catchupState.value ? '开启' : '关闭')), 1)
              ]),
              _: 1
            }, 16, ["color", "loading"])
          ]),
          _: 1
        }, 8, ["text"]),
        _createVNode(_component_VTooltip, {
          text: scanState.value === null ? '读取 SA 扫库状态' : `点击${scanState.value ? '关闭' : '开启'} SA 扫库`
        }, {
          activator: _withCtx(({ props: tooltipProps }) => [
            _createVNode(_component_VBtn, _mergeProps(tooltipProps, {
              color: externalStateColor(scanState.value),
              variant: "tonal",
              size: "small",
              loading: scanBusy.value,
              onClick: _cache[4] || (_cache[4] = $event => (controlScan(false)))
            }), {
              default: _withCtx(() => [
                _createVNode(_component_VIcon, {
                  icon: "mdi-circle",
                  color: externalStateColor(scanState.value),
                  size: "12",
                  class: "me-2"
                }, null, 8, ["color"]),
                _createTextVNode(" 扫库：" + _toDisplayString(scanState.value === null ? '检测' : (scanState.value ? '开启' : '关闭')), 1)
              ]),
              _: 1
            }, 16, ["color", "loading"])
          ]),
          _: 1
        }, 8, ["text"])
      ])
    ]),
    _createElementVNode("main", _hoisted_9, [
      (activeTab.value === 'overview')
        ? (_openBlock(), _createElementBlock("section", _hoisted_10, [
            _createElementVNode("div", _hoisted_11, [
              _createVNode(_component_VSheet, {
                border: "",
                class: "metric-item"
              }, {
                default: _withCtx(() => [
                  _cache[27] || (_cache[27] = _createElementVNode("span", { class: "text-caption text-medium-emphasis" }, "媒体记录", -1)),
                  _createElementVNode("strong", null, _toDisplayString(overview.value.counts?.media || 0), 1)
                ]),
                _: 1
              }),
              _createVNode(_component_VSheet, {
                border: "",
                class: "metric-item"
              }, {
                default: _withCtx(() => [
                  _cache[28] || (_cache[28] = _createElementVNode("span", { class: "text-caption text-medium-emphasis" }, "qB 快照", -1)),
                  _createElementVNode("strong", null, _toDisplayString(overview.value.counts?.torrents || 0), 1)
                ]),
                _: 1
              }),
              _createVNode(_component_VSheet, {
                border: "",
                class: "metric-item"
              }, {
                default: _withCtx(() => [
                  _cache[29] || (_cache[29] = _createElementVNode("span", { class: "text-caption text-medium-emphasis" }, "RSS 历史", -1)),
                  _createElementVNode("strong", null, _toDisplayString(overview.value.counts?.rss_history || 0), 1)
                ]),
                _: 1
              }),
              _createVNode(_component_VSheet, {
                border: "",
                class: "metric-item"
              }, {
                default: _withCtx(() => [
                  _cache[30] || (_cache[30] = _createElementVNode("span", { class: "text-caption text-medium-emphasis" }, "后台任务", -1)),
                  _createElementVNode("strong", null, _toDisplayString(overview.value.counts?.background_tasks || 0), 1)
                ]),
                _: 1
              })
            ]),
            _createVNode(_component_VTable, {
              density: "compact",
              class: "capability-table"
            }, {
              default: _withCtx(() => [
                _cache[31] || (_cache[31] = _createElementVNode("thead", null, [
                  _createElementVNode("tr", null, [
                    _createElementVNode("th", null, "能力"),
                    _createElementVNode("th", null, "状态"),
                    _createElementVNode("th", null, "阶段")
                  ])
                ], -1)),
                _createElementVNode("tbody", null, [
                  (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(capabilityRows.value, (item) => {
                    return (_openBlock(), _createElementBlock("tr", {
                      key: item.key
                    }, [
                      _createElementVNode("td", null, _toDisplayString(item.name), 1),
                      _createElementVNode("td", null, [
                        _createVNode(_component_VChip, {
                          color: item.ready ? 'success' : 'warning',
                          size: "small",
                          variant: "tonal"
                        }, {
                          default: _withCtx(() => [
                            _createTextVNode(_toDisplayString(item.ready ? '就绪' : '待接入'), 1)
                          ]),
                          _: 2
                        }, 1032, ["color"])
                      ]),
                      _createElementVNode("td", null, _toDisplayString(item.phase), 1)
                    ]))
                  }), 128))
                ])
              ]),
              _: 1
            })
          ]))
        : (activeTab.value === 'library')
          ? (_openBlock(), _createElementBlock("section", _hoisted_12, [
              _createElementVNode("div", _hoisted_13, [
                _createElementVNode("div", {
                  class: _normalizeClass(["management-filter-row", { 'filters-expanded': libraryMobileFiltersOpen.value }])
                }, [
                  _createVNode(_component_VSelect, {
                    modelValue: mediaType.value,
                    "onUpdate:modelValue": _cache[5] || (_cache[5] = $event => ((mediaType).value = $event)),
                    items: [
                { title: '全部类型', value: '' },
                { title: '电影', value: 'movie' },
                { title: '电视剧', value: 'tv' },
              ],
                    label: "类型",
                    density: "compact",
                    "hide-details": "",
                    class: "filter-control media-type-filter mobile-filter-detail"
                  }, null, 8, ["modelValue"]),
                  _createVNode(_component_VBtnToggle, {
                    modelValue: mediaState.value,
                    "onUpdate:modelValue": _cache[6] || (_cache[6] = $event => ((mediaState).value = $event)),
                    mandatory: "",
                    divided: "",
                    density: "compact",
                    variant: "outlined",
                    color: "primary",
                    class: "state-filter-buttons",
                    "aria-label": "状态"
                  }, {
                    default: _withCtx(() => [
                      (_openBlock(), _createElementBlock(_Fragment, null, _renderList(mediaStateOptions, (option) => {
                        return _createVNode(_component_VBtn, {
                          key: option.value,
                          value: option.value
                        }, {
                          default: _withCtx(() => [
                            _createElementVNode("span", null, _toDisplayString(option.title), 1),
                            _createElementVNode("span", _hoisted_14, _toDisplayString(Number(mediaStateCounts.value[option.value] || 0)), 1)
                          ]),
                          _: 2
                        }, 1032, ["value"])
                      }), 64))
                    ]),
                    _: 1
                  }, 8, ["modelValue"]),
                  _createVNode(_component_VTooltip, {
                    text: libraryMobileFiltersOpen.value ? '收起筛选' : '展开筛选'
                  }, {
                    activator: _withCtx(({ props: tooltipProps }) => [
                      _createVNode(_component_VBtn, _mergeProps(tooltipProps, {
                        icon: libraryMobileFiltersOpen.value ? 'mdi-filter-minus-outline' : 'mdi-filter-outline',
                        size: "small",
                        variant: "tonal",
                        class: "mobile-filter-toggle",
                        "aria-label": libraryMobileFiltersOpen.value ? '收起筛选' : '展开筛选',
                        onClick: _cache[7] || (_cache[7] = $event => (libraryMobileFiltersOpen.value = !libraryMobileFiltersOpen.value))
                      }), null, 16, ["icon", "aria-label"])
                    ]),
                    _: 1
                  }, 8, ["text"]),
                  _createVNode(_component_VSelect, {
                    modelValue: mediaRssTaskIds.value,
                    "onUpdate:modelValue": _cache[8] || (_cache[8] = $event => ((mediaRssTaskIds).value = $event)),
                    items: rssTaskFilterOptions.value,
                    label: "RSS任务",
                    multiple: "",
                    clearable: "",
                    density: "compact",
                    "hide-details": "",
                    class: "rss-task-filter mobile-filter-detail"
                  }, {
                    selection: _withCtx(({ item, index }) => [
                      (index === 0)
                        ? (_openBlock(), _createElementBlock("span", {
                            key: 0,
                            class: "rss-task-filter-summary",
                            title: mediaRssTaskIds.value.length === 1 ? item.title : undefined
                          }, _toDisplayString(mediaRssTaskIds.value.length === 1 ? item.title : `已选 ${mediaRssTaskIds.value.length} 项`), 9, _hoisted_15))
                        : _createCommentVNode("", true)
                    ]),
                    _: 1
                  }, 8, ["modelValue", "items"]),
                  _createVNode(_component_VSpacer),
                  _createElementVNode("span", _hoisted_16, _toDisplayString(total.value) + " 项", 1),
                  _createElementVNode("div", _hoisted_17, [
                    (pendingImportState.value === 'waiting_scan_callback')
                      ? (_openBlock(), _createBlock(_component_VBtn, {
                          key: 0,
                          size: "small",
                          color: "warning",
                          variant: "tonal",
                          "prepend-icon": "mdi-stop-circle-outline",
                          loading: pendingImportEndingWait.value,
                          disabled: pendingImportEndingWait.value,
                          class: "desktop-action-button",
                          onClick: cancelPendingImportWait
                        }, {
                          default: _withCtx(() => [...(_cache[32] || (_cache[32] = [
                            _createTextVNode("结束等待", -1)
                          ]))]),
                          _: 1
                        }, 8, ["loading", "disabled"]))
                      : _createCommentVNode("", true),
                    (pendingImportState.value === 'waiting_scan_callback')
                      ? (_openBlock(), _createBlock(_component_VTooltip, {
                          key: 1,
                          text: "结束等待"
                        }, {
                          activator: _withCtx(({ props: tooltipProps }) => [
                            _createVNode(_component_VBtn, _mergeProps(tooltipProps, {
                              icon: "mdi-stop-circle-outline",
                              size: "small",
                              color: "warning",
                              variant: "tonal",
                              class: "mobile-action-button",
                              loading: pendingImportEndingWait.value,
                              disabled: pendingImportEndingWait.value,
                              "aria-label": "结束等待",
                              onClick: cancelPendingImportWait
                            }), null, 16, ["loading", "disabled"])
                          ]),
                          _: 1
                        }))
                      : _createCommentVNode("", true),
                    _createVNode(_component_VBtn, {
                      size: "small",
                      color: "primary",
                      variant: "tonal",
                      "prepend-icon": "mdi-play",
                      loading: pendingImportStarting.value,
                      disabled: pendingImportActive.value || pendingImportStarting.value || Number(pendingImport.value.pending || 0) <= 0,
                      class: "desktop-action-button",
                      onClick: runPendingImport
                    }, {
                      default: _withCtx(() => [...(_cache[33] || (_cache[33] = [
                        _createTextVNode("立即处理", -1)
                      ]))]),
                      _: 1
                    }, 8, ["loading", "disabled"]),
                    _createVNode(_component_VTooltip, { text: "立即处理" }, {
                      activator: _withCtx(({ props: tooltipProps }) => [
                        _createVNode(_component_VBtn, _mergeProps(tooltipProps, {
                          icon: "mdi-play",
                          size: "small",
                          color: "primary",
                          variant: "tonal",
                          class: "mobile-action-button",
                          loading: pendingImportStarting.value,
                          disabled: pendingImportActive.value || pendingImportStarting.value || Number(pendingImport.value.pending || 0) <= 0,
                          "aria-label": "立即处理",
                          onClick: runPendingImport
                        }), null, 16, ["loading", "disabled"])
                      ]),
                      _: 1
                    }),
                    _createVNode(_component_VTooltip, { text: "刷新队列状态" }, {
                      activator: _withCtx(({ props: tooltipProps }) => [
                        _createVNode(_component_VBtn, _mergeProps(tooltipProps, {
                          icon: "mdi-refresh",
                          size: "small",
                          variant: "text",
                          "aria-label": "刷新队列状态",
                          onClick: _cache[9] || (_cache[9] = $event => (loadPendingImportStatus({ reloadCards: true })))
                        }), null, 16)
                      ]),
                      _: 1
                    })
                  ])
                ], 2),
                (rows.value.length)
                  ? (_openBlock(), _createElementBlock("div", {
                      key: 0,
                      class: _normalizeClass(["selection-bar management-selection-row", { 'has-selection': selectedKeys.value.length > 0, 'has-pagination': total.value > cardPageSize }])
                    }, [
                      _createElementVNode("span", null, "已选 " + _toDisplayString(selectedKeys.value.length) + " 项", 1),
                      _createVNode(_component_VBtn, {
                        size: "small",
                        variant: "text",
                        onClick: selectAllVisible
                      }, {
                        default: _withCtx(() => [...(_cache[34] || (_cache[34] = [
                          _createTextVNode("全选本页", -1)
                        ]))]),
                        _: 1
                      }),
                      _createVNode(_component_VBtn, {
                        size: "small",
                        variant: "text",
                        disabled: !selectedKeys.value.length,
                        onClick: _cache[10] || (_cache[10] = $event => (selectedKeys.value = []))
                      }, {
                        default: _withCtx(() => [...(_cache[35] || (_cache[35] = [
                          _createTextVNode("取消选择", -1)
                        ]))]),
                        _: 1
                      }, 8, ["disabled"]),
                      _createVNode(_component_VSpacer),
                      (!selectionAllImported.value)
                        ? (_openBlock(), _createElementBlock("div", _hoisted_18, [
                            _createVNode(_component_VBtn, {
                              size: "small",
                              variant: "tonal",
                              color: "purple",
                              "prepend-icon": "mdi-tray-arrow-down",
                              disabled: !selectionCanQueue.value || Boolean(batchAction.value),
                              loading: batchAction.value === 'queue_import',
                              onClick: _cache[11] || (_cache[11] = $event => (runMediaAction('queue_import')))
                            }, {
                              default: _withCtx(() => [...(_cache[36] || (_cache[36] = [
                                _createTextVNode("转待入库", -1)
                              ]))]),
                              _: 1
                            }, 8, ["disabled", "loading"]),
                            _createVNode(_component_VBtn, {
                              size: "small",
                              variant: "tonal",
                              color: "primary",
                              "prepend-icon": "mdi-link-variant-plus",
                              disabled: !selectionCanImport.value || Boolean(batchAction.value),
                              loading: batchAction.value === 'import',
                              onClick: _cache[12] || (_cache[12] = $event => (runMediaAction('import')))
                            }, {
                              default: _withCtx(() => [...(_cache[37] || (_cache[37] = [
                                _createTextVNode("入库", -1)
                              ]))]),
                              _: 1
                            }, 8, ["disabled", "loading"]),
                            _createVNode(_component_VBtn, {
                              size: "small",
                              variant: "tonal",
                              color: "warning",
                              "prepend-icon": "mdi-cloud-upload-outline",
                              disabled: !selectionCanImport.value || Boolean(batchAction.value),
                              loading: batchAction.value === 'force_upload',
                              onClick: _cache[13] || (_cache[13] = $event => (runMediaAction('force_upload')))
                            }, {
                              default: _withCtx(() => [...(_cache[38] || (_cache[38] = [
                                _createTextVNode("强制上传", -1)
                              ]))]),
                              _: 1
                            }, 8, ["disabled", "loading"]),
                            _createVNode(_component_VBtn, {
                              size: "small",
                              variant: "tonal",
                              color: "error",
                              "prepend-icon": "mdi-delete-alert-outline",
                              disabled: !selectionCanDeleteSource.value || Boolean(batchAction.value),
                              loading: batchAction.value === 'delete_source',
                              onClick: _cache[14] || (_cache[14] = $event => (runMediaAction('delete_source')))
                            }, {
                              default: _withCtx(() => [...(_cache[39] || (_cache[39] = [
                                _createTextVNode("删源", -1)
                              ]))]),
                              _: 1
                            }, 8, ["disabled", "loading"])
                          ]))
                        : (_openBlock(), _createElementBlock("div", _hoisted_19, [
                            _createVNode(_component_VBtn, {
                              size: "small",
                              variant: "tonal",
                              color: "info",
                              "prepend-icon": "mdi-database-refresh-outline",
                              disabled: Boolean(batchAction.value),
                              loading: batchAction.value === 'refresh_inventory',
                              onClick: refreshSelectedInventory
                            }, {
                              default: _withCtx(() => [...(_cache[40] || (_cache[40] = [
                                _createTextVNode("对比库存", -1)
                              ]))]),
                              _: 1
                            }, 8, ["disabled", "loading"]),
                            _createVNode(_component_VBtn, {
                              size: "small",
                              variant: "tonal",
                              color: "warning",
                              "prepend-icon": "mdi-link-variant-off",
                              disabled: Boolean(batchAction.value),
                              loading: batchAction.value === 'delete_hardlinks',
                              onClick: _cache[15] || (_cache[15] = $event => (runMediaAction('delete_hardlinks')))
                            }, {
                              default: _withCtx(() => [...(_cache[41] || (_cache[41] = [
                                _createTextVNode("只删硬链接", -1)
                              ]))]),
                              _: 1
                            }, 8, ["disabled", "loading"]),
                            _createVNode(_component_VBtn, {
                              size: "small",
                              variant: "tonal",
                              color: "error",
                              "prepend-icon": "mdi-delete-forever-outline",
                              disabled: Boolean(batchAction.value),
                              loading: batchAction.value === 'delete_both',
                              onClick: _cache[16] || (_cache[16] = $event => (runMediaAction('delete_both')))
                            }, {
                              default: _withCtx(() => [...(_cache[42] || (_cache[42] = [
                                _createTextVNode("删除硬链接和源文件", -1)
                              ]))]),
                              _: 1
                            }, 8, ["disabled", "loading"])
                          ])),
                      (total.value > cardPageSize)
                        ? (_openBlock(), _createBlock(CardPagination, {
                            key: 2,
                            class: "toolbar-pagination",
                            page: cardPage.value,
                            "page-size": cardPageSize,
                            total: total.value,
                            disabled: loading.value || Boolean(batchAction.value) || Boolean(itemBusyKey.value),
                            onChange: changeCardPage
                          }, null, 8, ["page", "total", "disabled"]))
                        : _createCommentVNode("", true)
                    ], 2))
                  : _createCommentVNode("", true)
              ]),
              (rows.value.length)
                ? (_openBlock(), _createElementBlock("div", _hoisted_20, [
                    (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(rows.value, (item) => {
                      return (_openBlock(), _createBlock(MediaPosterCard, {
                        key: itemKey(item),
                        item: item,
                        mode: item.state === 'imported' ? 'imported' : 'pending',
                        selected: selectedKeys.value.includes(itemKey(item)),
                        busy: itemBusyKey.value === itemKey(item),
                        "analysis-task": analysisTask.value,
                        onAnalyze: runAnalysis,
                        onToggle: toggleSelected,
                        onRefresh: refreshItem,
                        onEdit: openIdentify,
                        onDelete: deleteMediaRecord,
                        onMarkUnidentified: markUnidentified
                      }, null, 8, ["item", "mode", "selected", "busy", "analysis-task"]))
                    }), 128))
                  ]))
                : (!loading.value)
                  ? (_openBlock(), _createBlock(_component_VEmptyState, {
                      key: 1,
                      icon: "mdi-movie-open-outline",
                      title: "暂无媒体记录"
                    }))
                  : _createCommentVNode("", true),
              (loading.value)
                ? (_openBlock(), _createBlock(_component_VProgressLinear, {
                    key: 2,
                    indeterminate: "",
                    color: "primary"
                  }))
                : _createCommentVNode("", true),
              (total.value > cardPageSize)
                ? (_openBlock(), _createBlock(CardPagination, {
                    key: 3,
                    page: cardPage.value,
                    "page-size": cardPageSize,
                    total: total.value,
                    disabled: loading.value || Boolean(batchAction.value) || Boolean(itemBusyKey.value),
                    onChange: changeCardPage
                  }, null, 8, ["page", "total", "disabled"]))
                : _createCommentVNode("", true)
            ]))
          : (activeTab.value === 'qb')
            ? (_openBlock(), _createElementBlock("section", _hoisted_21, [
                _createElementVNode("div", _hoisted_22, [
                  _createElementVNode("div", {
                    class: _normalizeClass(["management-filter-row", { 'filters-expanded': qbMobileFiltersOpen.value }])
                  }, [
                    _createVNode(_component_VSelect, {
                      modelValue: qbDownloader.value,
                      "onUpdate:modelValue": _cache[17] || (_cache[17] = $event => ((qbDownloader).value = $event)),
                      items: [{ title: '全部节点', value: '' }, ...qbDownloaders.value],
                      label: "QB 节点",
                      density: "compact",
                      "hide-details": "",
                      class: "filter-control mobile-filter-detail"
                    }, null, 8, ["modelValue", "items"]),
                    _createVNode(_component_VBtnToggle, {
                      modelValue: qbView.value,
                      "onUpdate:modelValue": _cache[18] || (_cache[18] = $event => ((qbView).value = $event)),
                      mandatory: "",
                      divided: "",
                      density: "compact",
                      variant: "outlined",
                      color: "primary",
                      class: "state-filter-buttons"
                    }, {
                      default: _withCtx(() => [
                        _createVNode(_component_VBtn, { value: "existing" }, {
                          default: _withCtx(() => [
                            _cache[43] || (_cache[43] = _createElementVNode("span", null, "已存在", -1)),
                            _createElementVNode("span", _hoisted_23, _toDisplayString(Number(qbViewCounts.value.existing || 0)), 1)
                          ]),
                          _: 1
                        }),
                        _createVNode(_component_VBtn, { value: "pending" }, {
                          default: _withCtx(() => [
                            _cache[44] || (_cache[44] = _createElementVNode("span", null, "待下载", -1)),
                            _createElementVNode("span", _hoisted_24, _toDisplayString(Number(qbViewCounts.value.pending || 0)), 1)
                          ]),
                          _: 1
                        })
                      ]),
                      _: 1
                    }, 8, ["modelValue"]),
                    _createVNode(_component_VTooltip, {
                      text: qbMobileFiltersOpen.value ? '收起筛选' : '展开筛选'
                    }, {
                      activator: _withCtx(({ props: tooltipProps }) => [
                        _createVNode(_component_VBtn, _mergeProps(tooltipProps, {
                          icon: qbMobileFiltersOpen.value ? 'mdi-filter-minus-outline' : 'mdi-filter-outline',
                          size: "small",
                          variant: "tonal",
                          class: "mobile-filter-toggle",
                          "aria-label": qbMobileFiltersOpen.value ? '收起筛选' : '展开筛选',
                          onClick: _cache[19] || (_cache[19] = $event => (qbMobileFiltersOpen.value = !qbMobileFiltersOpen.value))
                        }), null, 16, ["icon", "aria-label"])
                      ]),
                      _: 1
                    }, 8, ["text"]),
                    _createVNode(_component_VTextField, {
                      modelValue: qbKeyword.value,
                      "onUpdate:modelValue": _cache[20] || (_cache[20] = $event => ((qbKeyword).value = $event)),
                      label: "搜索名称或 Hash",
                      "prepend-inner-icon": "mdi-magnify",
                      density: "compact",
                      "hide-details": "",
                      clearable: "",
                      class: "qb-search mobile-filter-detail",
                      onKeyup: _withKeys(reloadForFilter, ["enter"]),
                      "onClick:clear": reloadForFilter
                    }, null, 8, ["modelValue"]),
                    _createVNode(_component_VSpacer),
                    _createElementVNode("span", _hoisted_25, _toDisplayString(total.value) + " 项", 1),
                    (qbView.value === 'pending')
                      ? (_openBlock(), _createBlock(_component_VTooltip, {
                          key: 0,
                          text: "核对当前筛选范围内所有待下载卡片，仅清理 qB 中已不存在的任务卡片"
                        }, {
                          activator: _withCtx(({ props: tooltipProps }) => [
                            _createVNode(_component_VBtn, _mergeProps(tooltipProps, {
                              icon: "mdi-list-status",
                              size: "small",
                              variant: "tonal",
                              loading: qbPresenceChecking.value,
                              disabled: qbPresenceChecking.value || qbRefreshing.value || Boolean(batchAction.value) || loading.value,
                              "aria-label": "核对任务",
                              onClick: checkQbPresence
                            }), null, 16, ["loading", "disabled"])
                          ]),
                          _: 1
                        }))
                      : _createCommentVNode("", true),
                    _createVNode(_component_VBtn, {
                      color: "primary",
                      variant: "tonal",
                      "prepend-icon": "mdi-refresh",
                      loading: qbRefreshing.value,
                      disabled: qbRefreshing.value || qbPresenceChecking.value || !overview.value.plugin?.enabled,
                      class: "desktop-action-button",
                      onClick: refreshQb
                    }, {
                      default: _withCtx(() => [...(_cache[45] || (_cache[45] = [
                        _createTextVNode(" 刷新识别 ", -1)
                      ]))]),
                      _: 1
                    }, 8, ["loading", "disabled"]),
                    _createVNode(_component_VTooltip, { text: "刷新识别" }, {
                      activator: _withCtx(({ props: tooltipProps }) => [
                        _createVNode(_component_VBtn, _mergeProps(tooltipProps, {
                          icon: "mdi-refresh",
                          size: "small",
                          color: "primary",
                          variant: "tonal",
                          class: "mobile-action-button",
                          loading: qbRefreshing.value,
                          disabled: qbRefreshing.value || qbPresenceChecking.value || !overview.value.plugin?.enabled,
                          "aria-label": "刷新识别",
                          onClick: refreshQb
                        }), null, 16, ["loading", "disabled"])
                      ]),
                      _: 1
                    })
                  ], 2),
                  (qbTask.value)
                    ? (_openBlock(), _createBlock(_component_VAlert, {
                        key: 0,
                        type: qbTask.value.state === 'failed' ? 'error' : 'info',
                        variant: "tonal",
                        density: "compact",
                        class: _normalizeClass(["qb-task-status", { 'qb-task-status-idle': !qbRefreshing.value && qbTask.value.state !== 'failed' }])
                      }, {
                        default: _withCtx(() => [
                          _createElementVNode("div", _hoisted_26, [
                            _createElementVNode("span", null, _toDisplayString(qbRefreshing.value ? '正在读取 QB、识别并核对本地库存' : `任务状态：${qbTask.value.state}`), 1),
                            _createElementVNode("span", null, _toDisplayString(qbTask.value.processed || 0) + "/" + _toDisplayString(qbTask.value.total || 0), 1)
                          ]),
                          (qbRefreshing.value)
                            ? (_openBlock(), _createBlock(_component_VProgressLinear, {
                                key: 0,
                                "model-value": qbProgress.value,
                                height: "4",
                                class: "mt-2"
                              }, null, 8, ["model-value"]))
                            : _createCommentVNode("", true),
                          (qbTask.value.current_item)
                            ? (_openBlock(), _createElementBlock("div", _hoisted_27, _toDisplayString(qbTask.value.current_item), 1))
                            : _createCommentVNode("", true)
                        ]),
                        _: 1
                      }, 8, ["type", "class"]))
                    : _createCommentVNode("", true),
                  (rows.value.length)
                    ? (_openBlock(), _createElementBlock("div", {
                        key: 1,
                        class: _normalizeClass(["selection-bar management-selection-row", { 'has-selection': selectedKeys.value.length > 0, 'has-pagination': total.value > cardPageSize }])
                      }, [
                        _createElementVNode("span", null, "已选 " + _toDisplayString(selectedKeys.value.length) + " 项", 1),
                        _createVNode(_component_VBtn, {
                          size: "small",
                          variant: "text",
                          onClick: selectAllVisible
                        }, {
                          default: _withCtx(() => [...(_cache[46] || (_cache[46] = [
                            _createTextVNode("全选本页", -1)
                          ]))]),
                          _: 1
                        }),
                        _createVNode(_component_VBtn, {
                          size: "small",
                          variant: "text",
                          disabled: !selectedKeys.value.length,
                          onClick: _cache[21] || (_cache[21] = $event => (selectedKeys.value = []))
                        }, {
                          default: _withCtx(() => [...(_cache[47] || (_cache[47] = [
                            _createTextVNode("取消选择", -1)
                          ]))]),
                          _: 1
                        }, 8, ["disabled"]),
                        _createVNode(_component_VSpacer),
                        _createElementVNode("div", _hoisted_28, [
                          _createVNode(_component_VTooltip, { text: "只删除选中的 qB 任务，保留已下载文件" }, {
                            activator: _withCtx(({ props: tooltipProps }) => [
                              _createVNode(_component_VBtn, _mergeProps(tooltipProps, {
                                size: "small",
                                color: "error",
                                variant: "tonal",
                                "prepend-icon": "mdi-delete-outline",
                                loading: batchAction.value === 'delete_qb_task',
                                disabled: !selectedItems.value.length || Boolean(batchAction.value) || qbRefreshing.value || qbPresenceChecking.value,
                                onClick: deleteSelectedQbTasks
                              }), {
                                default: _withCtx(() => [...(_cache[48] || (_cache[48] = [
                                  _createTextVNode("删除任务", -1)
                                ]))]),
                                _: 1
                              }, 16, ["loading", "disabled"])
                            ]),
                            _: 1
                          })
                        ]),
                        (total.value > cardPageSize)
                          ? (_openBlock(), _createBlock(CardPagination, {
                              key: 0,
                              class: "toolbar-pagination",
                              page: cardPage.value,
                              "page-size": cardPageSize,
                              total: total.value,
                              disabled: loading.value || Boolean(batchAction.value) || Boolean(itemBusyKey.value),
                              onChange: changeCardPage
                            }, null, 8, ["page", "total", "disabled"]))
                          : _createCommentVNode("", true)
                      ], 2))
                    : _createCommentVNode("", true)
                ]),
                (rows.value.length)
                  ? (_openBlock(), _createElementBlock("div", _hoisted_29, [
                      (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(rows.value, (item) => {
                        return (_openBlock(), _createBlock(MediaPosterCard, {
                          key: itemKey(item),
                          item: item,
                          mode: "qb",
                          selected: selectedKeys.value.includes(itemKey(item)),
                          busy: itemBusyKey.value === itemKey(item),
                          "analysis-task": analysisTask.value,
                          onAnalyze: runAnalysis,
                          onToggle: toggleSelected,
                          onRefresh: refreshItem,
                          onEdit: openIdentify,
                          onMarkUnidentified: markUnidentified
                        }, null, 8, ["item", "selected", "busy", "analysis-task"]))
                      }), 128))
                    ]))
                  : (!loading.value)
                    ? (_openBlock(), _createBlock(_component_VEmptyState, {
                        key: 1,
                        icon: "mdi-download-box-outline",
                        title: "暂无 qB 任务"
                      }))
                    : _createCommentVNode("", true),
                (loading.value)
                  ? (_openBlock(), _createBlock(_component_VProgressLinear, {
                      key: 2,
                      indeterminate: "",
                      color: "primary"
                    }))
                  : _createCommentVNode("", true),
                (total.value > cardPageSize)
                  ? (_openBlock(), _createBlock(CardPagination, {
                      key: 3,
                      page: cardPage.value,
                      "page-size": cardPageSize,
                      total: total.value,
                      disabled: loading.value || Boolean(batchAction.value) || Boolean(itemBusyKey.value),
                      onChange: changeCardPage
                    }, null, 8, ["page", "total", "disabled"]))
                  : _createCommentVNode("", true)
              ]))
            : (activeTab.value === 'files')
              ? (_openBlock(), _createElementBlock("section", _hoisted_30, [
                  _createVNode(FileManagerBrowser, { api: __props.api }, null, 8, ["api"])
                ]))
              : (activeTab.value === 'vt')
                ? (_openBlock(), _createElementBlock("section", _hoisted_31, [
                    _createVNode(_component_VTabs, {
                      modelValue: vtTab.value,
                      "onUpdate:modelValue": _cache[22] || (_cache[22] = $event => ((vtTab).value = $event)),
                      density: "compact",
                      color: "primary",
                      class: "sub-tabs"
                    }, {
                      default: _withCtx(() => [
                        _createVNode(_component_VTab, { value: "rss_tasks" }, {
                          default: _withCtx(() => [...(_cache[49] || (_cache[49] = [
                            _createTextVNode("RSS任务", -1)
                          ]))]),
                          _: 1
                        }),
                        _createVNode(_component_VTab, { value: "rss_history" }, {
                          default: _withCtx(() => [...(_cache[50] || (_cache[50] = [
                            _createTextVNode("RSS历史", -1)
                          ]))]),
                          _: 1
                        }),
                        _createVNode(_component_VTab, { value: "sites" }, {
                          default: _withCtx(() => [...(_cache[51] || (_cache[51] = [
                            _createTextVNode("站点访问身份", -1)
                          ]))]),
                          _: 1
                        })
                      ]),
                      _: 1
                    }, 8, ["modelValue"]),
                    (vtTab.value === 'rss_tasks')
                      ? (_openBlock(), _createBlock(RssTaskEditor, {
                          key: 0,
                          items: rssTasks.value,
                          downloaders: allQbDownloaders.value,
                          sites: siteIdentities.value,
                          loading: loading.value,
                          "testing-task-id": rssTestingTaskId.value,
                          "running-task-id": rssRunningTaskId.value,
                          "running-mode": manualRunningMode.value,
                          "stopping-task-id": manualStoppingTaskId.value,
                          "rss-enabled": rssEnabled.value,
                          controlling: rssControlLoading.value,
                          onSave: saveRssTasks,
                          onReload: loadActive,
                          onTest: testRssTask,
                          onRun: runRssTask,
                          onStop: stopManualTask,
                          onClearManual: clearManualTask,
                          onRepairManualMandarin: repairManualMandarin,
                          onControl: controlRss
                        }, null, 8, ["items", "downloaders", "sites", "loading", "testing-task-id", "running-task-id", "running-mode", "stopping-task-id", "rss-enabled", "controlling"]))
                      : (vtTab.value === 'rss_history')
                        ? (_openBlock(), _createBlock(_component_VDataTable, {
                            key: 1,
                            headers: rssHistoryHeaders,
                            items: rows.value,
                            loading: loading.value,
                            density: "compact",
                            "item-value": "id",
                            "items-per-page": -1,
                            "hide-default-footer": "",
                            class: "data-table",
                            "no-data-text": "暂无 RSS 历史"
                          }, {
                            "item.updated_at": _withCtx(({ item }) => [
                              _createTextVNode(_toDisplayString(formatBeijingTime(item.updated_at)), 1)
                            ]),
                            _: 1
                          }, 8, ["items", "loading"]))
                        : (_openBlock(), _createBlock(_component_VDataTable, {
                            key: 2,
                            headers: siteHeaders,
                            items: siteIdentities.value,
                            loading: loading.value,
                            density: "compact",
                            "item-value": "id",
                            "items-per-page": -1,
                            "hide-default-footer": "",
                            class: "data-table",
                            "no-data-text": "暂无可用站点身份"
                          }, {
                            "item.enabled": _withCtx(({ item }) => [
                              _createVNode(_component_VChip, {
                                color: item.enabled ? 'success' : 'default',
                                size: "small",
                                variant: "tonal"
                              }, {
                                default: _withCtx(() => [
                                  _createTextVNode(_toDisplayString(item.enabled ? '已启用' : '未启用'), 1)
                                ]),
                                _: 2
                              }, 1032, ["color"])
                            ]),
                            "item.ready": _withCtx(({ item }) => [
                              _createVNode(_component_VChip, {
                                color: item.ready ? 'success' : 'warning',
                                size: "small",
                                variant: "tonal"
                              }, {
                                default: _withCtx(() => [
                                  _createTextVNode(_toDisplayString(item.ready ? '可用' : '未就绪'), 1)
                                ]),
                                _: 2
                              }, 1032, ["color"])
                            ]),
                            _: 1
                          }, 8, ["items", "loading"]))
                  ]))
                : (activeTab.value === 'tasks')
                  ? (_openBlock(), _createElementBlock("section", _hoisted_32, [
                      _createElementVNode("div", _hoisted_33, [
                        _createElementVNode("div", _hoisted_34, _toDisplayString(total.value) + " 个失败任务", 1),
                        _createVNode(_component_VBtn, {
                          size: "small",
                          variant: "tonal",
                          color: "error",
                          "prepend-icon": "mdi-delete-sweep-outline",
                          loading: clearingTasks.value,
                          disabled: loading.value || total.value === 0,
                          onClick: clearBackgroundTasks
                        }, {
                          default: _withCtx(() => [...(_cache[52] || (_cache[52] = [
                            _createTextVNode(" 清除失败任务 ", -1)
                          ]))]),
                          _: 1
                        }, 8, ["loading", "disabled"])
                      ]),
                      _createVNode(_component_VDataTable, {
                        headers: taskHeaders,
                        items: rows.value,
                        loading: loading.value,
                        density: "compact",
                        "item-value": "id",
                        "items-per-page": -1,
                        "hide-default-footer": "",
                        class: "data-table",
                        "no-data-text": "暂无失败任务"
                      }, {
                        "item.state_text": _withCtx(({ item }) => [
                          _createVNode(_component_VChip, {
                            color: taskStateColor(item.state_text === '部分失败' ? 'partial' : item.state),
                            size: "small",
                            variant: "tonal"
                          }, {
                            default: _withCtx(() => [
                              _createTextVNode(_toDisplayString(item.state_text), 1)
                            ]),
                            _: 2
                          }, 1032, ["color"])
                        ]),
                        "item.updated_at": _withCtx(({ item }) => [
                          _createTextVNode(_toDisplayString(formatBeijingTime(item.updated_at)), 1)
                        ]),
                        _: 1
                      }, 8, ["items", "loading"])
                    ]))
                  : _createCommentVNode("", true)
    ]),
    _createVNode(ManualIdentifyDialog, {
      modelValue: identifyDialog.value,
      "onUpdate:modelValue": _cache[23] || (_cache[23] = $event => ((identifyDialog).value = $event)),
      item: identifyItem.value,
      categories: categoryOptions.value,
      loading: Boolean(itemBusyKey.value),
      onSave: saveManualIdentify
    }, null, 8, ["modelValue", "item", "categories", "loading"]),
    _createVNode(_component_VDialog, {
      modelValue: rssTestDialog.value,
      "onUpdate:modelValue": _cache[25] || (_cache[25] = $event => ((rssTestDialog).value = $event)),
      "max-width": "1280"
    }, {
      default: _withCtx(() => [
        _createVNode(_component_VCard, null, {
          default: _withCtx(() => [
            _createVNode(_component_VCardTitle, { class: "rss-test-title" }, {
              default: _withCtx(() => [
                _createVNode(_component_VIcon, {
                  icon: "mdi-rss",
                  color: "primary"
                }),
                _createElementVNode("span", null, _toDisplayString(rssTestResult.value?.task?.name || 'RSS 测试结果'), 1),
                _createVNode(_component_VSpacer),
                _createVNode(_component_VBtn, {
                  icon: "mdi-close",
                  variant: "text",
                  "aria-label": "关闭",
                  onClick: _cache[24] || (_cache[24] = $event => (rssTestDialog.value = false))
                })
              ]),
              _: 1
            }),
            _createVNode(_component_VDivider),
            (rssTestResult.value)
              ? (_openBlock(), _createBlock(_component_VCardText, {
                  key: 0,
                  class: "rss-test-content"
                }, {
                  default: _withCtx(() => [
                    _createElementVNode("div", _hoisted_35, [
                      _createVNode(_component_VChip, {
                        size: "small",
                        variant: "tonal"
                      }, {
                        default: _withCtx(() => [
                          _createTextVNode(_toDisplayString(rssTestResult.value.feed?.type?.toUpperCase() || 'RSS'), 1)
                        ]),
                        _: 1
                      }),
                      _createVNode(_component_VChip, {
                        size: "small",
                        variant: "tonal"
                      }, {
                        default: _withCtx(() => [
                          _createTextVNode(" 共 " + _toDisplayString(rssTestResult.value.counts?.total || 0) + " 条 ", 1)
                        ]),
                        _: 1
                      }),
                      _createVNode(_component_VChip, {
                        size: "small",
                        color: "success",
                        variant: "tonal"
                      }, {
                        default: _withCtx(() => [
                          _createTextVNode(" 可处理 " + _toDisplayString(rssTestResult.value.counts?.ready || 0), 1)
                        ]),
                        _: 1
                      }),
                      _createVNode(_component_VChip, {
                        size: "small",
                        variant: "tonal"
                      }, {
                        default: _withCtx(() => [
                          _createTextVNode(" 已过滤 " + _toDisplayString(rssTestResult.value.counts?.filtered || 0), 1)
                        ]),
                        _: 1
                      }),
                      _createVNode(_component_VChip, {
                        size: "small",
                        color: "warning",
                        variant: "tonal"
                      }, {
                        default: _withCtx(() => [
                          _createTextVNode(" 缺少种子链接 " + _toDisplayString(rssTestResult.value.counts?.missing_enclosure || 0), 1)
                        ]),
                        _: 1
                      }),
                      _createVNode(_component_VChip, {
                        size: "small",
                        color: "info",
                        variant: "tonal"
                      }, {
                        default: _withCtx(() => [
                          _createTextVNode(" 重复 " + _toDisplayString(rssTestResult.value.counts?.duplicate || 0), 1)
                        ]),
                        _: 1
                      }),
                      (rssTestResult.value.truncated)
                        ? (_openBlock(), _createBlock(_component_VChip, {
                            key: 0,
                            size: "small",
                            color: "warning",
                            variant: "tonal"
                          }, {
                            default: _withCtx(() => [
                              _createTextVNode(" 仅显示前 " + _toDisplayString(rssTestResult.value.items?.length || 0) + " 条 ", 1)
                            ]),
                            _: 1
                          }))
                        : _createCommentVNode("", true)
                    ]),
                    (rssTestResult.value.feed?.title)
                      ? (_openBlock(), _createElementBlock("div", _hoisted_36, _toDisplayString(rssTestResult.value.feed.title), 1))
                      : _createCommentVNode("", true),
                    _createElementVNode("code", _hoisted_37, _toDisplayString(rssTestResult.value.feed?.final_url_masked), 1),
                    _createVNode(_component_VDataTable, {
                      headers: rssTestHeaders,
                      items: rssTestResult.value.items || [],
                      density: "compact",
                      "item-value": "row_key",
                      "items-per-page": -1,
                      "hide-default-footer": "",
                      class: "data-table rss-test-table",
                      "no-data-text": "RSS 中没有可解析条目"
                    }, {
                      "item.status": _withCtx(({ item }) => [
                        _createVNode(_component_VChip, {
                          color: rssTestColor(item.status),
                          size: "small",
                          variant: "tonal"
                        }, {
                          default: _withCtx(() => [
                            _createTextVNode(_toDisplayString(rssTestLabels[item.status] || item.status), 1)
                          ]),
                          _: 2
                        }, 1032, ["color"])
                      ]),
                      "item.enclosure_url_masked": _withCtx(({ item }) => [
                        _createElementVNode("code", _hoisted_38, _toDisplayString(item.enclosure_url_masked || '-'), 1)
                      ]),
                      "item.detail_url_masked": _withCtx(({ item }) => [
                        _createElementVNode("code", _hoisted_39, _toDisplayString(item.detail_url_masked || '-'), 1)
                      ]),
                      _: 1
                    }, 8, ["items"])
                  ]),
                  _: 1
                }))
              : _createCommentVNode("", true)
          ]),
          _: 1
        })
      ]),
      _: 1
    }, 8, ["modelValue"])
  ]))
}
}

};
const AppPage = /*#__PURE__*/_export_sfc(_sfc_main, [['__scopeId',"data-v-f4765c3a"]]);

export { AppPage as default };
