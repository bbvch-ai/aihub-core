import { type AccessMatrixLevel, resolveMyAccessLevels } from '@core/sdk/client'
import { AccessLevelBatcher } from '@core/utils/accessLevelBatcher'
import { minutesToMilliseconds } from 'date-fns'

import type { MaybeRefOrGetter } from 'vue'

export type RequiredAccessLevel = 'user' | 'admin'

const ACCESS_LEVEL_RANK: Record<AccessMatrixLevel, number> = { none: 0, user: 1, admin: 2 }

const accessLevelBatcher = new AccessLevelBatcher(async (tenantId, permissionTemplates) => {
  const response = await resolveMyAccessLevels({
    composable: '$fetch',
    path: { tenant_id: tenantId },
    body: { permission_templates: permissionTemplates },
  })
  return response.levels
})

/**
 * Whether the current user holds at least `requiredLevel` on a permission template, as the API's route guards decide it.
 *
 * Each template is its own cache entry, so a template checked on one page is answered from the cache on the next. The
 * checks of one render are sent together in a single request. `canAccess` stays false until the answer arrives, and
 * while `permissionTemplate` is undefined, e.g. while a route parameter it is built from has not resolved.
 *
 * An answer is kept for five minutes, so a role revoked meanwhile in another session goes unnoticed. `recheckAccess`
 * asks again: call it when the API refuses what the answer allowed.
 */
export function useCanAccess(
  permissionTemplate: MaybeRefOrGetter<string | undefined>,
  requiredLevel: MaybeRefOrGetter<RequiredAccessLevel> = 'user',
) {
  const { tenantId } = useTenant()
  const queryCache = useQueryCache()
  const template = computed(() => toValue(permissionTemplate))
  const accessLevelKey = () => ['tenant', tenantId.value, 'access-level', template.value]

  const { data: accessLevel, isPending: accessIsLoading } = useQuery<AccessMatrixLevel>({
    key: accessLevelKey,
    staleTime: minutesToMilliseconds(5),
    enabled: () => !!tenantId.value && !!template.value,
    query: () => accessLevelBatcher.resolve(tenantId.value!, template.value!),
  })

  const canAccess = computed(() =>
    !!accessLevel.value && ACCESS_LEVEL_RANK[accessLevel.value] >= ACCESS_LEVEL_RANK[toValue(requiredLevel)])

  const recheckAccess = () => queryCache.invalidateQueries({ key: accessLevelKey(), exact: true })

  return {
    accessLevel,
    canAccess,
    accessIsLoading,
    recheckAccess,
  }
}
