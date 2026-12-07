<template>
  <div class="content">
    <FormKit
      :id="formId"
      v-model="data"
      :type="embedded ? 'group' : 'form'"
      :actions="!embedded"
      :submit-label="props.submitLabel ?? t('common.actions.save')"
      :submit-attrs="{
        inputClass: 'p-button p-component w-full',
      }"
      :config="{
        validationVisibility: 'blur',
      }"
      @submit="submitHandler"
      @node="trackValidity"
    >
      <FormKitSchema
        :schema="schema"
        :data="{ ...data }"
      />

      <!-- Render repeaters separately (not supported by FormKit standard) -->
      <FormKitRepeater
        v-for="rep in visibleRepeaters"
        :key="rep.path"
        :model-value="getRepeaterData(rep.path)"
        :name="rep.name"
        :label="rep.label"
        :help="rep.help"
        :add-label="rep.addLabel"
        :children-schema="rep.childrenSchema"
        :default-item="rep.defaultItem"
        :min="rep.min"
        :max="rep.max"
        @update:model-value="setRepeaterData(rep.path, $event)"
      />

      <!-- Inside the form so it lands above the submit button, which FormKit renders last. -->
      <slot name="before-submit" />
    </FormKit>
  </div>
</template>

<script setup lang="ts">
import {
  buildFormKitSchema,
  extractRepeaterConfigs,
  getNestedValue,
  isRepeaterEnabled,
  hydrateFormData,
  serializeFormData,
  setNestedValue,
  type FormElement,
  type RepeaterConfig,
} from '@core/composables/form/useFormKitTransform'
import { cloneDeep } from 'lodash-es'

import type { FormKitNode, FormKitSchemaDefinition } from '@formkit/core'

const { t, locale } = useI18n()
const formId = useId()

// Fields with a known platform issue, keyed by the backend element id. Frontend-only on
// purpose: the notice is temporary and carries no config semantics, so it stays out of the
// agent's form schema. Drop the entry once the underlying issue is fixed.
const FIELD_WARNING_KEYS: Record<string, string> = {
  org_memory: 'form.warnings.org_memory_performance',
}

const props = defineProps<{
  form: FormElement[]
  initialData?: Record<string, unknown>
  // Every caller so far is saving a configuration; the incident form is sending a report.
  submitLabel?: string
  embedded?: boolean
}>()

// FormKit mutates its model; keep those changes out of cached API responses.
function hydrate(raw: Record<string, unknown>): Record<string, unknown> {
  return hydrateFormData(cloneDeep(raw), props.form)
}

const data = ref<Record<string, unknown>>(hydrate(props.initialData || {}))

// Seed once: refetches replace initialData, and reapplying it would reset edits and trigger
// FormKit's write-backs again. Remount the component to reset the form explicitly.
let formSeeded = !!(props.initialData && Object.keys(props.initialData).length > 0)

watch(() => props.initialData, (newData) => {
  if (formSeeded) return
  if (newData && Object.keys(newData).length > 0) {
    data.value = hydrate(newData)
    formSeeded = true
  }
})

const emit = defineEmits<{
  submit: [Record<string, unknown>]
  change: [Record<string, unknown>]
  valid: [boolean]
}>()

watch(data, () => {
  if (props.embedded) emit('change', serializeFormData(data.value, props.form))
}, { deep: true })

function trackValidity(node: FormKitNode) {
  const stop = watch(
    () => [node.context?.state.valid, node.context?.state.settled],
    ([valid, settled]) => emit('valid', Boolean(valid && settled)),
    { immediate: true },
  )
  onBeforeUnmount(stop)
}

function createLabelPattern(): RegExp {
  const keys = Object.keys(data.value)
  if (keys.length === 0) return /(?!)/ // Never matches
  return new RegExp(keys.map(key => `\\$${key.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`).join('|'), 'g')
}

function replaceLabelVariables(label: string): string {
  const pattern = createLabelPattern()
  return label.replace(pattern, (match: string) => {
    const key = match.substring(1)
    return (data.value[key] as string) || match
  })
}

function fieldWarning(element: FormElement): string | undefined {
  const warningKey = FIELD_WARNING_KEYS[element.id as string]
  return warningKey ? t(warningKey) : undefined
}

const schema = computed<FormKitSchemaDefinition>(() => {
  return buildFormKitSchema(props.form, {
    locale: locale.value,
    labelTransform: replaceLabelVariables,
    fieldWarning,
  })
})

const repeaterElements = computed<RepeaterConfig[]>(() => {
  return extractRepeaterConfigs(props.form, locale.value)
})

const visibleRepeaters = computed(() => repeaterElements.value.filter(rep => isRepeaterEnabled(rep, data.value)))

function getRepeaterData(path: string): Record<string, unknown>[] {
  return getNestedValue(data.value, path)
}

function setRepeaterData(path: string, value: Record<string, unknown>[]): void {
  setNestedValue(data.value, path, value)
}

async function submitHandler() {
  emit('submit', serializeFormData(data.value, props.form))
}
</script>

<style scoped>
.content {
  @apply font-light text-xs
}

.content :deep(form) {
  @apply gap-6;
}

.content :deep(.formkit-help) {
  @apply text-xs font-light text-surface-500 dark:text-surface-400;
}

.content :deep(.formkit-outer) {
  @apply pt-3 pb-1;
}

.content :deep(.formkit-field-warning) {
  @apply flex items-start gap-1.5 pb-1 text-xs text-amber-600 dark:text-amber-400;
}

.content :deep(.formkit-group-fieldset) {
  @apply border border-surface-300 dark:border-surface-600 rounded-lg p-4 mb-4;
}

.content :deep(.formkit-group-fieldset legend) {
  @apply text-sm font-semibold px-2 text-surface-700 dark:text-surface-300;
}

.content :deep(.formkit-group-fieldset .formkit-group-fieldset) {
  @apply ml-2 mt-2;
}

.content :deep(.formkit-slider-value-input) {
  @apply w-20;
}

.content :deep(.formkit-slider-value-input .p-inputnumber-input) {
  @apply text-center text-sm;
}
</style>
