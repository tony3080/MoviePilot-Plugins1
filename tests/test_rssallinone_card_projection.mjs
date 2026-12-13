import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import vm from 'node:vm'

const root = fileURLToPath(new URL('../', import.meta.url))
const fixture = JSON.parse(execFileSync('python', ['-c', `
import json, sys
sys.path.insert(0, 'tests')
from test_rssallinone_card_lists import media_record, views
record = media_record(1)
record.update(recognition_state='identified', inventory_state='partial')
record["details"]["sha1_status"] = {"state": "ready", "completed": 10, "total": 10}
record["year_check"] = views.year_check(record)
record["episode_check"] = views.episode_check(record)
print(json.dumps({'full': record, 'compact': views.compact_card(record)}))
`], { cwd: root, encoding: 'utf8' }))

function script(name) {
  return readFileSync(new URL(`../plugins.v2/rssallinone/src/components/${name}.vue`, import.meta.url), 'utf8')
    .match(/<script setup>([\s\S]*?)<\/script>/)[1].replace(/^import .*\r?\n/gm, '')
}

function run(component, props, expose) {
  const emitted = []
  const context = vm.createContext({
    defineProps: () => props,
    defineEmits: () => (...args) => emitted.push(args),
    computed: getter => ({ get value() { return typeof getter === 'function' ? getter() : getter.get() } }),
    reactive: value => value,
    watch: (_get, fn) => fn([true]),
    URL,
  })
  vm.runInContext(script(component) + `\nglobalThis.output = {${expose}}`, context)
  return { output: context.output, emitted }
}

test('full and compact cards display the same title, badges, links, inventory and warnings', () => {
  const fields = [
    'title', 'sourceName', 'poster', 'sourceUrl', 'mediaType', 'tmdbUrl',
    'totalFiles', 'existsCount', 'customization', 'resourceTokens', 'resolution',
    'mediaCategory', 'plannedName', 'sizeText', 'inventoryText', 'inventoryClass',
    'inventoryCompared', 'inventoryComplete', 'inventoryIncomplete', 'showInventory', 'status',
    'siteLabelFailure', 'failureMessage', 'hasFailureMarker', 'isRolledBack',
    'showDelete', 'showEdit', 'showMarkUnidentified', 'analysisBadges', 'yearBadge', 'sha1Badge',
    'episodeBadge', 'showEpisodeBadge',
  ]
  for (const mode of ['pending', 'imported', 'qb']) {
    const values = Object.values(fixture).map(item => {
      const { output } = run('MediaPosterCard', { item, mode }, fields.join(','))
      return Object.fromEntries(fields.map(key => [key, JSON.parse(JSON.stringify(output[key].value))]))
    })
    assert.deepEqual(values[0], values[1], mode)
  }
})

test('SHA1 badge colors reflect saved file outcomes with counts and skipped inventory', () => {
  const item = structuredClone(fixture.full)
  delete item.details.sha1_status
  const { output } = run('MediaPosterCard', { item }, 'sha1Badge')
  assert.equal(output.sha1Badge.value.color, 'neutral')
  item.details.sha1_status = {state: 'ready', completed: 10, total: 10, skipped: 4}
  assert.equal(output.sha1Badge.value.color, 'success')
  assert.match(output.sha1Badge.value.tooltip, /10\/10/)
  assert.match(output.sha1Badge.value.tooltip, /跳过 4/)
  item.details.sha1_status = {state: 'failed', completed: 1, total: 2, failed: 1, error: 'disk read error'}
  assert.equal(output.sha1Badge.value.color, 'error')
  assert.match(output.sha1Badge.value.tooltip, /disk read error/)
  item.details.sha1_status = {state: 'pending', completed: 1, total: 2}
  assert.equal(output.sha1Badge.value.color, 'neutral')
  const source = readFileSync(new URL('../plugins.v2/rssallinone/src/components/MediaPosterCard.vue', import.meta.url), 'utf8')
  const hashLabel = source.indexOf('>S</template>')
  assert(hashLabel >= 0 && hashLabel < source.indexOf('v-for="badge in analysisBadges"'))
})

test('manual SHA1 works with analysis disabled and blocks competing or duplicate work', () => {
  const item = structuredClone(fixture.full)
  item.details.media_analysis = { enabled: false }
  const props = { item, mode: 'qb', analysisTask: null }
  const { output } = run('MediaPosterCard', props, 'sha1Badge,analysisBadges')
  assert.equal(Boolean(output.sha1Badge.value.disabled), true)
  item.media_id = 'linked-media'
  assert.equal(Boolean(output.sha1Badge.value.disabled), false)
  assert.equal(Boolean(output.analysisBadges.value[0].disabled), true)
  assert.match(output.sha1Badge.value.tooltip, /已有结果直接复用/)
  props.analysisTask = {
    state: 'running', processed: 2, total: 10,
    result: { media_id: 'linked-media', kind: 'sha1' },
  }
  assert.equal(output.sha1Badge.value.running, true)
  assert.equal(Boolean(output.sha1Badge.value.disabled), true)
  assert.match(output.sha1Badge.value.tooltip, /2\/10/)
  props.analysisTask.result.media_id = 'other-media'
  assert.equal(output.sha1Badge.value.running, false)
  assert.equal(Boolean(output.sha1Badge.value.disabled), true)
  props.analysisTask = null
  item.state = 'importing'
  assert.equal(Boolean(output.sha1Badge.value.disabled), true)
})

