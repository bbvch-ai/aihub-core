import {
  createSchedule,
  type CronSchedule,
  type ScheduleDto,
  updateSchedule,
} from '@core/sdk/client'

export interface ScheduleDraft {
  name: string
  agentClass: string
  agentId: string
  cron: CronSchedule
}

// Creates a schedule, or renames it and changes its cron when an id is given. Its target profile is fixed once it
// exists: its runs already live in the schedule's thread.
export const useSaveSchedule = defineMutation(() => {
  const queryCache = useQueryCache()
  const { tenantId } = useTenant()

  const { mutateAsync: saveSchedule, isLoading: scheduleIsSaving } = useMutation({
    mutation: async ({ scheduleId, draft }: { scheduleId?: string, draft: ScheduleDraft }): Promise<ScheduleDto> => {
      const path = { tenant_id: tenantId.value! }
      if (scheduleId) {
        return await updateSchedule({
          composable: '$fetch',
          path: { ...path, schedule_id: scheduleId },
          body: { name: draft.name, cron: draft.cron },
        })
      }
      return await createSchedule({
        composable: '$fetch',
        path,
        body: { name: draft.name, agent_class: draft.agentClass, agent_id: draft.agentId, cron: draft.cron },
      })
    },
    onSettled: () => queryCache.invalidateQueries({ key: ['tenant', tenantId.value, 'schedules'] }),
  })

  return { saveSchedule, scheduleIsSaving }
})
