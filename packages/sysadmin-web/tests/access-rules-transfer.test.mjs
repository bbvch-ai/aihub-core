import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

import ts from 'typescript'
import * as vue from 'vue'
import { compileScript, compileTemplate, parse } from 'vue/compiler-sfc'

const overlappingPreview = mode => ({
  mode,
  overlaps_existing: true,
  tenant_rules_added: [],
  tenant_rules_removed: [],
  role_changes: [{ name: 'Readers', is_new: true, rules_added: ['aihub.user.agent.>'], rules_removed: [] }],
  untouched_roles: ['Admins'],
})

function setup(t, { previewFails = false } = {}) {
  const filename = new URL('../components/TenantAdmin/AccessRulesTransfer.vue', import.meta.url)
  const { descriptor, errors } = parse(readFileSync(filename, 'utf8'))
  assert.deepEqual(errors, [])
  const script = compileScript(descriptor, { id: 'AccessRulesTransfer' })
  const template = compileTemplate({ source: descriptor.template.content, filename: filename.pathname, id: 'AccessRulesTransfer', compilerOptions: { bindingMetadata: script.bindings } })
  assert.deepEqual(template.errors, [])
  const code = ts.transpileModule(script.content, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText

  const calls = { previews: [], imports: [], toasts: [] }
  const globals = {
    computed: vue.computed,
    ref: vue.ref,
    useI18n: () => ({ t: key => key }),
    useToast: () => ({ add: toast => calls.toasts.push(toast) }),
    useOpenwebuiModError: () => (error, fallback) => error?.message ?? fallback,
    useExportAccessRules: () => ({ exportAccessRules: async () => {}, isExporting: vue.ref(false) }),
    usePreviewAccessRulesImport: () => ({
      isPreviewing: vue.ref(false),
      previewAccessRulesImport: async (request) => {
        calls.previews.push(request)
        if (previewFails) throw new Error('Line 7: invalid access rule \'not a rule\'.')
        return overlappingPreview(request.data.mode)
      },
    }),
    useImportAccessRules: () => ({
      isImporting: vue.ref(false),
      importAccessRules: async (request) => {
        calls.imports.push(request)
        return overlappingPreview(request.data.mode)
      },
    }),
  }
  const module = { exports: {} }
  // eslint-disable-next-line sonarjs/code-eval -- Executes only the compiled repository component, with fixed test fixtures.
  new Function('require', 'module', 'exports', ...Object.keys(globals), code)((name) => {
    assert.equal(name, 'vue', `Unexpected import: ${name}`)
    return vue
  }, module, module.exports, ...Object.values(globals))
  const scope = vue.effectScope()
  t.after(() => scope.stop())
  const instance = scope.run(() => module.exports.default.setup(vue.reactive({ tenantId: 'acme' }), { expose() {}, emit() {} }))
  return { instance, calls }
}

const pickFile = (instance, text) => instance.readFile({ target: { value: 'x', files: [{ name: 'acme-access-rules.yaml', text: async () => text }] } })

test('choosing a file previews it in add mode without importing anything', async (t) => {
  const { instance, calls } = setup(t)
  await pickFile(instance, 'roles: []\n')
  assert.equal(instance.dialogOpen.value, true)
  assert.deepEqual(calls.previews, [{ tenantId: 'acme', data: { content: 'roles: []\n', mode: 'add' } }])
  assert.equal(instance.hasChanges.value, true)
  assert.deepEqual(calls.imports, [])
})

test('cancelling the preview never imports', async (t) => {
  const { instance, calls } = setup(t)
  await pickFile(instance, 'roles: []\n')
  instance.dialogOpen.value = false
  instance.reset()
  assert.deepEqual(calls.imports, [])
  assert.equal(instance.preview.value, null)
})

test('applying imports the same file with the mode the admin picked', async (t) => {
  const { instance, calls } = setup(t)
  await pickFile(instance, 'roles: []\n')
  instance.mode.value = 'replace'
  await instance.loadPreview()
  await instance.applyImport()
  assert.equal(calls.previews.at(-1).data.mode, 'replace')
  assert.deepEqual(calls.imports, [{ tenantId: 'acme', data: { content: 'roles: []\n', mode: 'replace' } }])
  assert.equal(instance.dialogOpen.value, false)
})

test('a rejected file shows the line and leaves nothing to apply', async (t) => {
  const { instance, calls } = setup(t, { previewFails: true })
  await pickFile(instance, 'bad')
  assert.equal(instance.errorMessage.value, 'Line 7: invalid access rule \'not a rule\'.')
  assert.equal(instance.preview.value, null)
  assert.equal(instance.hasChanges.value, false)
  assert.deepEqual(calls.imports, [])
})

test('a preview that returns after the dialog closed or the mode changed is dropped', async (t) => {
  const { instance } = setup(t)
  await pickFile(instance, 'roles: []\n')
  const late = instance.loadPreview()
  instance.reset()
  await late
  assert.equal(instance.preview.value, null)

  instance.content.value = 'roles: []\n'
  instance.mode.value = 'add'
  const stale = instance.loadPreview()
  instance.mode.value = 'replace'
  const latest = instance.loadPreview()
  await Promise.all([stale, latest])
  assert.equal(instance.preview.value.mode, 'replace')
})
