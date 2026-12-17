<template>
  <slot
    v-if="canAccess"
    :access-level="accessLevel"
  />
  <slot
    v-else-if="!accessIsLoading"
    name="fallback"
    :access-level="accessLevel"
  />
</template>

<script setup lang="ts">
import type { RequiredAccessLevel } from '@core/composables/access/useCanAccess'
import type { AccessMatrixLevel } from '@core/sdk/client'

/**
 * Renders its content only when the user has at least `level` access to `permission`, and `#fallback` (e.g. a
 * read-only or disabled variant) when they do not. Unlike `v-can`, content it leaves out never mounts, so it makes no
 * requests the user would be refused. Nothing is rendered until the answer arrives, and nothing, not even `#fallback`,
 * while `permission` is undefined: it stands for a template whose parts, such as a route parameter, are not known yet,
 * and a fallback shown then would flash before the real content.
 */
const props = withDefaults(
  defineProps<{
    permission?: string
    level?: RequiredAccessLevel
  }>(),
  {
    permission: undefined,
    level: 'user',
  },
)

defineSlots<{
  default?: (props: { accessLevel: AccessMatrixLevel | undefined }) => unknown
  fallback?: (props: { accessLevel: AccessMatrixLevel | undefined }) => unknown
}>()

const { accessLevel, canAccess, accessIsLoading } = useCanAccess(() => props.permission, () => props.level)
</script>
