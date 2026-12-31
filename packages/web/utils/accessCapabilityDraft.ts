import { AccessRuleMatcher } from './accessRuleMatcher'

import type { AccessCapabilitiesResponse, Capability, CapabilityGroup } from '@core/sdk/client'

const READ_ONLY_KEY_PREFIX = 'ro:'

// Fewer than this and "every row ticked" is a single tick, which should stay the exact rule the admin chose.
const MIN_ROWS_TO_COLLAPSE = 2

interface CollapsibleSet {
  wildcard: string
  members: Capability[]
}

const ownedRules = (capability: Capability): string[] =>
  capability.rule ? [capability.rule, ...(capability.companion_rules ?? [])] : []

// What the API checks for a row: its rule, plus `<rule>.?*` for a row written with its subtree (a knowledge database),
// or the existence template a read-only row stands for.
const probesOf = (capability: Capability): string[] => {
  if (!capability.rule) return [capability.key.slice(READ_ONLY_KEY_PREFIX.length)]
  return capability.companion_rules?.length ? [capability.rule, `${capability.rule}.?*`] : [capability.rule]
}

const flatten = (groups: CapabilityGroup[]): Capability[] =>
  groups.flatMap(group => [...(group.capabilities ?? []), ...flatten(group.groups ?? [])])

const parentOf = (rule: string): string => rule.slice(0, rule.lastIndexOf('.'))

// Rows whose rules differ only in their last token are siblings — the models of a tier, the databases of the knowledge
// service, the profiles of an agent class — and all of them ticked is written as `<parent>.>`. An agent class is left
// out: its `<class>.>` would also grant every profile built from it, which ticking the class never does.
const collapsibleSets = (capabilities: Capability[]): Map<string, CollapsibleSet> => {
  const byParent = new Map<string, Capability[]>()
  for (const capability of capabilities) {
    if (!capability.rule || !capability.toggleable || capability.revoked_rules?.length) continue
    const parent = parentOf(capability.rule)
    byParent.set(parent, [...(byParent.get(parent) ?? []), capability])
  }
  const sets = new Map<string, CollapsibleSet>()
  for (const [parent, members] of byParent) {
    if (members.length < MIN_ROWS_TO_COLLAPSE) continue
    const set = { wildcard: `${parent}.>`, members }
    for (const member of members) sets.set(member.key, set)
  }
  return sets
}

/**
 * The capability catalog as the draft rules read, worked out in the browser so editing never waits for the API: the
 * last catalog the API evaluated, with every row a later edit touched evaluated here instead. Saving makes the API
 * evaluate the catalog again, and its verdict replaces this preview.
 */
export class AccessCapabilityDraft {
  private readonly capabilities: Capability[]
  private readonly sets: Map<string, CollapsibleSet>
  private readonly current: Set<string>
  private readonly changed: string[]

  constructor(
    private readonly evaluated: AccessCapabilitiesResponse,
    evaluatedRules: string[],
    currentRules: string[],
  ) {
    this.capabilities = flatten(evaluated.groups)
    this.sets = collapsibleSets(this.capabilities)
    this.current = new Set(currentRules)
    const before = new Set(evaluatedRules)
    this.changed = [
      ...evaluatedRules.filter(rule => !this.current.has(rule)),
      ...currentRules.filter(rule => !before.has(rule)),
    ]
  }

  view(): AccessCapabilitiesResponse {
    return { groups: this.evaluated.groups.map(group => this.groupView(group)) }
  }

  /**
   * The draft after flipping a row as `view()` showed it, collapsing or splitting its siblings' wildcard. Only an
   * enabled box can be clicked, so its new value is always the opposite of what it showed.
   */
  toggled(capability: Capability): string[] {
    return capability.granted ? this.unticked(capability) : this.ticked(capability)
  }

  private groupView(group: CapabilityGroup): CapabilityGroup {
    return {
      ...group,
      capabilities: group.capabilities?.map(capability => this.capabilityView(capability)),
      groups: group.groups?.map(subgroup => this.groupView(subgroup)),
    }
  }

  // A row no edit could reach keeps the API's verdict, which knows things this preview does not (a sysadmin's
  // short-circuit, rules the API refuses as malformed).
  private capabilityView(capability: Capability): Capability {
    const probes = probesOf(capability)
    const touched = this.changed.some(rule => probes.some(probe => AccessRuleMatcher.grants(rule, probe)))
    const granted = touched ? this.grants(this.current, capability) : capability.granted
    const locked = capability.toggleable && granted
      && (touched ? !ownedRules(capability).every(rule => this.current.has(rule)) : capability.locked)
    return { ...capability, granted, locked: locked && !this.coveredOnlyBySiblingsWildcard(capability) }
  }

  private grants(rules: Iterable<string>, capability: Capability): boolean {
    return probesOf(capability).every(probe => AccessRuleMatcher.grantedByAny(rules, probe))
  }

  // Under its siblings' own wildcard a row stays tickable, so unticking it can split the wildcard. Under anything
  // broader it stays locked: splitting `aihub.user.>` over everything it grants is not what one untick means.
  private coveredOnlyBySiblingsWildcard(capability: Capability): boolean {
    const set = this.sets.get(capability.key)
    if (!set || !this.current.has(set.wildcard)) return false
    const owned = new Set(ownedRules(capability))
    const probes = probesOf(capability)
    return [...this.current]
      .filter(rule => !owned.has(rule) && probes.some(probe => AccessRuleMatcher.grants(rule, probe)))
      .every(rule => rule === set.wildcard)
  }

  private ticked(capability: Capability): string[] {
    const next = [...this.current, ...ownedRules(capability).filter(rule => !this.current.has(rule))]
    const set = this.sets.get(capability.key)
    if (!set || this.current.has(set.wildcard) || !this.collapses(set, next)) return next
    // Every row the wildcard grants in full gives up its own rules, not only the siblings: splitting an admin
    // wildcard wrote the matching user rows' rules, and gathering it again takes them back.
    const covered = new Set(this.capabilities
      .filter(other => other.toggleable && probesOf(other).every(probe => AccessRuleMatcher.grants(set.wildcard, probe)))
      .flatMap(ownedRules))
    return [...next.filter(rule => !covered.has(rule)), set.wildcard]
  }

  // Collapsing must not grant more than the boxes show: every sibling is ticked, and no other row the wildcard
  // reaches (a database's folders under `aihub.user.knowledge.>`) is still unticked.
  private collapses(set: CollapsibleSet, next: string[]): boolean {
    if (!set.members.every(member => this.grants(next, member))) return false
    return this.capabilities
      .filter(capability => capability.toggleable && !set.members.includes(capability))
      .filter(capability => probesOf(capability).some(probe => AccessRuleMatcher.grants(set.wildcard, probe)))
      .every(capability => this.grants(next, capability))
  }

  private unticked(capability: Capability): string[] {
    const removed = new Set([...ownedRules(capability), ...(capability.revoked_rules ?? [])])
    const set = this.sets.get(capability.key)
    if (!set || !this.current.has(set.wildcard)) return [...this.current].filter(rule => !removed.has(rule))
    removed.add(set.wildcard)
    const kept = [...this.current].filter(rule => !removed.has(rule))
    // Splitting the wildcard takes this row alone. Every other row it granted keeps its access through its own rules:
    // the siblings, and rows outside the set, since an admin wildcard also grants the matching user rows.
    const restored = this.capabilities
      .filter(other => other.key !== capability.key && other.toggleable && other.rule)
      .filter(other => this.grants(this.current, other) && !this.grants(kept, other))
      .flatMap(ownedRules)
    return [...new Set([...kept, ...restored])]
  }
}
