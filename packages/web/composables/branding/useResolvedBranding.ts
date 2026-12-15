import defaultFavicon from '@core/assets/images/favicon.png'
import defaultLogo from '@core/assets/images/logo.png'

import type { BrandingDto } from '@core/sdk/client'
import type { MaybeRefOrGetter } from 'vue'

export const DEFAULT_APP_TITLE = 'Swiss AI Hub'

/** A branding with the platform defaults filled in, so callers never deal with a missing logo or title. */
export function useResolvedBranding(branding: MaybeRefOrGetter<BrandingDto | undefined>) {
  const apiBaseUrl = (useRuntimeConfig().public.apiBaseUrl as string) || '/api/v1'
  const imageUrl = (imageId: string | null | undefined, fallback: string) =>
    imageId ? `${apiBaseUrl}/branding/images/${encodeURIComponent(imageId)}` : fallback

  const current = computed(() => toValue(branding))
  return {
    appTitle: computed(() => current.value?.app_title ?? DEFAULT_APP_TITLE),
    logoUrl: computed(() => imageUrl(current.value?.logo_image_id, defaultLogo)),
    faviconUrl: computed(() => imageUrl(current.value?.favicon_image_id, defaultFavicon)),
    accentColor: computed(() => current.value?.accent_color ?? null),
    isBranded: computed(() => Object.values(current.value ?? {}).some(value => value !== null && value !== undefined)),
  }
}
