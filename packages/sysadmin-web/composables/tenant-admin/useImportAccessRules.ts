import { type AccessRulesImportRequest, importAccessRules } from '~/sdk/client'

export const useImportAccessRules = defineMutation(() => {
  const queryCache = useQueryCache()

  const { mutateAsync: importMutation, isLoading: isImporting } = useMutation({
    mutation: async ({ tenantId, data }: { tenantId: string, data: AccessRulesImportRequest }) => {
      const changes = await importAccessRules({ composable: '$fetch', path: { tenant_id: tenantId }, body: data })
      queryCache.invalidateQueries({ key: ['admin-tenants'] })
      queryCache.invalidateQueries({ key: ['tenant', tenantId, 'roles'] })
      queryCache.invalidateQueries({ predicate: entry => entry.key[2] === 'access-capabilities' })
      return changes
    },
  })
  return { importAccessRules: importMutation, isImporting }
})
