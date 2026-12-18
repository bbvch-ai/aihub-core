import { type AgentInstanceListItemDto, getAllAgentInstances } from '@core/sdk/client'
import { minutesToMilliseconds } from 'date-fns'

export const useAgentInstances = defineQuery(() => {
  const { tenantId } = useTenant()
  // The search lives in the URL, not in this app-wide query's state, so it cannot filter agent lists on other pages.
  const searchQuery = useRouteQuery<string>('agent_search', '')
  const agentClass = useRouteQuery<string | null>('agent_type', null)
  const status = useRouteQuery<string | null>('agent_status', null)
  const currentPage = ref(1)
  const pageSize = ref(10)

  const debouncedSearch = refDebounced(searchQuery, 300)
  // Leaving the page empties the search at once; waiting out the debounce would serve the next page the filtered list.
  const activeSearch = computed(() => (searchQuery.value ? debouncedSearch.value : ''))

  const getOnlineStatus = () => {
    if (status.value === 'enabled') return true
    if (status.value === 'disabled') return false
    return undefined
  }

  const agentInstancesQuery = useQuery({
    key: () => ['tenant', tenantId.value, 'agent-instances', status.value, agentClass.value, activeSearch.value, currentPage.value, pageSize.value],
    staleTime: minutesToMilliseconds(5),
    enabled: useTenantReady(),
    placeholderData: previousData => previousData,
    query: async () => {
      return await getAllAgentInstances({
        composable: '$fetch',
        path: { tenant_id: tenantId.value! },
        query: {
          online: getOnlineStatus(),
          agent_class: agentClass.value || undefined,
          search: activeSearch.value || undefined,
          page: currentPage.value,
          page_size: pageSize.value,
        },
      })
    },
  })

  const agentInstances = computed(() => agentInstancesQuery.data.value?.instances ?? [] as AgentInstanceListItemDto[])
  const instanceCounts = computed(() => agentInstancesQuery.data.value?.instance_counts ?? {})
  const totalAgentInstances = computed(() => agentInstancesQuery.data.value?.total ?? 0)

  const setPage = (page: number, size: number) => {
    currentPage.value = size === pageSize.value ? page : 1
    pageSize.value = size
  }

  watch([tenantId, status, agentClass, activeSearch], () => currentPage.value = 1)
  // Deleting the only agent of the last page leaves that page empty; show the new last page instead.
  watch(() => agentInstancesQuery.data.value?.total_pages, (totalPages) => {
    if (totalPages !== undefined && currentPage.value > Math.max(totalPages, 1)) {
      currentPage.value = Math.max(totalPages, 1)
    }
  })

  return {
    agentInstances,
    agentInstancesAreLoading: agentInstancesQuery.isPending,
    instanceCounts,
    totalAgentInstances,
    currentPage,
    pageSize,
    setPage,
    searchQuery,
    agentClass,
    status,
  }
})
