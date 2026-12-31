import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

import ts from 'typescript'

function loadAccessLevelBatcher() {
  const source = readFileSync(new URL('../utils/accessLevelBatcher.ts', import.meta.url), 'utf8')
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText
  const module = { exports: {} }
  // eslint-disable-next-line sonarjs/code-eval -- Executes only the compiled repository module, with fixed test fixtures.
  new Function('require', 'module', 'exports', code)((name) => {
    assert.fail(`Unexpected import: ${name}`)
  }, module, module.exports)
  return module.exports.AccessLevelBatcher
}

const AccessLevelBatcher = loadAccessLevelBatcher()

class FetchError extends Error {
  constructor(statusCode) {
    super(`HTTP ${statusCode}`)
    this.statusCode = statusCode
  }
}

const MALFORMED = 'aihub.user.knowledge.{bucket_id}'

/** Answers like the API: 'user' for every template, a 422 for a request naming a malformed one. */
function fakeApi({ failWith } = {}) {
  const calls = []
  const resolveAccessLevels = async (tenantId, permissionTemplates) => {
    calls.push({ tenantId, permissionTemplates: [...permissionTemplates] })
    if (failWith) throw new FetchError(failWith)
    if (permissionTemplates.includes(MALFORMED)) throw new FetchError(422)
    return Object.fromEntries(permissionTemplates.map(permissionTemplate => [permissionTemplate, 'user']))
  }
  return { calls, resolveAccessLevels }
}

const nextTask = () => new Promise(resolve => setTimeout(resolve, 0))

test('checks asked for in the same task cost one request, and a repeated template is sent once', async () => {
  const api = fakeApi()
  const batcher = new AccessLevelBatcher(api.resolveAccessLevels)

  const levels = await Promise.all([
    batcher.resolve('tenant-a', 'aihub.user.service.knowledge'),
    batcher.resolve('tenant-a', 'aihub.user.agent.?>'),
    batcher.resolve('tenant-a', 'aihub.user.service.knowledge'),
  ])

  assert.deepEqual(levels, ['user', 'user', 'user'])
  assert.deepEqual(api.calls, [{ tenantId: 'tenant-a', permissionTemplates: ['aihub.user.service.knowledge', 'aihub.user.agent.?>'] }])
})

test('a check asked for after the request went out is sent in a request of its own', async () => {
  const api = fakeApi()
  const batcher = new AccessLevelBatcher(api.resolveAccessLevels)

  const first = batcher.resolve('tenant-a', 'aihub.user.service.knowledge')
  await nextTask()
  const second = batcher.resolve('tenant-a', 'aihub.user.agent.?>')

  assert.deepEqual(await Promise.all([first, second]), ['user', 'user'])
  assert.equal(api.calls.length, 2)
})

test('checks for two tenants go out as one request each', async () => {
  const api = fakeApi()
  const batcher = new AccessLevelBatcher(api.resolveAccessLevels)

  await Promise.all([
    batcher.resolve('tenant-a', 'aihub.user.service.knowledge'),
    batcher.resolve('tenant-b', 'aihub.user.service.knowledge'),
  ])

  assert.deepEqual(
    api.calls.map(call => call.tenantId).sort((left, right) => left.localeCompare(right)),
    ['tenant-a', 'tenant-b'],
  )
})

test('more templates than the API accepts at once are split into requests of at most 100', async () => {
  const api = fakeApi()
  const batcher = new AccessLevelBatcher(api.resolveAccessLevels)
  const permissionTemplates = Array.from({ length: 150 }, (_, index) => `aihub.user.agent.RAGAgent.bot-${index}`)

  await Promise.all(permissionTemplates.map(permissionTemplate => batcher.resolve('tenant-a', permissionTemplate)))

  assert.deepEqual(api.calls.map(call => call.permissionTemplates.length), [100, 50])
  assert.deepEqual(api.calls.flatMap(call => call.permissionTemplates), permissionTemplates)
})

test('a malformed template fails only its own check, not the others sent with it', async () => {
  const api = fakeApi()
  const batcher = new AccessLevelBatcher(api.resolveAccessLevels)

  const [valid, malformed] = await Promise.allSettled([
    batcher.resolve('tenant-a', 'aihub.user.service.knowledge'),
    batcher.resolve('tenant-a', MALFORMED),
  ])

  assert.deepEqual(valid, { status: 'fulfilled', value: 'user' })
  assert.equal(malformed.status, 'rejected')
  assert.equal(malformed.reason.statusCode, 422)
  assert.deepEqual(api.calls.map(call => call.permissionTemplates), [
    ['aihub.user.service.knowledge', MALFORMED],
    ['aihub.user.service.knowledge'],
    [MALFORMED],
  ])
})

test('any other failure fails every check in the request without asking again', async () => {
  const api = fakeApi({ failWith: 500 })
  const batcher = new AccessLevelBatcher(api.resolveAccessLevels)

  const results = await Promise.allSettled([
    batcher.resolve('tenant-a', 'aihub.user.service.knowledge'),
    batcher.resolve('tenant-a', 'aihub.user.agent.?>'),
  ])

  assert.deepEqual(results.map(result => result.reason?.statusCode), [500, 500])
  assert.equal(api.calls.length, 1)
})

test('a template the API did not answer fails instead of resolving to nothing', async () => {
  const batcher = new AccessLevelBatcher(async () => ({}))

  await assert.rejects(batcher.resolve('tenant-a', 'aihub.user.service.knowledge'), /no access level/)
})
