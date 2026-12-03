import type { MaybeRefOrGetter } from 'vue'
import type { BrandingDto } from '~/sdk/client'
import type { BrandingImageChange, TenantBrandingDraft } from '~/utils/tenantBrandingDraft'

const chosenFile = (change: BrandingImageChange): File | undefined => (change instanceof File ? change : undefined)

/**
 * The logo and favicon a draft would show: a chosen file before it is uploaded, otherwise the saved image, otherwise
 * the platform's own.
 */
export function useBrandingDraftImages(
  draft: MaybeRefOrGetter<TenantBrandingDraft>,
  saved: MaybeRefOrGetter<BrandingDto>,
) {
  const stored = useResolvedBranding(() => ({
    logo_image_id: toValue(draft).logo === 'keep' ? toValue(saved).logo_image_id : null,
    favicon_image_id: toValue(draft).favicon === 'keep' ? toValue(saved).favicon_image_id : null,
  }))
  const chosenLogoUrl = useObjectUrl(() => chosenFile(toValue(draft).logo))
  const chosenFaviconUrl = useObjectUrl(() => chosenFile(toValue(draft).favicon))

  return {
    logoUrl: computed(() => chosenLogoUrl.value ?? stored.logoUrl.value),
    faviconUrl: computed(() => chosenFaviconUrl.value ?? stored.faviconUrl.value),
  }
}
