import { getSchedules, type ScheduleDto } from '@core/sdk/client'
import { minutesToMilliseconds } from 'date-fns'

// The next runs are computed by the API on every read, so a short cache keeps them from looking stale.
export const useSchedules = defineQuery(() => {
  const { tenantId } = useTenant()

  const { data: schedules, isPending: schedulesAreLoading, error: schedulesError } = useQuery<ScheduleDto[]>({
    key: () => ['tenant', tenantId.value, 'schedules'],
    staleTime: minutesToMilliseconds(1),
    enabled: useTenantReady(),
    query: async () => await getSchedules({ composable: '$fetch', path: { tenant_id: tenantId.value! } }),
  })

  return { schedules, schedulesAreLoading, schedulesError }
})
