import {
  type AccessCapabilitiesResponse,
  type Capability,
  type CapabilityGroup,
  getAccessCapabilities,
} from '@core/sdk/client'

import type { MaybeRefOrGetter } from 'vue'

// An evaluation enumerates every agent, process, knowledge database and model, which takes seconds: a burst of
// ticks is evaluated once, after the admin pauses, instead of once per tick.
const RE_EVALUATION_DEBOUNCE_MS = 500

interface EvaluatedCapabilities {
  rules: string[]
  response: AccessCapabilitiesResponse
}

// A row's own rules say what its box means, so a row whose rules were written or cleared since the last evaluation
// can show its new state at once. What that change does to *other* rows — a broad rule locking the rows it covers —
// is only known to the server, and shows when the next evaluation lands.
const withPendingToggle = (capability: Capability, evaluated: Set<string>, current: Set<string>): Capability => {
  if (!capability.rule) return capability
  const owned = [capability.rule, ...(capability.companion_rules ?? [])]
  if (owned.every(rule => evaluated.has(rule) === current.has(rule))) return capability
  return { ...capability, granted: owned.every(rule => current.has(rule)), locked: false }
}

const withPendingToggles = (
  group: CapabilityGroup,
  evaluated: Set<string>,
  current: Set<string>,
): CapabilityGroup => ({
  ...group,
  capabilities: group.capabilities?.map(capability => withPendingToggle(capability, evaluated, current)),
  groups: group.groups?.map(subgroup => withPendingToggles(subgroup, evaluated, current)),
})

/**
 * Evaluates the capability catalog (services / agents / processes) against a draft rule set.
 *
 * Ticking a capability adds its exact rule, which re-evaluates the whole catalog (e.g. a broad rule then locks the
 * capabilities it covers). That takes seconds, so the boxes never wait for it: the last catalog stays on screen with
 * every tick since applied on top, and the admin keeps ticking while the next one loads in the background.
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
  const settledRules = refDebounced<string[]>(currentRules, RE_EVALUATION_DEBOUNCE_MS)
  // Compared by content: `refDebounced` holds the rules in a deep `ref`, so it hands back a reactive proxy rather
  // than the array it was given, and a reference check would never see the two settle.
  const settledRulesKey = computed(() => JSON.stringify(settledRules.value))
  const currentRulesKey = computed(() => JSON.stringify(currentRules.value))

  const {
    data: evaluated,
    isLoading,
  } = useQuery<EvaluatedCapabilities>({
    key: () => [
      'tenant', targetTenantId.value, 'access-capabilities',
      toValue(restrictToTenant), toValue(isSysAdmin), settledRulesKey.value,
    ],
    staleTime: 0,
    query: async () => {
      // Kept with the result: the pending ticks drawn on top are the difference between these and the current rules.
      const evaluatedRules = [...settledRules.value]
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

  const capabilities = computed<AccessCapabilitiesResponse | undefined>(() => {
    if (!evaluated.value) return undefined
    const evaluatedRules = new Set<string>(evaluated.value.rules)
    const current = new Set<string>(currentRules.value)
    return { groups: evaluated.value.response.groups.map(group => withPendingToggles(group, evaluatedRules, current)) }
  })

  const capabilitiesAreLoading = computed(() => isLoading.value || settledRulesKey.value !== currentRulesKey.value)

  return {
    capabilities,
    capabilitiesAreLoading,
  }
}
