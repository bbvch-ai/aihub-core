import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

import ts from 'typescript'
import * as vue from 'vue'

/**
 * Loads the `v-can` plugin with `useCanAccess` answering from `granted`, a reactive set of `<level>:<template>`
 * entries. The directive only touches `element.style.display`, so a plain object stands in for the element.
 */
function loadCanDirective(t) {
  const source = readFileSync(new URL('../plugins/can-directive.client.ts', import.meta.url), 'utf8')
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText
  const granted = vue.reactive(new Set())
  const checked = []
  const globals = {
    defineNuxtPlugin: plugin => plugin,
    shallowRef: vue.shallowRef,
    effectScope: vue.effectScope,
    watchEffect: vue.watchEffect,
    useCanAccess: (permissionTemplate, requiredLevel) => ({
      canAccess: vue.computed(() => {
        checked.push(`${requiredLevel}:${vue.toValue(permissionTemplate)}`)
        return granted.has(`${requiredLevel}:${vue.toValue(permissionTemplate)}`)
      }),
    }),
  }
  const module = { exports: {} }
  // eslint-disable-next-line sonarjs/code-eval -- Executes only the compiled repository plugin, with fixed test fixtures.
  new Function('require', 'module', 'exports', ...Object.keys(globals), code)((name) => {
    assert.fail(`Unexpected import: ${name}`)
  }, module, module.exports, ...Object.values(globals))

  const directives = {}
  module.exports.default({
    runWithContext: run => run(),
    vueApp: { directive: (name, definition) => { directives[name] = definition } },
  })
  const mounted = new Set()
  t.after(() => mounted.forEach(element => directives.can.beforeUnmount(element)))
  const mount = (value, modifiers = {}, display = '') => {
    const element = { style: { display } }
    directives.can.beforeMount(element, { value, modifiers })
    mounted.add(element)
    return element
  }
  const unmount = (element) => {
    directives.can.beforeUnmount(element)
    mounted.delete(element)
  }
  return { vCan: directives.can, granted, checked, mount, unmount }
}

test('an element stays hidden until access arrives, then shows with its own display', async (t) => {
  const { granted, mount } = loadCanDirective(t)
  const element = mount('aihub.user.service.knowledge', {}, 'flex')

  assert.equal(element.style.display, 'none')

  granted.add('user:aihub.user.service.knowledge')
  await vue.nextTick()
  assert.equal(element.style.display, 'flex')
})

test('the admin modifier asks for admin access', (t) => {
  const { checked, mount } = loadCanDirective(t)

  mount('aihub.admin.knowledge', { admin: true })

  assert.deepEqual(checked, ['admin:aihub.admin.knowledge'])
})

test('a re-render that rewrites the style does not reveal a hidden element', (t) => {
  const { vCan, mount } = loadCanDirective(t)
  const element = mount('aihub.admin.knowledge', { admin: true })

  element.style.display = 'block'
  vCan.updated(element, { value: 'aihub.admin.knowledge', modifiers: { admin: true } })

  assert.equal(element.style.display, 'none')
})

test('a display set by a re-render while hidden is the one used once access arrives', async (t) => {
  const { vCan, granted, mount } = loadCanDirective(t)
  const element = mount('aihub.admin.knowledge', { admin: true })

  element.style.display = 'grid'
  vCan.updated(element, { value: 'aihub.admin.knowledge', modifiers: { admin: true } })
  granted.add('admin:aihub.admin.knowledge')
  await vue.nextTick()

  assert.equal(element.style.display, 'grid')
})

test('a new template is checked when the bound value changes', async (t) => {
  const { vCan, granted, mount } = loadCanDirective(t)
  granted.add('user:aihub.user.service.knowledge')
  const element = mount('aihub.user.service.knowledge')
  assert.equal(element.style.display, '')

  vCan.updated(element, { value: 'aihub.user.service.role', modifiers: {} })
  await vue.nextTick()

  assert.equal(element.style.display, 'none')
})

test('an unmounted element is no longer updated', async (t) => {
  const { granted, mount, unmount } = loadCanDirective(t)
  const element = mount('aihub.user.service.knowledge')

  unmount(element)
  granted.add('user:aihub.user.service.knowledge')
  await vue.nextTick()

  assert.equal(element.style.display, 'none')
})
