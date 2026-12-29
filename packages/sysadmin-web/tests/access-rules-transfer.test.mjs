import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

import ts from 'typescript'
import * as vue from 'vue'
import { compileScript, compileTemplate, parse } from 'vue/compiler-sfc'

const RECORDS = [
  {
    name: null,
    status: 'differs',
    rules_to_add: ['aihub.user.process.>'],
    rules_to_remove: ['aihub.user.knowledge.>'],
    unchanged_rules: ['aihub.user.agent.>'],
    own_assistant_rules: [],
  },
  { name: 'Readers', status: 'new', rules_to_add: ['aihub.user.model.large'] },
  {
    name: 'Finance',
    status: 'differs',
    rules_to_add: ['aihub.user.agent.controlling.*'],
    rules_to_remove: ['aihub.user.agent.finance.*'],
    unchanged_rules: ['aihub.user.knowledge.finance.>'],
  },
  { name: 'Support', status: 'same', unchanged_rules: ['aihub.user.agent.support.*'] },
  { name: 'Legal', status: 'not_in_file', unchanged_rules: ['aihub.user.knowledge.legal.>'] },
]
const [TENANT, READERS, FINANCE, SUPPORT, LEGAL] = RECORDS

const evaluate = (code, globals = {}, modules = {}) => {
  const output = ts.transpileModule(code, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText
  const module = { exports: {} }
  // eslint-disable-next-line sonarjs/code-eval -- Executes only the repository's own source, with fixed test fixtures.
  new Function('require', 'module', 'exports', ...Object.keys(globals), output)((dependency) => {
    assert.ok(dependency in modules, `Unexpected import: ${dependency}`)
    return modules[dependency]
  }, module, module.exports, ...Object.values(globals))
  return module.exports
}

const draftModule = evaluate(readFileSync(new URL('../utils/accessRulesImportDraft.ts', import.meta.url), 'utf8'))
const { AccessRulesImportDraft } = draftModule
const { pickKey } = AccessRulesImportDraft
const draftOf = (picks = {}, records = RECORDS) => new AccessRulesImportDraft(records, picks)

function compile(t, name, props, globals) {
  const filename = new URL(`../components/TenantAdmin/${name}.vue`, import.meta.url)
  const { descriptor, errors } = parse(readFileSync(filename, 'utf8'))
  assert.deepEqual(errors, [])
  const script = compileScript(descriptor, { id: name })
  const template = compileTemplate({ source: descriptor.template.content, filename: filename.pathname, id: name, compilerOptions: { bindingMetadata: script.bindings } })
  assert.deepEqual(template.errors, [])
  const all = { computed: vue.computed, ref: vue.ref, useI18n: () => ({ t: (key, values) => values === undefined ? key : `${key} ${JSON.stringify(values)}` }), ...globals }
  const component = evaluate(script.content, all, { 'vue': vue, '~/utils/accessRulesImportDraft': draftModule })
  const scope = vue.effectScope()
  t.after(() => scope.stop())
  return scope.run(() => component.default.setup(vue.reactive(props), { expose() {}, emit() {} }))
}

function transfer(t, { previewFails = false, reloadFails = false, importFails = false, records = RECORDS, sourceName = 'Pilot Basel' } = {}) {
  const calls = { previews: [], imports: [], toasts: [] }
  const instance = compile(t, 'AccessRulesTransfer', { tenantId: 'zurich', tenantName: 'Zurich Operations' }, {
    useToast: () => ({ add: toast => calls.toasts.push(toast) }),
    useOpenwebuiModError: () => (error, fallback) => error?.message ?? fallback,
    useExportAccessRules: () => ({ exportAccessRules: async () => {}, isExporting: vue.ref(false) }),
    usePreviewAccessRulesImport: () => ({
      isPreviewing: vue.ref(false),
      previewAccessRulesImport: async (request) => {
        calls.previews.push(request)
        if (previewFails) throw new Error('Line 7: invalid access rule \'not a rule\'.')
        if (reloadFails && calls.previews.length > 1) throw new Error('Tenant not found.')
        return { records: structuredClone(records), fingerprint: 'fp-1', source_tenant_name: sourceName }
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

const pickFile = (instance, text = 'roles: []\n') => instance.readFile({ target: { value: 'x', files: [{ name: 'pilot-access-rules.yaml', text: async () => text }] } })

test('an untouched import adds everything new and removes nothing', () => {
  const draft = draftOf()
  assert.deepEqual(draft.request, {
    tenant_rules: { add: ['aihub.user.process.>'], remove: [] },
    roles: {
      Readers: { add: ['aihub.user.model.large'], remove: [] },
      Finance: { add: ['aihub.user.agent.controlling.*'], remove: [] },
    },
  })
})

test('each rule has its own choice, and a record without a picked rule is not sent', () => {
  const draft = draftOf({
    [pickKey(TENANT, 'aihub.user.process.>')]: false,
    [pickKey(FINANCE, 'aihub.user.agent.controlling.*')]: false,
    [pickKey(FINANCE, 'aihub.user.agent.finance.*')]: true,
  })
  assert.equal(draft.request.tenant_rules, null)
  assert.deepEqual(draft.request.roles.Finance, { add: [], remove: ['aihub.user.agent.finance.*'] })
  assert.deepEqual(Object.keys(draft.request.roles), ['Readers', 'Finance'])
})

test('a new role can be skipped with its rules, or created without any', () => {
  const skipped = draftOf({ [pickKey(READERS)]: false })
  assert.equal('Readers' in skipped.request.roles, false)
  const withoutRules = draftOf({ [pickKey(READERS, 'aihub.user.model.large')]: false })
  assert.deepEqual(withoutRules.request.roles.Readers, { add: [], remove: [] })
})

test('a file that only matches or misses the tenant changes nothing', () => {
  assert.equal(draftOf({}, [SUPPORT, LEGAL]).changesAnything, false)
})

test('an added role rule is flagged while no tenant rule allows it', () => {
  assert.equal(draftOf().limitOf(READERS, 'aihub.user.model.large'), 'no_effect')
  assert.equal(draftOf().limitOf(FINANCE, 'aihub.user.agent.controlling.*'), undefined)
  assert.equal(draftOf({ [pickKey(READERS)]: false }).limitOf(READERS, 'aihub.user.model.large'), undefined)
})

test('an added admin rule is flagged when the tenant rules allow only user access', () => {
  const limitUnder = (tenantRules, rule) => {
    const role = { name: 'Admins', status: 'new', rules_to_add: [rule] }
    return draftOf({}, [{ name: null, status: 'same', unchanged_rules: tenantRules }, role]).limitOf(role, rule)
  }
  assert.equal(limitUnder(['aihub.user.service.>'], 'aihub.admin.service.roles'), 'user_access_only')
  assert.equal(limitUnder(['aihub.user.service.>', 'aihub.admin.service.roles'], 'aihub.admin.service.roles'), undefined)
  assert.equal(limitUnder(['aihub.admin.service.>'], 'aihub.user.service.roles'), undefined)
  assert.equal(limitUnder(['aihub.admin.agent.>'], 'aihub.admin.service.roles'), 'no_effect')
})

test('removing a tenant rule names the roles that lose access through it', () => {
  const removal = { [pickKey(TENANT, 'aihub.user.knowledge.>')]: true }
  assert.deepEqual(draftOf().rolesLosingAccess(TENANT, 'aihub.user.knowledge.>'), [])
  assert.deepEqual(draftOf(removal).rolesLosingAccess(TENANT, 'aihub.user.knowledge.>'), ['Finance', 'Legal'])
})

test('a rule this import only adds is not reported as lost access', () => {
  const auditors = { name: 'Auditors', status: 'new', rules_to_add: ['aihub.user.knowledge.audit.>'] }
  const draft = draftOf({ [pickKey(TENANT, 'aihub.user.knowledge.>')]: true }, [TENANT, auditors])
  assert.deepEqual(draft.rolesLosingAccess(TENANT, 'aihub.user.knowledge.>'), [])
  assert.equal(draft.limitOf(auditors, 'aihub.user.knowledge.audit.>'), 'no_effect')
})

test('a user rule that stays does not hide the loss of admin access', () => {
  const tenant = { name: null, status: 'differs', rules_to_remove: ['aihub.admin.agent.>'], unchanged_rules: ['aihub.user.agent.>'] }
  const roles = [
    { name: 'Admins', status: 'same', unchanged_rules: ['aihub.admin.agent.>'] },
    { name: 'Users', status: 'same', unchanged_rules: ['aihub.user.agent.>'] },
  ]
  const draft = draftOf({ [pickKey(tenant, 'aihub.admin.agent.>')]: true }, [tenant, ...roles])
  assert.deepEqual(draft.rolesLosingAccess(tenant, 'aihub.admin.agent.>'), ['Admins'])
})

test('a role with a broad rule is named although another tenant rule still reaches part of it', () => {
  const lost = (roleRule, removed, kept) => {
    const tenant = { name: null, status: 'differs', rules_to_remove: [removed], unchanged_rules: kept }
    const role = { name: 'Broad', status: 'same', unchanged_rules: [roleRule] }
    return draftOf({ [pickKey(tenant, removed)]: true }, [tenant, role]).rolesLosingAccess(tenant, removed)
  }
  assert.deepEqual(lost('aihub.user.>', 'aihub.user.agent.>', ['aihub.user.knowledge.>']), ['Broad'])
  assert.deepEqual(lost('aihub.admin.>', 'aihub.admin.agent.>', ['aihub.admin.knowledge.>']), ['Broad'])
  assert.deepEqual(lost('aihub.user.agent.>', 'aihub.user.agent.>', ['aihub.user.agent.RAGAgent.hr']), ['Broad'])
  assert.deepEqual(lost('aihub.user.>', 'aihub.user.agent.>', ['aihub.user.>']), [])
  assert.deepEqual(lost('aihub.user.agent.RAGAgent.hr', 'aihub.user.agent.>', ['aihub.user.agent.RAGAgent.*']), [])
})

test('losing the default assistant is named, unless the tenant allows it on its own', () => {
  const own = ['aihub.user.agent.UniversalAgent.general-assistant-1']
  const role = { name: 'Members', status: 'same', unchanged_rules: [], own_assistant_rules: own }
  const lost = (tenantOwn) => {
    const tenant = { name: null, status: 'differs', rules_to_remove: ['aihub.user.agent.>'], unchanged_rules: ['aihub.user.model.>'], own_assistant_rules: tenantOwn }
    return draftOf({ [pickKey(tenant, 'aihub.user.agent.>')]: true }, [tenant, role]).rolesLosingAccess(tenant, 'aihub.user.agent.>')
  }
  assert.deepEqual(lost([]), ['Members'])
  assert.deepEqual(lost(own), [])
})

test('taking away the last tenant rule is flagged', () => {
  const tenant = { name: null, status: 'differs', rules_to_remove: ['aihub.user.agent.>'], unchanged_rules: [] }
  assert.equal(draftOf({}, [tenant]).clearsTenantRules, false)
  assert.equal(draftOf({ [pickKey(tenant, 'aihub.user.agent.>')]: true }, [tenant]).clearsTenantRules, true)
})

test('choosing a file previews it once, names its tenant and writes nothing', async (t) => {
  const { instance, calls } = transfer(t)
  await pickFile(instance)
  assert.deepEqual(calls.previews, [{ tenantId: 'zurich', content: 'roles: []\n' }])
  assert.equal(instance.sourceName.value, 'Pilot Basel')
  assert.deepEqual(calls.imports, [])
})

test('a file that does not name its tenant shows the file name', async (t) => {
  const { instance } = transfer(t, { sourceName: null })
  await pickFile(instance)
  assert.equal(instance.sourceName.value, 'pilot-access-rules.yaml')
})

test('importing sends the picks with the fingerprint, closes the dialog and confirms in a toast', async (t) => {
  const { instance, calls } = transfer(t)
  await pickFile(instance)
  instance.picks.value[pickKey(FINANCE, 'aihub.user.agent.finance.*')] = true
  const expected = { content: 'roles: []\n', ...instance.draft.value.request, preview_fingerprint: 'fp-1' }
  await instance.applyImport()
  assert.deepEqual(calls.imports, [{ tenantId: 'zurich', data: expected }])
  assert.deepEqual(expected.roles.Finance.remove, ['aihub.user.agent.finance.*'])
  assert.equal(instance.dialogOpen.value, false)
  assert.equal(calls.toasts.length, 1)
  assert.equal(calls.toasts[0].severity, 'success')
  assert.match(calls.toasts[0].summary, /imported .*Zurich Operations/)
})

test('a failed import shows its reason on a refreshed preview and keeps the picks', async (t) => {
  const { instance, calls } = transfer(t, { importFails: true })
  await pickFile(instance)
  instance.picks.value[pickKey(READERS)] = false
  await instance.applyImport()
  assert.equal(calls.previews.length, 2)
  assert.equal(instance.errorMessage.value, 'Role \'Finance\' was deleted while importing, and the import stopped.')
  assert.equal(instance.draft.value.createsRole(READERS), false)
  assert.equal(instance.dialogOpen.value, true)
  assert.deepEqual(calls.toasts, [])
})

test('a failed import keeps its reason when the preview cannot be refreshed either', async (t) => {
  const { instance } = transfer(t, { importFails: true, reloadFails: true })
  await pickFile(instance)
  await instance.applyImport()
  assert.equal(instance.errorMessage.value, 'Role \'Finance\' was deleted while importing, and the import stopped. Tenant not found.')
  await pickFile(instance)
  assert.equal(instance.errorMessage.value, 'Tenant not found.')
})

test('a preview that returns after closing is dropped', async (t) => {
  const { instance, calls } = transfer(t)
  await pickFile(instance)
  const late = instance.loadPreview()
  instance.reset()
  await late
  assert.deepEqual(instance.records.value, [])
  assert.deepEqual(calls.imports, [])
})

test('a rejected or empty file asks for another one', async (t) => {
  const rejected = transfer(t, { previewFails: true }).instance
  await pickFile(rejected, 'bad')
  assert.equal(rejected.errorMessage.value, 'Line 7: invalid access rule \'not a rule\'.')
  assert.equal(rejected.needsAnotherFile.value, true)
  const empty = transfer(t, { records: [{ name: null, status: 'not_in_file' }, LEGAL] }).instance
  await pickFile(empty)
  assert.equal(empty.needsAnotherFile.value, true)
  assert.match(empty.notice.value.title, /empty_file/)
})

const group = (t, record, picks = {}) => compile(t, 'AccessRulesRecordGroup', {
  record, draft: draftOf(picks), labels: {}, destinationName: 'Zurich Operations', initiallyOpen: true,
}, {})

test('each kind of record explains itself in one hint', (t) => {
  const hintOf = record => group(t, record).hint.value
  assert.match(hintOf(TENANT), /hints\.tenant_rules$/)
  assert.match(hintOf({ ...TENANT, status: 'not_in_file' }), /tenant_not_in_file$/)
  assert.match(hintOf(SUPPORT), /role_same$/)
  assert.match(hintOf(LEGAL), /role_not_in_file.*Zurich Operations/)
  assert.equal(hintOf(READERS), undefined)
  assert.equal(hintOf(FINANCE), undefined)
})

test('a closed record counts its warnings, and an open one shows them on its rules', (t) => {
  const readers = group(t, READERS)
  assert.equal(readers.hiddenWarnings.value, 0)
  readers.toggle()
  assert.equal(readers.hiddenWarnings.value, 1)
  const removal = { [pickKey(TENANT, 'aihub.user.knowledge.>')]: true }
  assert.equal(draftOf().warningCountOf(TENANT), 0)
  assert.equal(draftOf(removal).warningCountOf(TENANT), 1)
  const bare = { name: null, status: 'differs', rules_to_remove: ['aihub.user.agent.>'] }
  assert.equal(draftOf({ [pickKey(bare, 'aihub.user.agent.>')]: true }, [bare]).warningCountOf(bare), 1)
})

test('a skipped role still opens, so its rules can be read before adding it', (t) => {
  const skipped = group(t, READERS, { [pickKey(READERS)]: false })
  assert.equal(skipped.canOpen.value, true)
  assert.equal(skipped.isOpen.value, true)
  assert.equal(skipped.isSkipped.value, true)
})

test('the default assistant\'s own rules are never listed', (t) => {
  const own = ['aihub.user.agent.UniversalAgent.general-assistant-1']
  const mixed = group(t, { ...SUPPORT, own_assistant_rules: own })
  assert.deepEqual(mixed.storedRules.value, SUPPORT.unchanged_rules)
  assert.equal(group(t, { name: 'Members', status: 'same', unchanged_rules: [], own_assistant_rules: own }).canOpen.value, false)
  assert.equal(group(t, { name: 'Bare', status: 'same', unchanged_rules: [] }).canOpen.value, true)
})
