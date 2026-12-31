<template>
  <div
    class="flex flex-col gap-5"
    :style="previewStyle"
  >
    <section class="flex flex-col gap-2">
      <h3 class="text-sm font-medium text-surface-500 dark:text-surface-400">
        {{ t('tenant_admin.branding.preview.app') }}
      </h3>
      <div class="overflow-hidden rounded-xl border border-surface-200 dark:border-surface-700">
        <div class="flex items-end bg-surface-200 px-3 pt-2 dark:bg-surface-800">
          <div class="flex min-w-0 max-w-[16rem] items-center gap-2 rounded-t-lg bg-surface-50 px-3 py-1.5 text-xs dark:bg-surface-950">
            <img
              :src="faviconUrl"
              alt=""
              class="size-4 shrink-0 object-contain"
            >
            <span class="truncate">{{ appTitle }}</span>
          </div>
        </div>
        <div class="flex">
          <div class="flex w-10 shrink-0 flex-col items-center gap-2 bg-surface-50 pt-12 dark:bg-surface-950">
            <span class="flex size-7 items-center justify-center rounded-full bg-primary text-primary-contrast">
              <i class="pi pi-home text-xs" />
            </span>
            <span
              v-for="icon in ['pi-comments', 'pi-book']"
              :key="icon"
              class="flex size-7 items-center justify-center text-surface-950 dark:text-surface-50"
            >
              <i :class="['pi text-xs', icon]" />
            </span>
          </div>
          <div class="flex min-w-0 flex-1 flex-col">
            <div class="flex h-10 items-center justify-center bg-surface-50 dark:bg-surface-950">
              <img
                :src="logoUrl"
                :alt="appTitle"
                class="h-5 max-w-32 object-contain"
              >
            </div>
            <div class="flex flex-col gap-3 bg-white p-4 text-sm dark:bg-surface-900">
              <p class="font-semibold">
                {{ t('tenant_admin.branding.preview.heading') }}
              </p>
              <p class="text-surface-600 dark:text-surface-300">
                {{ t('tenant_admin.branding.preview.text') }}
                <span class="text-primary underline">{{ t('tenant_admin.branding.preview.link') }}</span>
              </p>
              <ul class="flex flex-col overflow-hidden rounded-lg border border-surface-200 dark:border-surface-700">
                <li
                  v-for="(item, index) in listItems"
                  :key="item"
                  class="px-3 py-1.5"
                  :class="{ 'bg-highlight': index === 1 }"
                >
                  {{ item }}
                </li>
              </ul>
              <span class="self-start rounded-md bg-primary px-3 py-1.5 text-primary-contrast">
                {{ t('tenant_admin.branding.preview.button') }}
              </span>
            </div>
          </div>
        </div>
      </div>
    </section>

    <section class="flex flex-col gap-2">
      <h3 class="text-sm font-medium text-surface-500 dark:text-surface-400">
        {{ t('tenant_admin.branding.preview.login') }}
      </h3>
      <div class="flex h-44 overflow-hidden rounded-xl border border-surface-200 text-xs dark:border-surface-700">
        <div
          class="flex w-3/5 items-center justify-center bg-neutral-950 p-4 text-center text-base text-surface-300"
          :style="accentPanelStyle"
        >
          {{ t('auth.login.tagline') }}
        </div>
        <div class="flex w-2/5 flex-col items-center justify-center gap-3 bg-zinc-900 p-3 text-center">
          <img
            :src="logoUrl"
            :alt="appTitle"
            class="max-h-10 w-12 object-contain"
          >
          <span class="text-white">{{ t('auth.login.welcome', { appTitle }) }}</span>
          <span class="rounded-md bg-white px-2 py-1 text-black">{{ t('auth.login.title') }}</span>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { DEFAULT_APP_TITLE } from '@core/composables/branding/useResolvedBranding'
import { brandingPresetOverrides, readableTextColor } from '@core/utils/brandingPreset'
import { kebabCase } from 'lodash-es'

import type { BrandingDto } from '~/sdk/client'
import type { BrandingTextField, TenantBrandingDraft } from '~/utils/tenantBrandingDraft'

type Tokens = Record<string, string>
type PresetOverrides = {
  semantic: { primary?: Tokens, colorScheme: Record<'light' | 'dark', { primary?: Tokens, highlight?: Tokens }> }
}

const props = defineProps<{
  draft: TenantBrandingDraft
  saved: BrandingDto
}>()

const { t } = useI18n()
const isDark = useDarkMode()

const listItems = computed(() => [1, 2, 3].map(number => t('tenant_admin.branding.preview.item', { number })))

// A half-typed colour or font shows the platform default rather than whatever it would parse to.
const shownValue = (field: BrandingTextField) =>
  brandingFieldIsValid(field, props.draft[field]) ? brandingValuesFrom(props.draft)[field] : null

const appTitle = computed(() => shownValue('app_title') ?? DEFAULT_APP_TITLE)
const primaryColor = computed(() => shownValue('primary_color'))
const accentColor = computed(() => shownValue('accent_color'))
const fontFamily = computed(() => shownValue('font_family'))

const { logoUrl, faviconUrl } = useBrandingDraftImages(() => props.draft, () => props.saved)

// `contrastColor` in the primary group is the theme's `--p-primary-contrast-color`.
const cssVariables = (group: string, tokens: Tokens | undefined) => Object.fromEntries(
  Object.entries(tokens ?? {}).map(([name, value]) => [`--p-${group}-${kebabCase(name)}`, value]),
)

// The sysadmin UI stays unbranded, so the draft's colours go onto the theme's variables for this box only. A colour
// left at the default inherits the page's own value, which is the platform's in the current colour scheme. Tailwind's
// `primary` and `highlight` classes read these variables; PrimeVue components resolve theirs at the root and would
// ignore them, which is why the mock below is plain markup.
const previewStyle = computed(() => {
  const { semantic } = brandingPresetOverrides({
    primary_color: primaryColor.value,
    accent_color: accentColor.value,
  }) as PresetOverrides
  const scheme = semantic.colorScheme[isDark.value ? 'dark' : 'light']
  return {
    ...cssVariables('primary', semantic.primary),
    ...cssVariables('primary', scheme.primary),
    ...cssVariables('highlight', scheme.highlight),
    fontFamily: fontFamily.value ? brandingFontStack(fontFamily.value) : undefined,
  }
})

const accentPanelStyle = computed(() =>
  accentColor.value ? { backgroundColor: accentColor.value, color: readableTextColor(accentColor.value) } : undefined,
)
</script>
