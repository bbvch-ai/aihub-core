import {
  createSchedule,
  type CronSchedule,
  type ScheduleDto,
  ScheduleKind,
  type ScheduleScope,
  updateSchedule,
} from '@core/sdk/client'

export interface ScheduleDraft {
  kind: ScheduleKind
  name: string
  agentClass: string
  agentId: string
  cron: CronSchedule
  message?: string
  scope?: ScheduleScope
}

// Creates a schedule, or changes it when an id is given. Its target profile and kind are fixed once it exists: its
// runs already live in the schedule's thread. Only a personal schedule carries a message and a scope.
export const useSaveSchedule = defineMutation(() => {
  const queryCache = useQueryCache()
  const { tenantId } = useTenant()

  const { mutateAsync: saveSchedule, isLoading: scheduleIsSaving } = useMutation({
    mutation: async ({ scheduleId, draft }: { scheduleId?: string, draft: ScheduleDraft }): Promise<ScheduleDto> => {
      const path = { tenant_id: tenantId.value! }
      const personal = draft.kind === ScheduleKind.PERSONAL ? { message: draft.message, scope: draft.scope } : {}
      if (scheduleId) {
        return await updateSchedule({
          composable: '$fetch',
          path: { ...path, schedule_id: scheduleId },
          body: { name: draft.name, cron: draft.cron, ...personal },
        })
      }
      return await createSchedule({
        composable: '$fetch',
        path,
        body: {
          kind: draft.kind,
          name: draft.name,
          agent_class: draft.agentClass,
          agent_id: draft.agentId,
          cron: draft.cron,
          ...personal,
        },
      })
    },
    onSettled: () => queryCache.invalidateQueries({ key: ['tenant', tenantId.value, 'schedules'] }),
  })

  return { saveSchedule, scheduleIsSaving }
})
