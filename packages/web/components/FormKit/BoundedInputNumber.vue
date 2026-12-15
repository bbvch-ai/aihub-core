<template>
  <!-- Capture phase, so the ceiling clamps a digit before PrimeVue's own keypress and paste handlers insert it. -->
  <div
    @keypress.capture="onKeypress"
    @paste.capture="onPaste"
  >
    <PrimeInputNumber :context="context" />
  </div>
</template>

<script setup lang="ts">
import { PrimeInputNumber } from '@sfxcode/formkit-primevue/components'

import type { FormKitFrameworkContext } from '@formkit/core'

/**
 * The library's FormKit number input, setting itself to its maximum when a typed or pasted digit would pass it.
 * PrimeVue only clamps to `max` once the field loses focus, so without this a field displays values it will never
 * accept.
 */
const props = defineProps<{
  context: FormKitFrameworkContext & {
    max?: number
    locale?: string
    minFractionDigits?: number
    maxFractionDigits?: number
    useGrouping?: boolean
  }
}>()

const { onKeypress, onPaste } = useNumberInputCeiling({
  maximum: () => props.context.max,
  locale: () => props.context.locale,
  minFractionDigits: () => props.context.minFractionDigits,
  maxFractionDigits: () => props.context.maxFractionDigits,
  useGrouping: () => props.context.useGrouping,
  setValue: value => props.context.node.input(value),
})
</script>
