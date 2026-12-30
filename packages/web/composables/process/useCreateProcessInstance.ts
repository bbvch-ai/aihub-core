import { createProcessInstance, type CreateProcessInstanceRequest } from '@core/sdk/client'

export const useCreateProcessInstance = defineMutation(() => {
  const queryCache = useQueryCache()

  const {
    mutateAsync: createProcessInstanceMutation,
    isPending: isCreating,
    error: createError,
  } = useMutation({
    mutation: async ({ processClass, request, tenantId }: { processClass: string, request: CreateProcessInstanceRequest, tenantId: string }) => {
      const result = await createProcessInstance({
        composable: '$fetch',
        ...CALLER_SHOWS_ERRORS,
        path: {
          tenant_id: tenantId,
          process_class: processClass,
        },
        body: request,
      })

      queryCache.invalidateQueries({ key: ['tenant', tenantId, 'process-instances'] })
      queryCache.invalidateQueries({ key: ['tenant', tenantId, 'process-class-instances', processClass] })
      return result
    },
  })

  return {
    createProcessInstance: createProcessInstanceMutation,
    isCreating,
    createError,
  }
})