test('year badge colors and season tooltip follow the server warning', () => {
  const item = structuredClone(fixture.full)
  const { output } = run('MediaPosterCard', { item }, 'yearBadge')
  for (const [state, color] of [['match', 'success'], ['mismatch', 'error'], ['unknown', 'neutral']]) {
    item.year_check = { state, source_years: ['2024'], expected_year: '2026', season: 2 }
    assert.equal(output.yearBadge.value.color, color)
    assert.match(output.yearBadge.value.tooltip, /第 2 季/)
    assert.match(output.yearBadge.value.tooltip, /2024/)
    assert.match(output.yearBadge.value.tooltip, /2026/)
  }
})

test('analysis controls prevent duplicates and use the linked media ID on QB cards', () => {
  const item = structuredClone(fixture.full)
  item.media_type = 'tv'
  const props = { item, mode: 'qb', analysisTask: null }
  const { output } = run('MediaPosterCard', props, 'analysisBadges')
  assert.equal(Boolean(output.analysisBadges.value[0].disabled), true)
  item.media_id = 'linked-media'
  assert.equal(Boolean(output.analysisBadges.value[0].disabled), false)
  props.analysisTask = { state: 'running', result: { media_id: 'linked-media', kind: 'metadata' } }
  assert.equal(output.analysisBadges.value[0].running, true)
  assert.equal(output.analysisBadges.value[1].running, false)
  assert.equal(Boolean(output.analysisBadges.value[1].disabled), true)
  props.analysisTask = null
  item.media_type = 'movie'
  assert.equal(Boolean(output.analysisBadges.value[1].disabled), true)
})

test('episode badge matches server colors and count tooltip and hides on movies', () => {
  const item = structuredClone(fixture.full)
  const { output } = run('MediaPosterCard', { item }, 'episodeBadge,showEpisodeBadge')
  assert.equal(output.showEpisodeBadge.value, true)
  for (const [state, color, local, target] of [
    ['match', 'success', 30, 30], ['mismatch', 'error', 30, 32], ['unknown', 'neutral', 30, null],
  ]) {
    item.episode_check = { state, local_count: local, tmdb_count: target }
    assert.equal(output.episodeBadge.value.color, color)
    assert.match(output.episodeBadge.value.tooltip, /本地 30 集 \/ TMDB/)
    assert.match(output.episodeBadge.value.tooltip, target ? new RegExp(`${target} 集`) : /未知/)
  }
  delete item.episode_check
  assert.equal(output.episodeBadge.value.color, 'neutral')
  item.media_type = 'movie'
  assert.equal(output.showEpisodeBadge.value, false)
})

test('media and intro badges distinguish success, failure, pending and movie exemption', () => {
  const item = structuredClone(fixture.full)
  item.media_type = 'tv'
  const { output } = run('MediaPosterCard', { item, mode: 'pending' }, 'analysisBadges')
  assert.deepEqual(Array.from(output.analysisBadges.value, badge => badge.letter), ['M', 'I'])
  assert.deepEqual(Array.from(output.analysisBadges.value, badge => badge.color), ['neutral', 'neutral'])
  item.details.media_analysis = {
    metadata: {state: 'ready', completed: 2, total: 2},
    intro: {state: 'failed', completed: 0, total: 2, error: 'decoder failure'},
  }
  assert.deepEqual(Array.from(output.analysisBadges.value, badge => badge.color), ['success', 'error'])
  assert.match(output.analysisBadges.value[1].tooltip, /decoder failure/)
  assert.match(output.analysisBadges.value[0].tooltip, /2\/2/)
  item.media_type = 'movie'
  assert.equal(output.analysisBadges.value[1].color, 'neutral')
  assert.match(output.analysisBadges.value[1].tooltip, /电影无需提取片头/)
})

test('intro tooltip separates completed, matched and unmatched counts', () => {
  const item = structuredClone(fixture.full)
  item.media_type = 'tv'
  const { output } = run('MediaPosterCard', { item, mode: 'pending' }, 'analysisBadges')
  item.details.media_analysis = {
    intro: {state: 'no_intro', completed: 8, total: 8, matched: 7, unmatched: 1},
  }
  assert.equal(output.analysisBadges.value[1].tooltip, '片头：已检测 8/8 · 匹配 7 · 未匹配 1')
  assert.equal(output.analysisBadges.value[1].color, 'neutral')
  item.details.media_analysis.intro = {
    state: 'ready', completed: 6, total: 6, matched: 6, unmatched: 0,
  }
  assert.equal(output.analysisBadges.value[1].tooltip, '片头：已检测 6/6 · 匹配 6 · 未匹配 0')
  assert.equal(output.analysisBadges.value[1].color, 'success')
  item.details.media_analysis.intro = {
    state: 'failed', completed: 3, total: 8, matched: 2, unmatched: 1, error: 'decoder failure',
  }
  assert.equal(output.analysisBadges.value[1].tooltip,
    '片头：已检测 3/8 · 匹配 2 · 未匹配 1；提取失败；decoder failure')
})

