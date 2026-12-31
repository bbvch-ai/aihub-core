import type { ComputedRef, Directive, EffectScope, ShallowRef } from 'vue'

type CanDirective = Directive<HTMLElement, string | undefined, 'admin'>

interface AccessCheck {
  scope: EffectScope
  permissionTemplate: ShallowRef<string | undefined>
  canAccess: ComputedRef<boolean>
  visibleDisplay: string
}

// Vue keeps `v-show`'s display through a re-render's style patch, but not a custom directive's, so the display is
// applied again after every update. A display the element's own style sets is kept for when it is shown.
const applyAccess = (element: HTMLElement, accessCheck: AccessCheck): void => {
  if (element.style.display !== 'none') accessCheck.visibleDisplay = element.style.display
  element.style.display = accessCheck.canAccess.value ? accessCheck.visibleDisplay : 'none'
}

/**
 * Registers `v-can`, which hides an element unless the user has at least user access to a permission template
 * (`v-can.admin` for admin access). It hides like `v-show`, so components inside it still mount and fetch: use
 * `<CanAccess>` when they would call an API the user cannot reach. Do not combine it with `v-show`.
 *
 * A directive has no setup context, so each element runs `useCanAccess` in its own effect scope inside the app's
 * context, and stopping that scope releases the cached query when the element goes.
 */
export default defineNuxtPlugin((nuxtApp) => {
  const accessChecks = new WeakMap<HTMLElement, AccessCheck>()

  const vCan: CanDirective = {
    beforeMount(element, binding) {
      const permissionTemplate = shallowRef(binding.value)
      // Modifiers are fixed in the template, so after mount only the bound value can change.
      const requiredLevel = binding.modifiers.admin ? 'admin' : 'user'
      const scope = effectScope(true)

      nuxtApp.runWithContext(() => scope.run(() => {
        const { canAccess } = useCanAccess(permissionTemplate, requiredLevel)
        const accessCheck = { scope, permissionTemplate, canAccess, visibleDisplay: element.style.display }
        accessChecks.set(element, accessCheck)
        watchEffect(() => applyAccess(element, accessCheck))
      }))
    },
    updated(element, binding) {
      const accessCheck = accessChecks.get(element)!
      accessCheck.permissionTemplate.value = binding.value
      applyAccess(element, accessCheck)
    },
    beforeUnmount(element) {
      accessChecks.get(element)!.scope.stop()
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
