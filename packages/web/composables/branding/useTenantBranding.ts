import { getTenantBranding } from '@core/sdk/client'
import { minutesToMilliseconds } from 'date-fns'

import type { MaybeRefOrGetter } from 'vue'

/**
 * The branding of a tenant, the one in the route unless the caller names another. Only members may read it, so it is
 * never asked for before login, and a caller that names the tenant says when the user is known to belong to it.
 *
 * Not a `defineQuery`: that runs outside any component, where `useRoute()` is the route on screen, while a layout that
 * replaces the error page already gets the route it is heading to. Keyed on the screen's route, the layout read the
 * no-tenant entry, holding whichever branding the query showed before, until the page arrived.
 */
export function useTenantBranding(
  tenantId: MaybeRefOrGetter<string | undefined> = useTenant().tenantId,
  enabled: MaybeRefOrGetter<boolean> = () => Boolean(toValue(tenantId)),
) {
  const { data: tenantBranding } = useQuery({
    key: () => ['tenant', toValue(tenantId) ?? '', 'branding'],
    enabled,
    staleTime: minutesToMilliseconds(5),
    query: async () => {
      // Read once: the route may have moved to another tenant by the time the answer arrives.
      const requestedTenantId = toValue(tenantId)!
      const branding = await getTenantBranding({ composable: '$fetch', path: { tenant_id: requestedTenantId } })
      cacheBranding(`tenant:${requestedTenantId}`, branding)
      return branding
    },
    // Until the fresh copy arrives, the tenant's last known branding, or else the one already showing: falling back
    // to the platform look would flash it on every reload and tenant switch.
    placeholderData: previousData => readCachedBranding(`tenant:${toValue(tenantId)}`) ?? previousData,
  })
  return { tenantBranding }
}
