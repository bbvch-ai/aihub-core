<template>
  <!-- Nothing in here may be positioned or create a stacking context (opacity, transform): the frozen label
       column is sticky without a z-index, so such a mark would paint over it while the tenant columns scroll
       beneath it. -->
  <span
    class="inline-flex min-h-6 min-w-6 items-center justify-center"
    aria-hidden="true"
  >
    <span
      class="inline-flex items-center justify-center"
      :class="mark.frame"
    ><i :class="mark.icon" /></span>
    <i
      v-if="blocked"
      :class="BLOCKED_MARK_ICON"
    />
  </span>
</template>

<script setup lang="ts">
import type { AccessMatrixLevel } from '~/sdk/client'

import { accessMatrixMark, BLOCKED_MARK_ICON } from '~/composables/access-matrix/useAccessMatrixTree'

const props = withDefaults(defineProps<{
  level: AccessMatrixLevel
  ruleLevel?: AccessMatrixLevel
  blocked?: boolean
}>(), {
  ruleLevel: undefined,
  blocked: false,
})

const mark = computed(() => accessMatrixMark(props.level, props.ruleLevel ?? props.level, props.blocked))
</script>
