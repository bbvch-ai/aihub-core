import { getScheduleTargets, type ScheduleKind, type ScheduleTargetDto } from '@core/sdk/client'
import { minutesToMilliseconds } from 'date-fns'

import type { MaybeRefOrGetter } from 'vue'

// The profiles a schedule of this kind may start, offline ones included, since a schedule outlives a restart of its
// agent. System: schedulable profiles the user administers. Personal: chat agents the user may use. Both lists leave
// out what saving would refuse.
export const useScheduleTargets = (kind: MaybeRefOrGetter<ScheduleKind>, enabled: MaybeRefOrGetter<boolean> = true) => {
  const { tenantId } = useTenant()
  const tenantReady = useTenantReady()

  const { data: scheduleTargets, isPending: scheduleTargetsAreLoading } = useQuery<ScheduleTargetDto[]>({
    key: () => ['tenant', tenantId.value, 'schedule-targets', toValue(kind)],
    staleTime: minutesToMilliseconds(5),
    enabled: () => toValue(tenantReady) && toValue(enabled),
    query: async () => await getScheduleTargets({
      composable: '$fetch',
      path: { tenant_id: tenantId.value! },
      query: { kind: toValue(kind) },
    }),
  })

  return { scheduleTargets, scheduleTargetsAreLoading }
}
