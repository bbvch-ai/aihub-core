import {
  type AccessCapabilitiesResponse,
  type Capability,
  type CapabilityGroup,
  getAccessCapabilities,
} from '@core/sdk/client'

import type { MaybeRefOrGetter } from 'vue'

// A burst of wildcard edits (several knowledge databases ticked in a row) is evaluated once, after the admin pauses.
const RE_EVALUATION_DEBOUNCE_MS = 500

interface EvaluatedCapabilities {
  rules: string[]
  response: AccessCapabilitiesResponse
}

const ownedRules = (capability: Capability): string[] =>
  capability.rule ? [capability.rule, ...(capability.companion_rules ?? [])] : []

const collectOwnedRules = (group: CapabilityGroup, into: Set<string>): Set<string> => {
  group.capabilities?.forEach(capability => ownedRules(capability).forEach(rule => into.add(rule)))
  group.groups?.forEach(subgroup => collectOwnedRules(subgroup, into))
  return into
}

const changedRules = (before: string[], after: string[]): string[] => {
  const beforeSet = new Set(before)
  const afterSet = new Set(after)
  return [...before.filter(rule => !afterSet.has(rule)), ...after.filter(rule => !beforeSet.has(rule))]
}

// A row's own rules say what its box means, so a row whose rules were written or cleared since the last evaluation
// can show its new state at once. What that change does to *other* rows — a broad rule locking the rows it covers —
// is only known to the server, and shows when the next evaluation lands.
const withPendingToggle = (capability: Capability, evaluated: Set<string>, current: Set<string>): Capability => {
  const owned = ownedRules(capability)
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
 * An evaluation enumerates every agent, process, knowledge database and model, which takes seconds, so it runs only
 * when the boxes alone cannot show the result: a wildcard rule written or cleared (it locks or frees the rows it
 * covers), or a rule no row owns (typed by hand, or a whole rule set loaded). Ticking a plain row is drawn on top of
 * the last catalog without asking the server; the read-only `?>` summaries catch up on the next evaluation or save.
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
  const currentRulesKey = computed(() => JSON.stringify(currentRules.value))
  // The rules the catalog was last asked for. It only moves when a change needs the server, which is what keeps
  // plain ticks off the network.
  const requestedRules = ref<string[]>([...currentRules.value])

  const {
    data: evaluated,
    isLoading,
    error,
    refetch,
  } = useQuery<EvaluatedCapabilities>({
    key: () => [
      'tenant', targetTenantId.value, 'access-capabilities',
      toValue(restrictToTenant), toValue(isSysAdmin), JSON.stringify(requestedRules.value),
    ],
    staleTime: 0,
    query: async () => {
      // The current rules rather than the requested ones: a refetch after saving must evaluate what was saved,
      // ticks included. Kept with the result, since the pending ticks drawn on top are measured against them.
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

  const rowOwnedRules = computed(() => {
    const owned = new Set<string>()
    evaluated.value?.response.groups.forEach(group => collectOwnedRules(group, owned))
    return owned
  })

  const needsEvaluation = computed(() => {
    if (!evaluated.value) return false
    return changedRules(evaluated.value.rules, currentRules.value)
      .some(rule => rule.includes('>') || rule.includes('*') || !rowOwnedRules.value.has(rule))
  })

  // Also watches the evaluation itself: rules loaded or edited while a catalog was on its way only show as
  // unowned once it lands. Rules that are already the requested ones but were evaluated as something else (a
  // refetch saw newer rules) have no new key to move to, so they are fetched again under the same one.
  watchDebounced([currentRulesKey, needsEvaluation, isLoading], () => {
    // A failed evaluation is not retried here, or it would be retried forever: the next edit asks again.
    if (!needsEvaluation.value || isLoading.value || error.value) return
    if (JSON.stringify(requestedRules.value) === currentRulesKey.value) void refetch()
    else requestedRules.value = [...currentRules.value]
  }, { debounce: RE_EVALUATION_DEBOUNCE_MS })

  const capabilities = computed<AccessCapabilitiesResponse | undefined>(() => {
    if (!evaluated.value) return undefined
    const evaluatedRules = new Set<string>(evaluated.value.rules)
    const current = new Set<string>(currentRules.value)
    return { groups: evaluated.value.response.groups.map(group => withPendingToggles(group, evaluatedRules, current)) }
  })

  const capabilitiesAreLoading = computed(() => isLoading.value || (needsEvaluation.value && !error.value))

  return {
    capabilities,
    capabilitiesAreLoading,
  }
}
