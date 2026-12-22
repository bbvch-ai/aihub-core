import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

import ts from 'typescript'
import * as vue from 'vue'
import { compileScript, compileTemplate, parse } from 'vue/compiler-sfc'

const outcome = (rules, current = [], description = null) => ({
  rules,
  rules_added: rules.filter(rule => !current.includes(rule)),
  rules_removed: current.filter(rule => !rules.includes(rule)),
  description,
})
const existing = (name, current, file) => ({
  name,
  status: 'exists',
  current_rules: current,
  allowed_actions: ['add', 'replace', 'skip'],
  default_action: 'add',
  outcomes: {
    add: outcome([...current, ...file.filter(rule => !current.includes(rule))], current),
    replace: outcome(file, current),
    skip: outcome(current, current),
  },
})
const RECORDS = [
  existing(null, ['aihub.user.agent.>', 'aihub.user.memory.>'], ['aihub.user.agent.>']),
  { name: 'Readers', status: 'new', current_rules: [], allowed_actions: ['create', 'skip'], default_action: 'create', outcomes: { create: outcome(['aihub.user.knowledge.sample.>'], [], 'Readers'), skip: outcome([]) } },
  existing('Finance', ['aihub.user.knowledge.finance.>'], ['aihub.user.knowledge.controlling.>']),
  { name: 'Support', status: 'same', current_rules: ['aihub.user.agent.support.*'], allowed_actions: [], default_action: null, outcomes: {} },
]

