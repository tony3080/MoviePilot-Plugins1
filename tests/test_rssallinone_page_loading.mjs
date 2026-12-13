import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { setImmediate } from 'node:timers/promises'
import test from 'node:test'
import vm from 'node:vm'

const component = readFileSync(new URL(
  '../plugins.v2/rssallinone/src/components/AppPage.vue', import.meta.url,
), 'utf8')
const script = component.match(/<script setup>([\s\S]*?)<\/script>/)[1]
  .replace(/^import .*\r?\n/gm, '')

function deferred() {
  let resolve, reject
  const promise = new Promise((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

function harness(storage = new Map()) {
  const requests = []
  const unmount = []
  const context = vm.createContext({
    defineProps: () => ({ api: { get(path, options) {
      const request = { path, options, ...deferred() }
      requests.push(request)
      return request.promise
    }, post(path, payload) {
      const request = { path, payload, ...deferred() }
      requests.push(request)
      return request.promise
    } } }),
    ref: value => ({ value }),
    shallowRef: value => ({ value }),
    computed: getter => ({ get value() { return getter() } }),
    watch() {},
    onMounted() {},
    onBeforeUnmount: fn => unmount.push(fn),
    window: {
      localStorage: {
        getItem: key => storage.get(key) ?? null,
        setItem: (key, value) => storage.set(key, String(value)),
      },
      clearTimeout() {}, setTimeout() { return 1 },
    },
  })
  vm.runInContext(script + `
    globalThis.page = {
      loadActive, activeTab, mediaState, rows, total, loading,
      overview, categoryOptions, rssTasks, errorMessage,
      cardPage, cardPageSize, selectedKeys, changeCardPage, selectAllVisible,
      reloadForFilter, qbDownloader, qbView, qbKeyword, mediaRssTaskIds,
      normalizeTaskRows, persistStoredView, readStoredView,
      runAnalysis, pollAnalysisTask, analysisTask, successMessage, loadOverview,
    }
  `, context)
  const page = context.page
  page.activeTab.value = 'library'
  return {
    page, requests, unmount,
    request(suffix, index = 0) {
      return requests.filter(request => request.path.endsWith(suffix))[index]
    },
    settleContext(index = 0, marker = 'fresh') {
      this.request('/overview', index).resolve({
        success: true, plugin: { version: marker },
      })
      this.request('/categories', index).resolve({ success: true, items: [marker] })
      this.request('/rss/tasks', index).resolve({
        success: true, items: [{ id: marker, name: marker }],
      })
    },
  }
}

const mediaResponse = id => ({
  success: true, items: [{ id, title: id, state: 'identified' }],
  total: 1, state_counts: { identified: 1 },
})

test('manual extraction starts once and reconnects to a saved running task', async () => {
  const h = harness()
  const pending = h.page.runAnalysis({ id: 'media-1' }, 'metadata')
  assert.equal(h.page.analysisTask.value.state, 'queued')
  await h.page.runAnalysis({ id: 'media-2' }, 'intro')
  assert.equal(h.requests.length, 1)
  assert.deepEqual(JSON.parse(JSON.stringify(h.request('/analysis/run').payload)),
    { media_id: 'media-1', kind: 'metadata' })
  h.request('/analysis/run').resolve({ success: true, task_id: 'task-1' })
  await pending
  assert.equal(h.page.analysisTask.value.id, 'task-1')
  const reconnect = harness()
  const overview = reconnect.page.loadOverview()
  reconnect.request('/overview').resolve({
    success: true, analysis_task: {
      id: 'task-1', state: 'running', result: { media_id: 'media-1', kind: 'metadata' },
    },
  })
  await overview
  assert.equal(reconnect.page.analysisTask.value.id, 'task-1')
})

test('temporary extraction polling failure keeps duplicate protection and unmount ignores late responses', async () => {
  const h = harness()
  h.page.analysisTask.value = { id: 'task-1', state: 'running' }
  const first = h.page.pollAnalysisTask('task-1')
  h.request('/tasks/task-1').reject(new Error('temporary offline'))
  await first
  assert.equal(h.page.analysisTask.value.state, 'running')
  assert.match(h.page.errorMessage.value, /temporary offline/)
  const second = h.page.pollAnalysisTask('task-1')
  h.unmount.forEach(fn => fn())
  h.request('/tasks/task-1', 1).resolve({ success: true, task: { id: 'task-1', state: 'succeeded' } })
  await second
  assert.equal(h.page.analysisTask.value.state, 'running')
})

test('manual extraction completion reloads live cards and shows intro outcome counts', async () => {
  const h = harness()
  h.page.analysisTask.value = { id: 'task-1', state: 'running' }
  const pending = h.page.pollAnalysisTask('task-1')
  h.request('/tasks/task-1').resolve({
    success: true, task: { id: 'task-1', state: 'succeeded', result: {
      kind: 'intro', total: 8, summary: { intro: { state: 'no_intro', completed: 8, total: 8, matched: 7, unmatched: 1 } },
    } },
  })
  await setImmediate()
  h.request('/media').resolve(mediaResponse('updated'))
  h.settleContext()
  await pending
  assert.equal(h.page.rows.value[0].id, 'updated')
  assert.match(h.page.successMessage.value, /已检测 8\/8 · 匹配 7 · 未匹配 1/)
})

test('manual SHA1 sends the linked card ID and reloads completed status and skip counts', async () => {
  const h = harness()
  h.page.activeTab.value = 'qb'
  const start = h.page.runAnalysis({ id: 'qb-snapshot', media_id: 'linked-media' }, 'sha1')
  assert.deepEqual(JSON.parse(JSON.stringify(h.request('/analysis/run').payload)),
    { media_id: 'linked-media', kind: 'sha1' })
  h.request('/analysis/run').resolve({ success: true, task_id: 'hash-task' })
  await start
  h.page.activeTab.value = 'library'
  const finish = h.page.pollAnalysisTask('hash-task')
  h.request('/tasks/hash-task').resolve({
    success: true, task: { id: 'hash-task', state: 'succeeded', result: {
      kind: 'sha1', total: 10, succeeded: 10, failed: 0, skipped: 4,
    } },
  })
  await setImmediate()
  h.request('/media').resolve(mediaResponse('completed-hash'))
  h.settleContext()
  await finish
  assert.equal(h.page.rows.value[0].id, 'completed-hash')
  assert.match(h.page.successMessage.value, /SHA1 计算完成：10\/10/)
  assert.match(h.page.successMessage.value, /跳过 4/)
})

test('cards render while current overview, categories and tasks are still loading', async () => {
  const h = harness()
  const pending = h.page.loadActive()
  assert.equal(h.requests.length, 4)
  h.request('/media').resolve(mediaResponse('first'))
  await setImmediate()
  assert.equal(h.page.rows.value[0].id, 'first')
  assert.equal(h.page.loading.value, false)
  h.settleContext()
  await pending
  assert.equal(h.page.categoryOptions.value[0], 'fresh')
  assert.equal(h.page.rssTasks.value[0].id, 'fresh')
})

test('a failed auxiliary request does not discard successfully loaded cards', async () => {
  const h = harness()
  const pending = h.page.loadActive()
  h.request('/categories').reject(new Error('categories unavailable'))
  h.request('/overview').resolve({ success: true })
  h.request('/rss/tasks').resolve({ success: true, items: [] })
  h.request('/media').resolve(mediaResponse('visible'))
  await pending
  assert.equal(h.page.rows.value[0].id, 'visible')
  assert.match(h.page.errorMessage.value, /categories unavailable/)
  assert.equal(h.page.loading.value, false)
})

test('older card and filter responses cannot overwrite the latest selection', async () => {
  const h = harness()
  const first = h.page.loadActive()
  h.page.mediaState.value = 'rolled_back'
  const second = h.page.loadActive()
  h.settleContext(1, 'new')
  h.request('/media', 1).resolve(mediaResponse('new'))
  await second
  h.settleContext(0, 'old')
  h.request('/media', 0).resolve(mediaResponse('old'))
  await first
  assert.equal(h.page.rows.value[0].id, 'new')
  assert.equal(h.page.categoryOptions.value[0], 'new')
  assert.equal(h.page.rssTasks.value[0].id, 'new')
  assert.equal(h.page.overview.value.plugin.version, 'new')
  assert.equal(h.request('/media', 1).options.params.state, 'rolled_back')
})

test('revisiting the same state refetches cards, categories and RSS tasks', async () => {
  const h = harness()
  for (let index = 0; index < 2; index += 1) {
    const pending = h.page.loadActive()
    h.settleContext(index, `revision-${index}`)
    h.request('/media', index).resolve(mediaResponse(`revision-${index}`))
    await pending
  }
  assert.equal(h.requests.length, 8)
  assert.equal(h.page.rows.value[0].id, 'revision-1')
  assert.equal(h.page.categoryOptions.value[0], 'revision-1')
  assert.equal(h.page.rssTasks.value[0].id, 'revision-1')
})

test('a card request failure is reported independently from context requests', async () => {
  const h = harness()
  const pending = h.page.loadActive()
  h.request('/media').resolve({ success: false, message: 'media unavailable' })
  await setImmediate()
  assert.equal(h.page.rows.value.length, 0)
  assert.equal(h.page.loading.value, false)
  assert.equal(h.page.errorMessage.value, 'media unavailable')
  h.settleContext()
  await pending
  assert.equal(h.page.errorMessage.value, 'media unavailable')
})

test('unmount prevents outstanding responses from updating page state', async () => {
  const h = harness()
  const pending = h.page.loadActive()
  h.unmount.forEach(fn => fn())
  h.settleContext()
  h.request('/media').resolve(mediaResponse('late'))
  await pending
  assert.equal(h.page.rows.value.length, 0)
  assert.equal(h.page.categoryOptions.value.length, 0)
  assert.equal(h.page.rssTasks.value.length, 0)
})

test('page two requests a compact SQL slice and selection stays on the current page', async () => {
  const h = harness()
  let pending = h.page.loadActive()
  h.settleContext()
  h.request('/media').resolve({ ...mediaResponse('page-1'), total: 75 })
  await pending
  h.page.selectAllVisible()
  assert.deepEqual([...h.page.selectedKeys.value], ['page-1'])
  pending = h.page.changeCardPage(2)
  assert.equal(h.page.rows.value.length, 0)
  assert.equal(h.page.selectedKeys.value.length, 0)
  const request = h.request('/media', 1)
  assert.equal(request.options.params.offset, 30)
  assert.equal(request.options.params.limit, 30)
  assert.equal(request.options.params.compact, true)
  h.settleContext(1)
  request.resolve({ ...mediaResponse('page-2'), total: 75 })
  await pending
  h.page.selectAllVisible()
  assert.deepEqual([...h.page.selectedKeys.value], ['page-2'])
})

test('search and filter reload reset the page and keep all current filters', async () => {
  const h = harness()
  h.page.activeTab.value = 'qb'
  h.page.cardPage.value = 5
  h.page.qbDownloader.value = 'QB movie'
  h.page.qbView.value = 'pending'
  h.page.qbKeyword.value = 'Movie'
  const pending = h.page.reloadForFilter()
  const request = h.request('/torrents')
  assert.equal(request.options.params.offset, 0)
  assert.equal(request.options.params.downloader_id, 'QB movie')
  assert.equal(request.options.params.keyword, 'Movie')
  assert.equal(request.options.params.view, 'pending')
  h.request('/overview').resolve({ success: true })
  h.request('/categories').resolve({ success: true, items: [] })
  h.request('/qb/downloaders').resolve({ success: true, items: [] })
  request.resolve({
    success: true, total: 1, items: [{
      downloader_id: 'QB movie', info_hash: 'unique-hash',
      card_summary: { media_category: 'Movie', target_name: '/library/Movie' },
    }],
  })
  await pending
  assert.equal(h.page.rows.value[0].row_key, 'QB movie:unique-hash')
  assert.equal(h.page.rows.value[0].media_category, 'Movie')
})

test('deleting the last card of a last page reloads the new last page', async () => {
  const h = harness()
  h.page.cardPage.value = 3
  const pending = h.page.loadActive()
  h.settleContext()
  h.request('/media').resolve({ success: true, items: [], total: 60 })
  await setImmediate()
  assert.equal(h.page.cardPage.value, 2)
  assert.equal(h.request('/media', 1).options.params.offset, 30)
  h.settleContext(1)
  h.request('/media', 1).resolve({ ...mediaResponse('last-page'), total: 60 })
  await pending
  assert.equal(h.page.rows.value[0].id, 'last-page')
  assert.equal(h.page.loading.value, false)
})

test('clearing a qB search with a null value restores the unfiltered paginated list', async () => {
  const h = harness()
  h.page.activeTab.value = 'qb'
  h.page.qbDownloader.value = 'QB movie'
  h.page.qbView.value = 'pending'
  for (const [index, keyword] of ['  Movie  ', null, undefined, ''].entries()) {
    h.page.cardPage.value = 3
    h.page.selectedKeys.value = ['old-selection']
    h.page.qbKeyword.value = keyword
    const pending = h.page.reloadForFilter()
    const request = h.request('/torrents', index)
    assert.ok(request, 'clearing search must still request the card list')
    assert.equal(request.options.params.keyword, index === 0 ? 'Movie' : '')
    assert.equal(request.options.params.downloader_id, 'QB movie')
    assert.equal(request.options.params.view, 'pending')
    assert.equal(request.options.params.offset, 0)
    assert.equal(request.options.params.limit, 30)
    assert.equal(h.page.selectedKeys.value.length, 0)
    h.request('/overview', index).resolve({ success: true })
    h.request('/categories', index).resolve({ success: true, items: [] })
    h.request('/qb/downloaders', index).resolve({ success: true, items: [] })
    request.resolve({
      success: true, total: index === 0 ? 1 : 65,
      items: [{ downloader_id: 'QB movie', info_hash: `hash-${index}` }],
    })
    await pending
    assert.equal(h.page.rows.value[0].row_key, `QB movie:hash-${index}`)
    assert.equal(h.page.total.value, index === 0 ? 1 : 65)
    assert.equal(h.page.loading.value, false)
    assert.equal(h.page.errorMessage.value, '')
  }
})

test('a fresh list prunes selections whose cards have moved out of the page', async () => {
  const h = harness()
  h.page.selectedKeys.value = ['removed', 'visible']
  const pending = h.page.loadActive()
  h.settleContext()
  h.request('/media').resolve(mediaResponse('visible'))
  await pending
  assert.deepEqual([...h.page.selectedKeys.value], ['visible'])
})

test('background task errors show the result without RSS URLs', () => {
  const h = harness()
  const [plain] = h.page.normalizeTaskRows([{
    state: 'failed',
    error_message: 'RSS 请求无响应：https://tracker.example/rss?token=private',
  }])
  assert.equal(plain.result_text, 'RSS 请求无响应')
  const [wrapped] = h.page.normalizeTaskRows([{
    state: 'failed',
    result: { errors: [{ message: 'request failed for url (https://tracker.example/rss)' }] },
  }])
  assert.equal(wrapped.result_text, 'request failed')
})

test('library and qB selected views persist independently across page instances', () => {
  const storage = new Map()
  const first = harness(storage)
  first.page.persistStoredView(
    'rssallinone.library-state',
    'identified',
    ['identified', 'existing'],
  )
  first.page.persistStoredView(
    'rssallinone.qb-view',
    'existing',
    ['pending', 'existing'],
  )

  const restarted = harness(storage)
  assert.equal(restarted.page.mediaState.value, 'identified')
  assert.equal(restarted.page.qbView.value, 'existing')
  assert.equal(
    restarted.page.readStoredView('rssallinone.library-state', ['pending'], 'identified'),
    'identified',
  )
  restarted.page.persistStoredView(
    'rssallinone.library-state',
    'unsupported',
    ['identified', 'existing'],
  )
  assert.equal(storage.get('rssallinone.library-state'), 'identified')
})
