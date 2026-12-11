import { getScheduleTargets, type ScheduleTargetDto } from '@core/sdk/client'
import { minutesToMilliseconds } from 'date-fns'

// The profiles a schedule may start: of a schedulable class, offline ones included, since a schedule outlives a
// restart of its agent, and only those the user administers, since saving a schedule on any other is refused.
export const useScheduleTargets = defineQuery(() => {
  const { tenantId } = useTenant()

  const { data: scheduleTargets, isPending: scheduleTargetsAreLoading } = useQuery<ScheduleTargetDto[]>({
    key: () => ['tenant', tenantId.value, 'schedule-targets'],
    staleTime: minutesToMilliseconds(5),
    enabled: useTenantReady(),
    query: async () => await getScheduleTargets({ composable: '$fetch', path: { tenant_id: tenantId.value! } }),
  })

  return { scheduleTargets, scheduleTargetsAreLoading }
})