function compile(t, name, props, globals) {
  const filename = new URL(`../components/TenantAdmin/${name}.vue`, import.meta.url)
  const { descriptor, errors } = parse(readFileSync(filename, 'utf8'))
  assert.deepEqual(errors, [])
  const script = compileScript(descriptor, { id: name })
  const template = compileTemplate({ source: descriptor.template.content, filename: filename.pathname, id: name, compilerOptions: { bindingMetadata: script.bindings } })
  assert.deepEqual(template.errors, [])
  const code = ts.transpileModule(script.content, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText
  const all = { computed: vue.computed, ref: vue.ref, watch: vue.watch, useI18n: () => ({ t: (key, values) => values ? `${key} ${JSON.stringify(values)}` : key }), ...globals }
  const module = { exports: {} }
  // eslint-disable-next-line sonarjs/code-eval -- Executes only the compiled repository component, with fixed test fixtures.
  new Function('require', 'module', 'exports', ...Object.keys(all), code)((dependency) => {
    assert.equal(dependency, 'vue', `Unexpected import: ${dependency}`)
    return vue
  }, module, module.exports, ...Object.values(all))
  const scope = vue.effectScope()
  t.after(() => scope.stop())
  return scope.run(() => module.exports.default.setup(vue.reactive(props), { expose() {}, emit() {} }))
}

function transfer(t, { previewFails = false, importFails = false, records = RECORDS } = {}) {
  const calls = { previews: [], imports: [] }
  const instance = compile(t, 'AccessRulesTransfer', { tenantId: 'acme' }, {
    useToast: () => ({ add() {} }),
    useOpenwebuiModError: () => (error, fallback) => error?.message ?? fallback,
    useExportAccessRules: () => ({ exportAccessRules: async () => {}, isExporting: vue.ref(false) }),
    usePreviewAccessRulesImport: () => ({
      isPreviewing: vue.ref(false),
      previewAccessRulesImport: async (request) => {
        calls.previews.push(request)
        if (previewFails) throw new Error('Line 7: invalid access rule \'not a rule\'.')
        return { records: structuredClone(records), fingerprint: 'fp-1' }
      },
    }),
    useImportAccessRules: () => ({
      isImporting: vue.ref(false),
      importAccessRules: async (request) => {
        calls.imports.push(request)
        if (importFails) throw new Error('Role \'Finance\' was deleted while importing, and the import stopped.')
        return { records }
      },
    }),
  })
  return { instance, calls }
}

const pickFile = (instance, text = 'roles: []\n') => instance.readFile({ target: { value: 'x', files: [{ name: 'acme-access-rules.yaml', text: async () => text }] } })

test('choosing a file previews it once and starts every record on its default action', async (t) => {
  const { instance, calls } = transfer(t)
  await pickFile(instance)
  assert.deepEqual(calls.previews, [{ tenantId: 'acme', content: 'roles: []\n' }])
  assert.deepEqual(instance.actions.value, { '': 'add', 'Readers': 'create', 'Finance': 'add' })
  assert.equal(instance.changeCount.value, 2)
  assert.deepEqual(calls.imports, [])
})

test('changing one record\'s action changes only that record and what is sent', async (t) => {
  const { instance, calls } = transfer(t)
  await pickFile(instance)
  instance.actions.value.Finance = 'replace'
  instance.actions.value.Readers = 'skip'
  const finance = instance.records.value.find(record => record.name === 'Finance')
  assert.deepEqual(instance.countsOf(finance), { added: 1, removed: 1 })
  assert.equal(instance.changeCount.value, 1)
  await instance.applyImport()
  assert.deepEqual(calls.imports, [{
    tenantId: 'acme',
    data: {
      content: 'roles: []\n',
      tenant_rules_action: 'add',
      role_actions: { Readers: 'skip', Finance: 'replace' },
      preview_fingerprint: 'fp-1',
    },
  }])
  assert.equal(instance.dialogOpen.value, false)
})

test('a failed import shows its reason on a refreshed preview and keeps the dialog open', async (t) => {
  const { instance, calls } = transfer(t, { importFails: true })
  await pickFile(instance)
  await instance.applyImport()
  assert.equal(calls.previews.length, 2)
  assert.equal(instance.errorMessage.value, 'Role \'Finance\' was deleted while importing, and the import stopped.')
  assert.equal(instance.dialogOpen.value, true)
  assert.equal(instance.records.value.length, 4)
})

test('changes only hides records that already match, and search narrows the list', async (t) => {
  const { instance } = transfer(t)
  await pickFile(instance)
  assert.deepEqual(instance.visibleRecords.value.map(record => record.name), [null, 'Readers', 'Finance'])
  instance.changesOnly.value = false
  assert.equal(instance.visibleRecords.value.length, 4)
  instance.search.value = 'fin'
  assert.deepEqual(instance.visibleRecords.value.map(record => record.name), ['Finance'])
})

test('cancelling never imports, and a preview that returns after closing is dropped', async (t) => {
  const { instance, calls } = transfer(t)
  await pickFile(instance)
  const late = instance.loadPreview()
  instance.reset()
  await late
  assert.deepEqual(instance.records.value, [])
  assert.deepEqual(calls.imports, [])
})

test('a rejected file shows the line and leaves nothing to apply', async (t) => {
  const { instance, calls } = transfer(t, { previewFails: true })
  await pickFile(instance, 'bad')
  assert.equal(instance.errorMessage.value, 'Line 7: invalid access rule \'not a rule\'.')
  assert.equal(instance.changeCount.value, 0)
  assert.deepEqual(calls.imports, [])
})

test('the diff folds long runs of unchanged rules and marks removed and added ones', (t) => {
  const kept = ['a.1', 'a.2', 'a.3', 'a.4', 'a.5']
  const diff = compile(t, 'AccessRulesDiff', { currentRules: ['old.rule', ...kept], afterRules: [...kept, 'new.rule'] }, {})
  assert.deepEqual(diff.blocks.value.map(block => [block.folded, block.lines.map(line => `${line.kind}:${line.rule}`)]), [
    [false, ['removed:old.rule']],
    [true, kept.map(rule => `kept:${rule}`)],
    [false, ['added:new.rule']],
  ])
  diff.expanded.value = true
  assert.equal(diff.blocks.value[1].folded, false)
})
