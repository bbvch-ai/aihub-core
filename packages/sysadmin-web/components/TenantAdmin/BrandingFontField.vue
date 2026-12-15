<template>
  <div class="flex flex-col gap-1">
    <label
      for="branding_font_family"
      class="text-sm font-medium"
    >
      {{ t('tenant_admin.branding.font_family') }}
    </label>
    <AutoComplete
      v-model="model"
      input-id="branding_font_family"
      :suggestions="suggestions"
      dropdown
      fluid
      :show-empty-message="false"
      :placeholder="t('tenant_admin.branding.platform_default')"
      :invalid="!isValid"
      @complete="suggest"
    >
      <template #option="{ option }">
        <span :style="{ fontFamily: brandingFontStack(option) }">{{ option }}</span>
      </template>
    </AutoComplete>
    <small
      v-if="!isValid"
      class="text-red-500"
    >
      {{ t('tenant_admin.branding.invalid_font_family') }}
    </small>
    <template v-else>
      <small class="text-surface-500 dark:text-surface-400">{{ t('tenant_admin.branding.font_family_help') }}</small>
      <small
        v-if="isMissingHere"
        class="text-amber-600 dark:text-amber-400"
      >
        {{ t('tenant_admin.branding.font_not_installed') }}
      </small>
    </template>
  </div>
</template>

<script setup lang="ts">
import type { AutoCompleteCompleteEvent } from 'primevue/autocomplete'

// Fonts that come with both Windows and macOS, so nearly every user has them. Any other installed font can be typed.
const COMMON_FONTS = ['Arial', 'Verdana', 'Tahoma', 'Trebuchet MS', 'Georgia', 'Times New Roman', 'Courier New']

const model = defineModel<string>({ required: true })

const { t } = useI18n()

const suggestions = ref<string[]>([])

const isValid = computed(() => brandingFieldIsValid('font_family', model.value))
// Checked on the sysadmin's own device, which is the one the preview is drawn on.
const isMissingHere = computed(() => isValid.value && Boolean(model.value.trim()) && !fontIsInstalled(model.value.trim()))

const suggest = (event: AutoCompleteCompleteEvent) => {
  const query = event.query.trim().toLowerCase()
  suggestions.value = COMMON_FONTS.filter(font => font.toLowerCase().includes(query))
}
</script>
