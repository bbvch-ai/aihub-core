<template>
  <div class="flex flex-col gap-1">
    <span class="text-sm font-medium">{{ label }}</span>
    <div class="flex items-center gap-4">
      <div class="flex h-16 w-28 shrink-0 items-center justify-center rounded-lg border border-surface-200 bg-surface-50 p-2 dark:border-surface-700 dark:bg-surface-950">
        <img
          :src="imageUrl"
          :alt="label"
          class="max-h-full max-w-full object-contain"
        >
      </div>
      <div class="flex min-w-0 flex-col items-start gap-1">
        <div class="flex flex-wrap items-center gap-2">
          <!-- `auto` with `custom-upload` only hands the chosen file to the draft and readies the picker for the next
               one: nothing is sent before Save. -->
          <FileUpload
            mode="basic"
            auto
            custom-upload
            :accept="rules.accept"
            :max-file-size="rules.maxBytes"
            :invalid-file-type-message="t('tenant_admin.branding.image_invalid_type')"
            :invalid-file-size-message="t('tenant_admin.branding.image_too_large', { size: maxKilobytes })"
            :choose-label="t('tenant_admin.branding.choose_image')"
            @uploader="onChosen"
          />
          <Button
            v-if="showsOwnImage"
            type="button"
            :label="t('tenant_admin.branding.use_default')"
            severity="secondary"
            variant="text"
            size="small"
            @click="model = hasSavedImage ? 'remove' : 'keep'"
          />
        </div>
        <small class="max-w-full truncate text-surface-500 dark:text-surface-400">{{ stateText }}</small>
      </div>
    </div>
    <small class="text-surface-500 dark:text-surface-400">{{ help }}</small>
  </div>
</template>

<script setup lang="ts">
import type { FileUploadUploaderEvent } from 'primevue/fileupload'
import type { BrandingImageSlot } from '~/sdk/client'
import type { BrandingImageChange } from '~/utils/tenantBrandingDraft'

// Mirrors BrandingImageSlot in packages/core. The API checks again and has the last word; this answers at once and
// keeps a file it would refuse out of the draft.
const IMAGE_RULES: Record<BrandingImageSlot, { accept: string, maxBytes: number }> = {
  logo: { accept: 'image/png,image/jpeg,image/webp', maxBytes: 512 * 1024 },
  favicon: { accept: 'image/png,image/x-icon,.ico', maxBytes: 128 * 1024 },
}

const props = defineProps<{
  imageSlot: BrandingImageSlot
  imageUrl: string
  hasSavedImage: boolean
  label: string
  help: string
}>()

const model = defineModel<BrandingImageChange>({ required: true })

const { t } = useI18n()

const rules = computed(() => IMAGE_RULES[props.imageSlot])
const maxKilobytes = computed(() => rules.value.maxBytes / 1024)

const showsOwnImage = computed(() => model.value instanceof File || (model.value === 'keep' && props.hasSavedImage))

const stateText = computed(() => {
  if (model.value instanceof File) return t('tenant_admin.branding.image_chosen', { name: model.value.name })
  if (model.value === 'remove') return t('tenant_admin.branding.image_removed')
  return props.hasSavedImage ? t('tenant_admin.branding.image_saved') : t('tenant_admin.branding.platform_default')
})

const onChosen = (event: FileUploadUploaderEvent) => {
  const file = Array.isArray(event.files) ? event.files[0] : event.files
  if (file) model.value = file
}
</script>