test('imported cards hide pre-import or unverified inventory without changing the saved snapshot', () => {
  for (const original of Object.values(fixture)) {
    for (const refreshMode of ['before_import', undefined]) {
      for (const existsCount of [0, 4, 50]) {
        const item = structuredClone(original)
        item.state = 'imported'
        item.details.inventory.refresh_mode = refreshMode
        item.details.inventory.exists_count = existsCount
        const before = structuredClone(item)
        const { output } = run('MediaPosterCard', {item, mode: 'imported'},
          'inventoryCompared, inventoryComplete, inventoryIncomplete, showInventory, status')
        assert.equal(output.inventoryCompared.value, false)
        assert.equal(output.inventoryComplete.value, false)
        assert.equal(output.inventoryIncomplete.value, false)
        assert.equal(output.showInventory.value, false)
        assert.equal(output.status.value.text, '已入库')
        assert.deepEqual(item, before)
      }
    }
  }
})

test('post-import inventory refresh shows actual missing and complete results for both API views', () => {
  for (const original of Object.values(fixture)) {
    for (const [folderStatus, existsCount, complete] of [
      ['missing', 0, false], ['exists', 4, false], ['exists', 50, true],
    ]) {
      const item = structuredClone(original)
      item.state = 'imported'
      Object.assign(item.details.inventory, {
        refresh_mode: 'saved_file_mappings', folder_status: folderStatus, exists_count: existsCount,
      })
      const { output } = run('MediaPosterCard', {item, mode: 'imported'},
        'inventoryCompared, inventoryComplete, inventoryIncomplete, showInventory, inventoryClass')
      assert.equal(output.inventoryCompared.value, true)
      assert.equal(output.showInventory.value, true)
      assert.equal(output.inventoryComplete.value, complete)
      assert.equal(output.inventoryIncomplete.value, !complete)
      assert.equal(output.inventoryClass.value, complete ? 'inventory-complete' : 'inventory-missing')
      delete item.details.inventory.refreshed_at
      assert.equal(output.inventoryCompared.value, false)
      assert.equal(output.showInventory.value, false)
    }
  }
})

test('pre-import inventory stays visible outside imported cards', () => {
  for (const item of Object.values(fixture)) {
    item.details.inventory.refresh_mode = 'before_import'
    for (const mode of ['pending', 'qb']) {
      const { output } = run('MediaPosterCard', {item, mode},
        'showInventory, inventoryCompared, inventoryIncomplete, inventoryText')
      assert.equal(output.showInventory.value, true)
      assert.equal(output.inventoryCompared.value, false)
      assert.equal(output.inventoryIncomplete.value, false)
      assert.equal(output.inventoryText.value, '目录已存在（4/50）')
    }
    item.details.inventory.refresh_mode = 'saved_file_mappings'
  }
})

test('a saved card category still takes precedence when its old path plan is missing', () => {
  const full = structuredClone(fixture.full)
  const compact = structuredClone(fixture.compact)
  delete full.details.path_plan
  compact.card_summary.media_category = ''
  for (const item of [full, compact]) {
    item.category = 'Manual category'
    item.details.automatic_category = 'Previous automatic category'
    const { output } = run('MediaPosterCard', { item, mode: 'pending' }, 'mediaCategory')
    assert.equal(output.mediaCategory.value, 'Manual category')
  }
})

test('manual identification form and submitted identity, season, category and labels stay identical', () => {
  const results = Object.values(fixture).map(item => {
    const result = run('ManualIdentifyDialog', { item, modelValue: true, categories: ['Series'] }, 'form, submit, automaticCategory')
    result.output.submit()
    return JSON.parse(JSON.stringify({
      form: result.output.form,
      automatic: result.output.automaticCategory.value,
      emitted: result.emitted,
    }))
  })
  assert.deepEqual(results[0], results[1])
  assert.equal(results[1].emitted[0][1].media_id, 'card-001')
  assert.equal(results[1].emitted[0][1].season, 4)
  assert.equal(results[1].emitted[0][1].manual_labels.mandarin, true)
  assert.equal(results[1].emitted[0][1].manual_labels.effects, true)
  assert.equal(results[1].emitted[0][1].manual_labels.mandarin_override, false)
})

test('only a changed Mandarin checkbox is submitted as a new manual override', () => {
  for (const item of Object.values(fixture)) {
    const result = run('ManualIdentifyDialog', {item, modelValue:true, categories:[]}, 'form, submit')
    result.output.form.mandarin = !result.output.form.mandarin
    result.output.submit()
    assert.equal(result.emitted[0][1].manual_labels.mandarin_override, true)
  }
})
