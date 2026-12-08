<template>
  <!-- Capture phase, so the ceiling refuses a digit before PrimeVue's own keypress and paste handlers insert it. -->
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
 * The library's FormKit number input, refusing typed and pasted digits that would pass its maximum. PrimeVue only
 * clamps to `max` once the field loses focus, so without this a field displays values it will never accept.
 */
const props = defineProps<{
  context: FormKitFrameworkContext & { max?: number, locale?: string, maxFractionDigits?: number }
}>()

const { onKeypress, onPaste } = useNumberInputCeiling({
  maximum: () => props.context.max,
  locale: () => props.context.locale,
  maxFractionDigits: () => props.context.maxFractionDigits,
})
</script>
