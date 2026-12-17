import type { Directive, EffectScope, ShallowRef } from 'vue'

type CanDirective = Directive<HTMLElement, string | undefined, 'admin'>

interface AccessCheck {
  scope: EffectScope
  permissionTemplate: ShallowRef<string | undefined>
}

/**
 * Registers `v-can`, which hides an element unless the user has at least user access to a permission template
 * (`v-can.admin` for admin access). It hides like `v-show`, so components inside it still mount and fetch: use
 * `<CanAccess>` when they would call an API the user cannot reach.
 *
 * A directive has no setup context, so each element runs `useCanAccess` in its own effect scope inside the app's
 * context, and stopping that scope releases the cached query when the element goes.
 */
export default defineNuxtPlugin((nuxtApp) => {
  const accessChecks = new WeakMap<HTMLElement, AccessCheck>()

  const vCan: CanDirective = {
    beforeMount(element, binding) {
      const permissionTemplate = shallowRef(binding.value)
      const requiredLevel = binding.modifiers.admin ? 'admin' : 'user'
      const visibleDisplay = element.style.display
      const scope = effectScope(true)
      accessChecks.set(element, { scope, permissionTemplate })

      nuxtApp.runWithContext(() => scope.run(() => {
        const { canAccess } = useCanAccess(permissionTemplate, requiredLevel)
        watchEffect(() => {
          element.style.display = canAccess.value ? visibleDisplay : 'none'
        })
      }))
    },
    updated(element, binding) {
      accessChecks.get(element)!.permissionTemplate.value = binding.value
    },
    beforeUnmount(element) {
      accessChecks.get(element)?.scope.stop()
      accessChecks.delete(element)
    },
  }

  nuxtApp.vueApp.directive('can', vCan)
})

declare module 'vue' {
  interface GlobalDirectives {
    vCan: CanDirective
  }
}
