import { type FullAgentInstanceDto, getAllAgentInstances } from '@core/sdk/client'
import { minutesToMilliseconds } from 'date-fns'

// Only profiles of a class that handles CronStartEvent can be the target of a schedule. Offline ones are offered too:
// a schedule outlives a restart of its agent, and the list shows such a schedule as offline.
export const useSchedulableAgentInstances = defineQuery(() => {
  const { tenantId } = useTenant()

  const { data: schedulableAgentInstances, isPending: schedulableAgentInstancesAreLoading } = useQuery<FullAgentInstanceDto[]>({
    key: () => ['tenant', tenantId.value, 'schedulable-agent-instances'],
    staleTime: minutesToMilliseconds(5),
    enabled: useTenantReady(),
    query: async () => {
      const instances = await getAllAgentInstances({ composable: '$fetch', path: { tenant_id: tenantId.value! } })
      return instances.filter(instance => instance.is_schedulable)
    },
  })

  return { schedulableAgentInstances, schedulableAgentInstancesAreLoading }
})
