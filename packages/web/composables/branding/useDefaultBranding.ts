import { getDefaultBranding } from '@core/sdk/client'
import { minutesToMilliseconds } from 'date-fns'

/**
 * The instance's own branding, the only one shown where no tenant is known yet: the login pages and tenant
 * selection. Anonymous, and it never names another tenant.
 */
export const useDefaultBranding = defineQuery(() => {
  const { data: defaultBranding } = useQuery({
    key: () => ['branding', 'default'],
    staleTime: minutesToMilliseconds(5),
    query: async () => await getDefaultBranding({ composable: '$fetch' }),
  })
  return { defaultBranding }
})
