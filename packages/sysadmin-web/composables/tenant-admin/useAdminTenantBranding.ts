import { minutesToMilliseconds } from 'date-fns'

import type { MaybeRefOrGetter } from 'vue'

import { getTenantBranding } from '~/sdk/client'

/**
 * A tenant's saved branding as the sysadmin API returns it. A plain composable rather than a `defineQuery`: the tenant
 * comes from the calling page, because a `defineQuery` reading the route sees the page on screen, not the one loading.
 */
export function useAdminTenantBranding(tenantId: MaybeRefOrGetter<string>) {
  const { data: branding, isPending: brandingIsLoading, error: brandingError } = useQuery({
    key: () => ['admin-tenant-branding', toValue(tenantId)],
    staleTime: minutesToMilliseconds(5),
    query: async () => await getTenantBranding({ composable: '$fetch', path: { tenant_id: toValue(tenantId) } }),
  })
  return { branding, brandingIsLoading, brandingError }
}
