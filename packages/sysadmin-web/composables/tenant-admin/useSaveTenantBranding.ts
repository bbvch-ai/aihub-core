import type { BrandingImageChange, TenantBrandingDraft } from '~/utils/tenantBrandingDraft'

import {
  BrandingImageSlot,
  deleteTenantBrandingImage,
  updateTenantBranding,
  uploadTenantBrandingImage,
  type BrandingDto,
} from '~/sdk/client'

async function applyImageChange(tenantId: string, slot: BrandingImageSlot, change: BrandingImageChange): Promise<void> {
  if (change === 'keep') return
  const path = { tenant_id: tenantId, slot }
  if (change === 'remove') await deleteTenantBrandingImage({ composable: '$fetch', path })
  else await uploadTenantBrandingImage({ composable: '$fetch', path, body: { file: change } })
}

/** Stores a branding draft: its image changes first, then all four text values, a cleared one as the default. */
export const useSaveTenantBranding = defineMutation(() => {
  const queryCache = useQueryCache()

  const { mutateAsync: saveTenantBranding, isLoading: isSaving } = useMutation({
    // Images go first because they are what the API is likeliest to refuse, and a refusal then stops the rest.
    mutation: async ({ tenantId, draft }: { tenantId: string, draft: TenantBrandingDraft }): Promise<BrandingDto> => {
      await applyImageChange(tenantId, BrandingImageSlot.LOGO, draft.logo)
      await applyImageChange(tenantId, BrandingImageSlot.FAVICON, draft.favicon)
      return await updateTenantBranding({
        composable: '$fetch',
        path: { tenant_id: tenantId },
        body: brandingValuesFrom(draft),
      })
    },
    onSuccess: (branding, { tenantId }) => queryCache.setQueryData(['admin-tenant-branding', tenantId], branding),
    // An image may already be stored when a later step is refused, so the page compares against a fresh copy.
    onError: (_error, { tenantId }) => queryCache.invalidateQueries({ key: ['admin-tenant-branding', tenantId] }),
    // The login page inherited from the web layer shows the startup tenant's branding, which may be this one.
    onSettled: () => queryCache.invalidateQueries({ key: ['branding', 'default'] }),
  })
  return { saveTenantBranding, isSaving }
})
