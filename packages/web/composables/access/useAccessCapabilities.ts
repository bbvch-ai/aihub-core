import { type AccessCapabilitiesResponse, type Capability, getAccessCapabilities } from '@core/sdk/client'
import { AccessCapabilityDraft } from '@core/utils/accessCapabilityDraft'

import type { MaybeRefOrGetter } from 'vue'

interface EvaluatedCapabilities {
  rules: string[]
  response: AccessCapabilitiesResponse
}

/**
 * Evaluates the capability catalog (services / agents / processes) against a draft rule set.
 *
 * An evaluation enumerates every agent, process, knowledge database and model and takes seconds, so the API is asked
 * only when the editor opens and again after saving (the save mutations invalidate this query). Every edit in between
 * is previewed in the browser by `AccessCapabilityDraft`, and `toggled` turns a tick into the next draft.
 */
export function useAccessCapabilities(
  rules: MaybeRefOrGetter<string[]>,
  restrictToTenant: MaybeRefOrGetter<boolean> = true,
  // The read-only user view passes the viewed user's AIHubSysAdmin flag: a sysadmin holds admin on
  // everything via the short-circuit, not via rules, so the catalog must be evaluated with it set.
  isSysAdmin: MaybeRefOrGetter<boolean> = false,
) {
  const { tenantId } = useTenant()
  // The tenant-ceiling editor (configure-new-tenant) runs on a route with no tenant param. With
  // restrict_to_tenant=false the catalog is tenant-independent, so 'active' is a safe path fallback.
  const targetTenantId = computed(() => tenantId.value ?? 'active')

  const currentRules = computed<string[]>(() => toValue(rules))
  // Fixed when the editor opens, so edits never change the key and never trigger a request. It still tells two
  // editors apart: a cached catalog of one role is never shown for another.
  const openedWithRules = JSON.stringify(currentRules.value)

  const {
    data: evaluated,
    isLoading: capabilitiesAreLoading,
  } = useQuery<EvaluatedCapabilities>({
    key: () => [
      'tenant', targetTenantId.value, 'access-capabilities',
      toValue(restrictToTenant), toValue(isSysAdmin), openedWithRules,
    ],
    staleTime: 0,
    // Returning to the tab would otherwise re-evaluate the draft mid-edit, a request of seconds the admin never asked for.
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    query: async () => {
      // The current rules rather than those the editor opened with: the refetch after saving must evaluate what was
      // saved. Kept with the result, since the preview re-evaluates only the rows edited since.
      const evaluatedRules = [...currentRules.value]
      const response = await getAccessCapabilities({
        composable: '$fetch',
        path: { tenant_id: targetTenantId.value },
        body: {
          access_rules: evaluatedRules,
          restrict_to_tenant: toValue(restrictToTenant),
          is_sys_admin: toValue(isSysAdmin),
        },
      })
      return { rules: evaluatedRules, response }
    },
    placeholderData: previousData => previousData,
  })

  const draft = computed(() => evaluated.value
    ? new AccessCapabilityDraft(evaluated.value.response, evaluated.value.rules, currentRules.value)
    : undefined)

  const capabilities = computed<AccessCapabilitiesResponse | undefined>(() => draft.value?.view())

  const toggled = (capability: Capability): string[] =>
    draft.value?.toggled(capability) ?? currentRules.value

  return {
    capabilities,
    capabilitiesAreLoading,
    toggled,
  }
}
