import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

import ts from 'typescript'
import * as vue from 'vue'

const NOTIFICATION_SERVICE = 'aihub.user.service.notification'

function loadModule(path, globals = {}, imports = {}) {
  const source = readFileSync(new URL(path, import.meta.url), 'utf8')
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText
  const module = { exports: {} }
  // eslint-disable-next-line sonarjs/code-eval -- Executes only the compiled repository module, with fixed test fixtures.
  new Function('require', 'module', 'exports', ...Object.keys(globals), code)((name) => {
    if (name in imports) return imports[name]
    assert.fail(`Unexpected import: ${name}`)
  }, module, module.exports, ...Object.values(globals))
  return module.exports
}

const { httpStatusOf } = loadModule('../utils/httpError.ts')

/** ofetch's FetchError carries the HTTP status under both names. */
class FetchError extends Error {
  constructor(status) {
    super(`HTTP ${status}`)
    this.status = status
    this.statusCode = status
  }
}

/**
 * Starts the poller with the tenant and the notification-service answer under the test's control. Pinia Colada and the
 * interval are stubbed: `tick()` runs one interval, `fetches()` counts the polls sent, and `queryEnabled()` is what the
 * query itself fetches on (mount, window focus, reconnect).
 */
function startPoller(t, { tenantReady = true, canAccess = false } = {}) {
  const state = { tenantReady: vue.ref(tenantReady), canAccess: vue.ref(canAccess) }
  const pollError = vue.shallowRef(null)
  const accessChecks = []
  const counts = { fetches: 0, rechecks: 0 }
  let queryOptions
  let tick
  const globals = {
    ref: vue.ref,
    computed: vue.computed,
    watch: vue.watch,
    httpStatusOf,
    useTenant: () => ({ tenantId: vue.ref('test') }),
    useQueryCache: () => ({ invalidateQueries: () => {} }),
    useTenantReady: () => vue.computed(() => state.tenantReady.value),
    useCanAccess: (permissionTemplate, requiredLevel) => {
      accessChecks.push({ permissionTemplate, requiredLevel: requiredLevel ?? 'user' })
      return {
        canAccess: vue.computed(() => state.canAccess.value),
        recheckAccess: () => { counts.rechecks += 1 },
      }
    },
    useQuery: (options) => {
      queryOptions = options
      const refetch = () => {
        counts.fetches += 1
      }
      return { data: vue.shallowRef(), error: pollError, refetch }
    },
  }
  const imports = {
    '@core/sdk/client': { getNotifications: async () => ({ notifications: [] }) },
    '@vueuse/core': { useIntervalFn: (callback) => { tick = callback } },
    'primevue/usetoast': { useToast: () => ({ add: () => {} }) },
  }
  const { useNotificationPoller } = loadModule('../composables/notification/useNotificationPoller.ts', globals, imports)
  const scope = vue.effectScope()
  scope.run(() => useNotificationPoller())
  t.after(() => scope.stop())
  return {
    state,
    pollError,
    accessChecks,
    tick: () => tick(),
    fetches: () => counts.fetches,
    rechecks: () => counts.rechecks,
    queryEnabled: () => vue.toValue(queryOptions.enabled),
  }
}

test('the poller checks user access to the notification service', (t) => {
  const { accessChecks } = startPoller(t)

  assert.deepEqual(accessChecks, [{ permissionTemplate: NOTIFICATION_SERVICE, requiredLevel: 'user' }])
})

test('a user without notification access is never polled', (t) => {
  const poller = startPoller(t, { canAccess: false })

  poller.tick()
  poller.tick()

  assert.equal(poller.fetches(), 0)
  assert.equal(poller.queryEnabled(), false)
})

test('a user with notification access is polled on every interval', (t) => {
  const poller = startPoller(t, { canAccess: true })

  poller.tick()
  poller.tick()

  assert.equal(poller.fetches(), 2)
  assert.equal(poller.queryEnabled(), true)
})

test('polling starts once access is confirmed', (t) => {
  const poller = startPoller(t, { canAccess: false })

  poller.tick()
  poller.state.canAccess.value = true
  poller.tick()

  assert.equal(poller.fetches(), 1)
  assert.equal(poller.queryEnabled(), true)
})

test('polling stops when access is withdrawn', (t) => {
  const poller = startPoller(t, { canAccess: true })

  poller.tick()
  poller.state.canAccess.value = false
  poller.tick()

  assert.equal(poller.fetches(), 1)
  assert.equal(poller.queryEnabled(), false)
})

test('nothing is polled before the tenant is ready', (t) => {
  const poller = startPoller(t, { tenantReady: false, canAccess: true })

  poller.tick()

  assert.equal(poller.fetches(), 0)
  assert.equal(poller.queryEnabled(), false)
})

test('a refused poll checks the access again', async (t) => {
  const poller = startPoller(t, { canAccess: true })

  poller.pollError.value = new FetchError(403)
  await vue.nextTick()

  assert.equal(poller.rechecks(), 1)
})

test('any other failure keeps the access answer', async (t) => {
  const poller = startPoller(t, { canAccess: true })

  poller.pollError.value = new FetchError(500)
  await vue.nextTick()
  poller.pollError.value = new TypeError('fetch failed')
  await vue.nextTick()
  poller.pollError.value = null
  await vue.nextTick()

  assert.equal(poller.rechecks(), 0)
})
