<template>
  <div class="flex flex-col gap-5">
    <div class="flex flex-col gap-1">
      <label
        for="branding_app_title"
        class="text-sm font-medium"
      >
        {{ t('tenant_admin.branding.app_title') }}
      </label>
      <InputText
        id="branding_app_title"
        v-model="appTitle"
        :maxlength="BRANDING_TITLE_MAX_LENGTH"
        :placeholder="DEFAULT_APP_TITLE"
      />
      <small class="text-surface-500 dark:text-surface-400">{{ t('tenant_admin.branding.app_title_help') }}</small>
    </div>

    <TenantAdminBrandingColorField
      v-model="primaryColor"
      field="primary_color"
      :label="t('tenant_admin.branding.primary_color')"
      :help="t('tenant_admin.branding.primary_color_help')"
    />
    <TenantAdminBrandingColorField
      v-model="accentColor"
      field="accent_color"
      :label="t('tenant_admin.branding.accent_color')"
      :help="t('tenant_admin.branding.accent_color_help')"
    />

    <TenantAdminBrandingFontField v-model="fontFamily" />

    <TenantAdminBrandingImageField
      v-model="logo"
      :image-slot="BrandingImageSlot.LOGO"
      :image-url="logoUrl"
      :has-saved-image="Boolean(saved.logo_image_id)"
      :label="t('tenant_admin.branding.logo')"
      :help="t('tenant_admin.branding.logo_help')"
    />
    <TenantAdminBrandingImageField
      v-model="favicon"
      :image-slot="BrandingImageSlot.FAVICON"
      :image-url="faviconUrl"
      :has-saved-image="Boolean(saved.favicon_image_id)"
      :label="t('tenant_admin.branding.favicon')"
      :help="t('tenant_admin.branding.favicon_help')"
    />
  </div>
</template>

<script setup lang="ts">
import { DEFAULT_APP_TITLE } from '@core/composables/branding/useResolvedBranding'

import type { TenantBrandingDraft } from '~/utils/tenantBrandingDraft'

import { BrandingImageSlot, type BrandingDto } from '~/sdk/client'

const props = defineProps<{
  saved: BrandingDto
}>()

const draft = defineModel<TenantBrandingDraft>({ required: true })

const { t } = useI18n()

// Each field replaces the draft rather than changing it in place, so the page owns every change.
const draftField = <K extends keyof TenantBrandingDraft>(key: K) => computed({
  get: () => draft.value[key],
  set: (value: TenantBrandingDraft[K]) => {
    draft.value = { ...draft.value, [key]: value }
  },
})

const appTitle = draftField('app_title')
const primaryColor = draftField('primary_color')
const accentColor = draftField('accent_color')
const fontFamily = draftField('font_family')
const logo = draftField('logo')
const favicon = draftField('favicon')

const { logoUrl, faviconUrl } = useBrandingDraftImages(draft, () => props.saved)
</script>
