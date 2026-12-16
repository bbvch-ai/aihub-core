import { type CronSchedule, previewSchedule, type SchedulePreviewDto, type ScheduleKind } from '@core/sdk/client'

import type { Ref } from 'vue'

// Debounced, because counting a dense cron against the run ceilings takes the API a noticeable moment, and every
// keystroke in a position would otherwise ask again. The kind matters for a new schedule: a personal one is also
// counted against the user's own ceiling.
export const useSchedulePreview = (
  cron: Readonly<Ref<CronSchedule | null>>,
  scheduleId: Readonly<Ref<string | undefined>>,
  kind: Readonly<Ref<ScheduleKind>>,
) => {
  const { tenantId } = useTenant()
  const debouncedCron = refDebounced(cron, 400)

  const { data: preview, isPending: previewIsLoading, error: previewError } = useQuery<SchedulePreviewDto>({
    key: () => ['tenant', tenantId.value, 'schedule-preview', scheduleId.value ?? null, kind.value, JSON.stringify(debouncedCron.value)],
    enabled: () => Boolean(tenantId.value && debouncedCron.value),
    query: async () => await previewSchedule({
      composable: '$fetch',
      path: { tenant_id: tenantId.value! },
      body: { cron: debouncedCron.value!, schedule_id: scheduleId.value ?? null, kind: kind.value },
    }),
  })

  return { preview, previewIsLoading, previewError, debouncedCron }
}
