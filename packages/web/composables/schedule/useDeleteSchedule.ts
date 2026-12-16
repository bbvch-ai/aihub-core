import { deleteSchedule as deleteScheduleEndpoint } from '@core/sdk/client'

export const useDeleteSchedule = defineMutation(() => {
  const queryCache = useQueryCache()
  const { tenantId } = useTenant()

  const { mutateAsync: deleteSchedule } = useMutation({
    mutation: async ({ scheduleId }: { scheduleId: string }) => {
      await deleteScheduleEndpoint({
        composable: '$fetch',
        path: { tenant_id: tenantId.value!, schedule_id: scheduleId },
      })
    },
    onSettled: () => queryCache.invalidateQueries({ key: ['tenant', tenantId.value, 'schedules'] }),
  })

  return { deleteSchedule }
})
