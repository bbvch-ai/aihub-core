import { getTenantBranding } from '@core/sdk/client'
import { minutesToMilliseconds } from 'date-fns'

/**
 * The branding of the tenant in the route. Only members may read it, so it is never asked for before login.
 *
 * Not a `defineQuery`: that runs outside any component, where `useRoute()` is the route on screen, while a layout that
 * replaces the error page already gets the route it is heading to. Keyed on the screen's route, the layout read the
 * no-tenant entry, holding whichever branding the query showed before, until the page arrived.
 */
export function useTenantBranding() {
  const { tenantId } = useTenant()
  const { data: tenantBranding, isPending: tenantBrandingIsLoading } = useQuery({
    key: () => ['tenant', tenantId.value ?? '', 'branding'],
    enabled: useTenantReady(),
    staleTime: minutesToMilliseconds(5),
    query: async () => {
      // Read once: the route may have moved to another tenant by the time the answer arrives.
      const requestedTenantId = tenantId.value!
      const branding = await getTenantBranding({ composable: '$fetch', path: { tenant_id: requestedTenantId } })
      cacheBranding(`tenant:${requestedTenantId}`, branding)
      return branding
    },
    // Until the fresh copy arrives, the tenant's last known branding, or else the one already showing: falling back
    // to the platform look would flash it on every reload and tenant switch.
    placeholderData: previousData => readCachedBranding(`tenant:${tenantId.value}`) ?? previousData,
  })
  return { tenantBranding, tenantBrandingIsLoading }
}
