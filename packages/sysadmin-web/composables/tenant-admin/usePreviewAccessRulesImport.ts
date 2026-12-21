import { previewAccessRulesImport } from '~/sdk/client'

export const usePreviewAccessRulesImport = defineMutation(() => {
  const { mutateAsync: previewMutation, isLoading: isPreviewing } = useMutation({
    mutation: async ({ tenantId, content }: { tenantId: string, content: string }) =>
      await previewAccessRulesImport({ composable: '$fetch', path: { tenant_id: tenantId }, body: { content } }),
  })
  return { previewAccessRulesImport: previewMutation, isPreviewing }
})
