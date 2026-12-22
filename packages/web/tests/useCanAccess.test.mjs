import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

import ts from 'typescript'
import * as vue from 'vue'

/**
 * Loads `useCanAccess` with Pinia Colada stubbed: `queryKey()` is the key its query caches the answer under, and
 * `invalidated` collects what it asks the query cache to drop.
 */
function loadUseCanAccess() {
  const source = readFileSync(new URL('../composables/access/useCanAccess.ts', import.meta.url), 'utf8')
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText
  const invalidated = []
  let queryOptions
  const globals = {
    computed: vue.computed,
    toValue: vue.toValue,
    useTenant: () => ({ tenantId: vue.ref('test') }),
    useQueryCache: () => ({ invalidateQueries: (filters) => { invalidated.push(filters) } }),
    useQuery: (options) => {
      queryOptions = options
      return { data: vue.shallowRef(), isPending: vue.ref(true) }
    },
  }
  const imports = {
    '@core/sdk/client': { resolveMyAccessLevels: async () => ({ levels: {} }) },
    '@core/utils/accessLevelBatcher': { AccessLevelBatcher: class { async resolve() { return 'none' } } },
    'date-fns': { minutesToMilliseconds: minutes => minutes * 60_000 },
  }
  const module = { exports: {} }
  // eslint-disable-next-line sonarjs/code-eval -- Executes only the compiled repository module, with fixed test fixtures.
  new Function('require', 'module', 'exports', ...Object.keys(globals), code)((name) => {
    if (name in imports) return imports[name]
    assert.fail(`Unexpected import: ${name}`)
  }, module, module.exports, ...Object.values(globals))
  return { useCanAccess: module.exports.useCanAccess, invalidated, queryKey: () => queryOptions.key() }
}

test('recheckAccess drops only the answer for its own template', () => {
  const { useCanAccess, invalidated, queryKey } = loadUseCanAccess()
  const { recheckAccess } = useCanAccess('aihub.user.service.notification')

  recheckAccess()

  assert.deepEqual(invalidated, [{ key: ['tenant', 'test', 'access-level', 'aihub.user.service.notification'], exact: true }])
  assert.deepEqual(invalidated[0].key, queryKey())
})

test('recheckAccess follows a template that has changed', () => {
  const { useCanAccess, invalidated } = loadUseCanAccess()
  const template = vue.ref('aihub.user.service.knowledge')
  const { recheckAccess } = useCanAccess(template)

  template.value = 'aihub.user.knowledge.handbook'
  recheckAccess()

  assert.deepEqual(invalidated[0].key, ['tenant', 'test', 'access-level', 'aihub.user.knowledge.handbook'])
})
