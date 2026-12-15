import { getDefaultBranding } from '@core/sdk/client'
import { minutesToMilliseconds } from 'date-fns'

const INSTANCE_CACHE_KEY = 'instance'

/**
 * The instance's own branding, the only one shown where no tenant is known yet: the login pages and tenant
 * selection. Anonymous, and it never names another tenant.
 */
export const useDefaultBranding = defineQuery(() => {
  const { data: defaultBranding } = useQuery({
    key: () => ['branding', 'default'],
    staleTime: minutesToMilliseconds(5),
    query: async () => {
      const branding = await getDefaultBranding({ composable: '$fetch' })
      cacheBranding(INSTANCE_CACHE_KEY, branding)
      return branding
    },
    // The last known copy until the fresh one arrives, so a branded login page does not flash the platform look.
    placeholderData: () => readCachedBranding(INSTANCE_CACHE_KEY),
  })
  return { defaultBranding }
})
