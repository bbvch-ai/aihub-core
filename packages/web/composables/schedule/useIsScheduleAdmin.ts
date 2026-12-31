import { getScheduleCapabilities, type ScheduleCapabilitiesDto } from '@core/sdk/client'
import { minutesToMilliseconds } from 'date-fns'

// Whether the user is a schedule admin: only then may they create system schedules, and they see every user's personal
// schedules. Asked of the API, because the tenant ceiling and the sysadmin bypass decide it, not the rules alone.
export const useIsScheduleAdmin = defineQuery(() => {
  const { tenantId } = useTenant()

  const { data: capabilities } = useQuery<ScheduleCapabilitiesDto>({
    key: () => ['tenant', tenantId.value, 'schedule-capabilities'],
    staleTime: minutesToMilliseconds(5),
    enabled: useTenantReady(),
    query: async () => await getScheduleCapabilities({ composable: '$fetch', path: { tenant_id: tenantId.value! } }),
  })

  return computed(() => capabilities.value?.is_schedule_admin ?? false)
})
