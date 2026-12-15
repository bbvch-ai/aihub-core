import { updateTenantMetadata as updateTenantMetadataApi, type UpdateTenantMetadataRequest } from '~/sdk/client'

export const useUpdateTenantMetadata = defineMutation(() => {
  const queryCache = useQueryCache()

  const { mutateAsync: updateTenantMetadataMutation, isLoading: isSaving } = useMutation({
    mutation: async ({ tenantId, data }: { tenantId: string, data: UpdateTenantMetadataRequest }) => {
      await updateTenantMetadataApi({
        composable: '$fetch',
        path: { tenant_id: tenantId },
        body: data,
      })
      queryCache.invalidateQueries({ key: ['admin-tenants'] })
      queryCache.invalidateQueries({ key: ['my-tenants'] })
      // The ceiling editor stays open after saving, and its catalog is only previewed in the browser while it is
      // edited: this is what makes the API evaluate the saved rules again.
      queryCache.invalidateQueries({ predicate: entry => entry.key[2] === 'access-capabilities' })
    },
  })
  return {
    updateTenantMetadata: updateTenantMetadataMutation,
    isSaving,
  }
})
