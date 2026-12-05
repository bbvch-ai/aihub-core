import { minutesToMilliseconds } from 'date-fns'

import type { MaybeRefOrGetter } from 'vue'

import { type AccessMatrixResponse, getTenantAccessMatrix } from '~/sdk/client'

/**
 * The matrix for the chosen tenants, or for the server's default ones while `tenantIds` is null. An empty choice
 * fetches nothing. Keyed under 'admin-tenants' so the tenant create/update/delete mutations, which invalidate that
 * prefix, refresh the matrix too; the previous matrix stays on screen while another choice loads, so the table
 * neither flashes empty nor loses what the user expanded.
 */
export function useTenantAccessMatrix(tenantIds: MaybeRefOrGetter<string[] | null>) {
  const {
    data: accessMatrix,
    isPending: accessMatrixIsPending,
    isLoading: accessMatrixIsLoading,
    error: accessMatrixError,
  } = useQuery<AccessMatrixResponse>({
    key: () => {
      const ids = toValue(tenantIds)
      return ['admin-tenants', 'access-matrix', ids ? [...ids].sort((a, b) => a.localeCompare(b)) : 'default']
    },
    enabled: () => toValue(tenantIds)?.length !== 0,
    staleTime: minutesToMilliseconds(1),
    query: async () => {
      const ids = toValue(tenantIds)
      return await getTenantAccessMatrix({ composable: '$fetch', query: ids ? { tenant_ids: ids } : undefined })
    },
    placeholderData: previousData => previousData,
  })
  return { accessMatrix, accessMatrixIsPending, accessMatrixIsLoading, accessMatrixError }
}
