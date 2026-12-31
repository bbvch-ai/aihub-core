import { pauseSchedule, resumeSchedule } from '@core/sdk/client'

// Resuming does not fire the runs missed while paused: the API moves the schedule's floor to now.
export const useSetScheduleActive = defineMutation(() => {
  const queryCache = useQueryCache()
  const { tenantId } = useTenant()

  const { mutateAsync: setScheduleActive } = useMutation({
    mutation: async ({ scheduleId, active }: { scheduleId: string, active: boolean }) => {
      const options = { composable: '$fetch' as const, path: { tenant_id: tenantId.value!, schedule_id: scheduleId } }
      return active ? await resumeSchedule(options) : await pauseSchedule(options)
    },
    onSettled: () => queryCache.invalidateQueries({ key: ['tenant', tenantId.value, 'schedules'] }),
  })

  return { setScheduleActive }
})
