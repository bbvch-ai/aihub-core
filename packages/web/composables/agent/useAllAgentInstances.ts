import { type AgentInstanceListItemDto, getAllAgentInstances } from '@core/sdk/client'
import { minutesToMilliseconds } from 'date-fns'

const LARGEST_PAGE = 100

/** Every agent instance the user may see, for pickers and name lookups; the agents page loads one page instead. */
export const useAllAgentInstances = defineQuery(() => {
  const { tenantId } = useTenant()

  const fetchPage = (tenant: string, page: number) => getAllAgentInstances({
    composable: '$fetch',
    path: { tenant_id: tenant },
    query: { page, page_size: LARGEST_PAGE },
  })

  const { data: allAgentInstances, isPending: allAgentInstancesAreLoading } = useQuery<AgentInstanceListItemDto[]>({
    key: () => ['tenant', tenantId.value, 'agent-instances', 'all'],
    staleTime: minutesToMilliseconds(5),
    enabled: useTenantReady(),
    query: async () => {
      // Read once: a tenant switch while the first page loads must not fetch the other pages from the new tenant.
      const tenant = tenantId.value!
      const firstPage = await fetchPage(tenant, 1)
      const otherPages = await Promise.all(
        Array.from({ length: firstPage.total_pages - 1 }, (_, index) => fetchPage(tenant, index + 2)),
      )
      return [firstPage, ...otherPages].flatMap(page => page.instances)
    },
  })

  return { allAgentInstances, allAgentInstancesAreLoading }
})
