import { getTenantBranding } from '@core/sdk/client'
import { minutesToMilliseconds } from 'date-fns'

/** The branding of the tenant in the route. Only members may read it, so it is never asked for before login. */
export const useTenantBranding = defineQuery(() => {
  const { tenantId } = useTenant()
  const { data: tenantBranding } = useQuery({
    key: () => ['tenant', tenantId.value ?? '', 'branding'],
    enabled: useTenantReady(),
    staleTime: minutesToMilliseconds(5),
    query: async () => await getTenantBranding({ composable: '$fetch', path: { tenant_id: tenantId.value! } }),
  })
  return { tenantBranding }
})
