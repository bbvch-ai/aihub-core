import { type AccessRulesImportRequest, previewAccessRulesImport } from '~/sdk/client'

export const usePreviewAccessRulesImport = defineMutation(() => {
  const { mutateAsync: previewMutation, isLoading: isPreviewing } = useMutation({
    mutation: async ({ tenantId, data }: { tenantId: string, data: AccessRulesImportRequest }) =>
      await previewAccessRulesImport({ composable: '$fetch', path: { tenant_id: tenantId }, body: data }),
  })
  return { previewAccessRulesImport: previewMutation, isPreviewing }
})
