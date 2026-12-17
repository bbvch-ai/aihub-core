import { exportAccessRules } from '~/sdk/client'

// A mutation, not a query: the file is fetched once per click to be saved, never cached or shown.
export const useExportAccessRules = defineMutation(() => {
  const { mutateAsync: exportAccessRulesMutation, isLoading: isExporting } = useMutation({
    mutation: async (tenantId: string) => {
      const file = await exportAccessRules({ composable: '$fetch', path: { tenant_id: tenantId } })
      const url = URL.createObjectURL(new Blob([file.content], { type: 'application/yaml' }))
      const link = document.createElement('a')
      link.href = url
      link.download = file.file_name
      link.click()
      // Revoking in the same task can cancel the download in Firefox and Safari.
      setTimeout(() => URL.revokeObjectURL(url))
    },
  })
  return { exportAccessRules: exportAccessRulesMutation, isExporting }
})
