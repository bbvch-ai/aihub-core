import type { BrandingDto } from '@core/sdk/client'

/**
 * The branding `useApplyBranding` last put on the page. The error page keeps it, because an address that matches no
 * page has no tenant in its route; after a fresh load straight onto such an address it is still empty.
 */
export function useLastAppliedBranding() {
  return useState<BrandingDto | undefined>('aihub-last-applied-branding', () => undefined)
}
