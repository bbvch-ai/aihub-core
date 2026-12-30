import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import test from 'node:test'
import { pathToFileURL } from 'node:url'

import ts from 'typescript'
import * as vue from 'vue'
import { compileScript, compileTemplate, parse } from 'vue/compiler-sfc'

const webRequire = createRequire(new URL('../../web/package.json', import.meta.url))
const lodash = await import(pathToFileURL(webRequire.resolve('lodash-es')).href)
const clone = value => JSON.parse(JSON.stringify(value))
const entry = (id, scopes = ['global']) => ({ manifest: { id, default_settings: {} }, source_revision: id, scopes, settings_form: [], warnings: [] })

function setup(t, name, props, injections = {}, imports = {}) {
  const filename = new URL(`../components/OpenwebuiMods/${name}.vue`, import.meta.url)
  const { descriptor, errors } = parse(readFileSync(filename, 'utf8'))
  assert.deepEqual(errors, [])
  const script = compileScript(descriptor, { id: name })
  const template = compileTemplate({ source: descriptor.template.content, filename: filename.pathname, id: name, compilerOptions: { bindingMetadata: script.bindings } })
  assert.deepEqual(template.errors, [])
  const code = ts.transpileModule(script.content, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText
  const globals = { computed: vue.computed, ref: vue.ref, toRef: vue.toRef, watch: vue.watch, useI18n: () => ({ t: key => key, locale: vue.ref('en') }), useOpenwebuiModError: () => (_error, fallback) => fallback, ...injections }
  const modules = { vue, 'lodash-es': lodash, '@vueuse/core': { useDocumentVisibility: () => vue.ref('visible'), useIntervalFn() {} }, ...imports }
  const module = { exports: {} }
  // eslint-disable-next-line sonarjs/code-eval -- Executes only the compiled repository component, with fixed test fixtures.
  new Function('require', 'module', 'exports', ...Object.keys(globals), code)((name) => {
    assert.ok(name in modules, `Unexpected import: ${name}`)
    return modules[name]
  }, module, module.exports, ...Object.values(globals))
  const scope = vue.effectScope()
  t.after(() => scope.stop())
  const events = []
  const instance = scope.run(() => module.exports.default.setup(props, { expose() {}, emit: event => events.push(event) }))
  return { instance, events }
}

function catalog(t) {
  const selections = [{ mod_id: 'saved-global', enabled: true, settings: { label: 'saved' } }]
  const data = vue.ref({ tenantId: '', configuration: { version: 7, mods: clone(selections) } })
  const entries = vue.ref([entry('saved-global'), entry('new-global')])
  const attempts = []
  const { instance } = setup(t, 'Catalog', vue.reactive({ tenantId: '', globalScope: true }), {
    useToast: () => ({ add() {} }),
    useLocalePath: () => path => path,
    useOpenwebuiModCatalog: () => ({ catalog: { data: entries, error: vue.ref(null), isPending: vue.ref(false), refetch: async () => {} } }),
    useOpenwebuiModSettings: () => ({
      configuration: { data, error: vue.ref(null), isPending: vue.ref(false), refetch: async () => {} },
      save: {
        isLoading: vue.ref(false),
        mutateAsync: async ({ configuration }) => {
          attempts.push(clone(configuration))
          if (configuration.version !== data.value.configuration.version) throw new Error('Conflict')
          data.value = { tenantId: '', configuration: { ...clone(configuration), version: configuration.version + 1 } }
          return data.value.configuration
        },
      },
    }),
  })
  return { instance, data, entries, attempts, selections }
}

test('installing preserves the conflict check for an edited configuration', async (t) => {
  const { instance, data, attempts } = catalog(t)
  instance.draft.value[0].selection.settings.label = 'local edit'
  data.value = { tenantId: '', configuration: { version: 9, mods: [{ mod_id: 'saved-global', enabled: true, settings: { label: 'another administrator' } }] } }
  await instance.onInstalled(entry('new-global'))
  await instance.saveDraft()
  assert.equal(attempts[0].version, 7)
  assert.equal(data.value.configuration.mods[0].settings.label, 'another administrator')
  assert.equal(instance.draft.value[0].selection.settings.label, 'local edit')
  assert.equal(instance.failure.value, 'openwebui_mods.save_error')
})

test('a publication-only installation permits saving the existing draft', async (t) => {
  const { instance, data, attempts } = catalog(t)
  instance.draft.value[0].selection.settings.label = 'local edit'
  data.value = { ...data.value, configuration: { ...clone(data.value.configuration), version: 8 } }
  await instance.onInstalled(entry('saved-global'))
  await instance.saveDraft()
  assert.equal(attempts[0].version, 8)
  assert.equal(data.value.configuration.mods[0].settings.label, 'local edit')
  assert.equal(instance.failure.value, '')
})

test('a status refresh does not rebase or discard unsaved settings', async (t) => {
  const { instance, data, attempts } = catalog(t)
  instance.draft.value[0].selection.settings.label = 'local edit'
  data.value = { ...data.value, configuration: { ...clone(data.value.configuration), version: 8 } }
  await vue.nextTick()
  await instance.saveDraft()
  assert.equal(attempts[0].version, 7)
  assert.equal(instance.draft.value[0].selection.settings.label, 'local edit')
  assert.equal(instance.failure.value, 'openwebui_mods.save_error')
})

test('a saved global selection can be disabled after its catalog scope disappears', async (t) => {
  const { instance, entries, data } = catalog(t)
  const row = instance.draft.value[0]
  row.valid = false
  entries.value = [entry('saved-global', ['tenant']), entry('new-global')]
  await vue.nextTick()
  assert.equal(instance.visibleDraft.value[0].selection.mod_id, 'saved-global')
  assert.equal(instance.eligibleEntry('saved-global'), undefined)
  row.selection.enabled = false
  await instance.saveDraft()
  assert.deepEqual(data.value.configuration.mods, [{ mod_id: 'saved-global', enabled: false, settings: { label: 'saved' } }])
})

test('an unsaved selection that loses global scope is excluded from saving', async (t) => {
  const { instance, entries, data, selections } = catalog(t)
  instance.draft.value[1].selection.enabled = true
  entries.value = [entry('saved-global'), entry('new-global', ['tenant'])]
  await vue.nextTick()
  await instance.saveDraft()
  assert.deepEqual(data.value.configuration.mods, selections)
})

test('restart acceptance ends submission without declaring worker recovery', async (t) => {
  const state = vue.reactive({ configuration: { version: 2, mods: [] }, committed_version: 1, startup_epoch: 4, restart_required: true, workers: [] })
  const props = vue.reactive({ state, refreshFailed: false })
  let confirmation
  let resolve
  let reject
  const requests = []
  const { instance, events } = setup(t, 'GlobalStatus', props, { useConfirm: () => ({ require: (value) => {
    confirmation = value
  } }) }, {
    '~/sdk/client': {
      restartOpenwebuiForMods: (options) => {
        requests.push(options)
        return new Promise((done, failed) => {
          resolve = done
          reject = failed
        })
      },
    },
  })
  assert.equal(instance.reportSummary.value, 'openwebui_mods.global.no_reports')
  instance.confirmRestart()
  const pending = confirmation.accept()
  assert.equal(instance.submitting.value, true)
  assert.equal(requests[0].query.version, 2)
  resolve({ version: 2, startup_epoch: 5 })
  await pending
  assert.equal(instance.submitting.value, false)
  assert.deepEqual(instance.accepted.value, { version: 2, epoch: 5 })
  assert.equal(instance.reportSummary.value, 'openwebui_mods.global.no_reports')

  state.committed_version = 2
  state.startup_epoch = 5
  state.workers = [{ worker_id: 'old-worker', version: 1, startup_epoch: 4, ready: true, error: null }]
  assert.equal(instance.readyWorkers.value, 0)
  state.workers.push({ worker_id: 'current-worker', version: 2, startup_epoch: 5, ready: true, error: null })
  assert.equal(instance.readyWorkers.value, 1)
  props.refreshFailed = true
  assert.equal(instance.reportSummary.value, 'openwebui_mods.global.status_unavailable')

  instance.confirmRestart()
  const failed = confirmation.accept()
  reject(new Error('Unavailable'))
  await failed
  assert.equal(instance.submitting.value, false)
  assert.equal(instance.accepted.value, null)
  assert.equal(instance.failure.value, 'openwebui_mods.global.restart_error')
  assert.deepEqual(events, ['refresh', 'refresh'])
})
