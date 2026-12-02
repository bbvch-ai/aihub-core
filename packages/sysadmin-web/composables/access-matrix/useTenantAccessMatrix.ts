import { minutesToMilliseconds } from 'date-fns'

import { type AccessMatrixResponse, getTenantAccessMatrix } from '~/sdk/client'

// Keyed under 'admin-tenants' so the tenant create/update/delete mutations, which invalidate that prefix,
// refresh the matrix too.
export const useTenantAccessMatrix = defineQuery(() => {
  const {
    data: accessMatrix,
    isPending: accessMatrixIsLoading,
    error: accessMatrixError,
  } = useQuery<AccessMatrixResponse>({
    key: () => ['admin-tenants', 'access-matrix'],
    staleTime: minutesToMilliseconds(1),
    query: async () => await getTenantAccessMatrix({ composable: '$fetch' }),
  })
  return { accessMatrix, accessMatrixIsLoading, accessMatrixError }
})
