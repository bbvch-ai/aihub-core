<template>
  <div class="flex flex-col gap-1">
    <label
      :for="inputId"
      class="text-sm font-medium"
    >
      {{ label }}
    </label>
    <div class="flex items-center gap-2">
      <!-- As tall as the text field, so the picker is not mistaken for a decoration. -->
      <ColorPicker
        v-model="pickerValue"
        v-tooltip.top="t('tenant_admin.branding.pick_color')"
        format="hex"
        :aria-label="label"
        :pt="{ preview: { class: '!size-[2.65rem] !rounded-lg !border !border-surface-300 dark:!border-surface-600' } }"
      />
      <InputText
        :id="inputId"
        v-model="model"
        :placeholder="t('tenant_admin.branding.platform_default')"
        :invalid="!isValid"
        maxlength="7"
        class="w-40 font-mono"
      />
      <Button
        v-if="model"
        type="button"
        :label="t('tenant_admin.branding.use_default')"
        severity="secondary"
        variant="text"
        size="small"
        @click="model = ''"
      />
    </div>
    <small
      v-if="!isValid"
      class="text-red-500"
    >
      {{ t('tenant_admin.branding.invalid_color') }}
    </small>
    <small
      v-else
      class="text-surface-500 dark:text-surface-400"
    >
      {{ help }}
    </small>
  </div>
</template>

<script setup lang="ts">
import type { BrandingTextField } from '~/utils/tenantBrandingDraft'

// The platform's primary and highlight colour in light mode (stone 950), shown while the field is left at the default.
const PLATFORM_COLOR = '0c0a09'

const props = defineProps<{
  field: Extract<BrandingTextField, 'primary_color' | 'accent_color'>
  label: string
  help: string
}>()

const model = defineModel<string>({ required: true })

const { t } = useI18n()

const inputId = computed(() => `branding_${props.field}`)
const isValid = computed(() => brandingFieldIsValid(props.field, model.value))

// The picker reads and writes hex without the '#'. While the text is half typed it keeps the last valid colour, and an
// empty field shows the platform's.
const lastValidHex = ref<string>(PLATFORM_COLOR)
watch(model, (text) => {
  const value = text.trim()
  if (!value) lastValidHex.value = PLATFORM_COLOR
  else if (isValid.value) lastValidHex.value = value.slice(1).toLowerCase()
}, { immediate: true })

const pickerValue = computed({
  get: () => lastValidHex.value,
  set: (hex: string) => {
    model.value = `#${hex.toLowerCase()}`
  },
})
</script>
