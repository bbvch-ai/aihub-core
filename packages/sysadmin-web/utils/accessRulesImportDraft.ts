import type { AccessRulesImportRequest, AccessRulesRecord, AccessRulesRecordChanges } from '~/sdk/client'

const ADMIN_PREFIX = 'aihub.admin.'
const TENANT_RULES_KEY = ''

// Only what the admin touched; everything else has its default, which adds and never removes.
export type AccessRulesPicks = Record<string, boolean>

export type AccessRulesLimit = 'no_effect' | 'user_access_only'

const resourceOf = (rule: string): string[] => rule.split('.').slice(2)

// Whether some resource is matched by both rules, whatever their level. A subtree counts as touching its own root.
const overlap = (first: string, second: string): boolean => {
  const left = resourceOf(first)
  const right = resourceOf(second)
  for (let index = 0; ; index++) {
    if (left[index] === '>' || right[index] === '>') return true
    if (index === left.length || index === right.length) return left.length === right.length
    if (left[index] !== right[index] && left[index] !== '*' && right[index] !== '*') return false
  }
}

// Whether the first rule reaches everything the second one does, whatever their level.
const covers = (broad: string, narrow: string): boolean => {
  const outer = resourceOf(broad)
  const inner = resourceOf(narrow)
  for (let index = 0; ; index++) {
    if (outer[index] === '>') return index < inner.length
    if (index === outer.length || index === inner.length) return outer.length === inner.length
    if (inner[index] === '>' || (outer[index] !== '*' && outer[index] !== inner[index])) return false
  }
}

const isAdmin = (rule: string): boolean => rule.startsWith(ADMIN_PREFIX)

const losesAccess = (rule: string, removed: string, remaining: string[]): boolean => {
  if (!overlap(rule, removed)) return false
  const losesAdmin = isAdmin(rule) && isAdmin(removed)
  return !remaining.some(kept => (covers(kept, rule) || covers(kept, removed)) && (!losesAdmin || isAdmin(kept)))
}

/** What an import would do with the admin's picks, so the dialog can show each choice's effect before anything is sent. */
export class AccessRulesImportDraft {
  constructor(private readonly records: AccessRulesRecord[], private readonly picks: AccessRulesPicks) {}

  static keyOf(record: AccessRulesRecord): string {
    return record.name ?? TENANT_RULES_KEY
  }

  static differs(record: AccessRulesRecord): boolean {
    return record.status === 'new' || record.status === 'differs'
  }

  static pickKey(record: AccessRulesRecord, rule = ''): string {
    return JSON.stringify([AccessRulesImportDraft.keyOf(record), rule])
  }

  /** What the choice on a new role shows: added or skipped as a whole, or null while its rules differ. */
  roleChoice(record: AccessRulesRecord): boolean | null {
    const rules = record.rules_to_add ?? []
    if (!rules.length) return this.picks[AccessRulesImportDraft.pickKey(record)] ?? true
    const picked = new Set(rules.map(rule => this.isPicked(record, rule)))
    return picked.size > 1 ? null : picked.has(true)
  }

  /** A new role comes with its rules, so skipping all of them skips the role instead of creating an empty one. */
  createsRole(record: AccessRulesRecord): boolean {
    return record.status === 'new' && this.roleChoice(record) !== false
  }

  isPicked(record: AccessRulesRecord, rule: string): boolean {
    const adds = record.rules_to_add?.includes(rule) ?? false
    return this.picks[AccessRulesImportDraft.pickKey(record, rule)] ?? adds
  }

  changesOf(record: AccessRulesRecord): Required<AccessRulesRecordChanges> {
    return {
      add: (record.rules_to_add ?? []).filter(rule => this.isPicked(record, rule)),
      remove: (record.rules_to_remove ?? []).filter(rule => this.isPicked(record, rule)),
    }
  }

  changeCountOf(record: AccessRulesRecord): number {
    const { add, remove } = this.changesOf(record)
    return add.length + remove.length
  }

  get changesAnything(): boolean {
    return this.records.some(record => this.createsRole(record) || this.changeCountOf(record) > 0)
  }

  /** Roles are named only when the import changes or creates them: the API writes nothing for a role left out. */
  get request(): Pick<AccessRulesImportRequest, 'tenant_rules' | 'roles'> {
    const tenantRecord = this.tenantRecord
    const roles = this.records.filter(record =>
      record.name !== null && (this.createsRole(record) || this.changeCountOf(record) > 0))
    return {
      tenant_rules: tenantRecord && this.changeCountOf(tenantRecord) ? this.changesOf(tenantRecord) : null,
      roles: Object.fromEntries(roles.map(record => [AccessRulesImportDraft.keyOf(record), this.changesOf(record)])),
    }
  }

  /** Whether the import would take away the tenant's last rule, which leaves every role without effect. */
  get clearsTenantRules(): boolean {
    const record = this.tenantRecord
    return !!record && this.changesOf(record).remove.length > 0
      && !this.rulesAfter(record).length && !record.own_assistant_rules?.length
  }

  /** How the tenant-level rules hold back a rule this import adds to a role: they cap the resource and the level. */
  limitOf(record: AccessRulesRecord, rule: string): AccessRulesLimit | undefined {
    const tenantRecord = this.tenantRecord
    if (!tenantRecord || record.name === null || !this.changesOf(record).add.includes(rule)) return undefined
    const allowing = [...this.rulesAfter(tenantRecord), ...(tenantRecord.own_assistant_rules ?? [])]
      .filter(tenantRule => overlap(tenantRule, rule))
    if (!allowing.length) return 'no_effect'
    return isAdmin(rule) && !allowing.some(isAdmin) ? 'user_access_only' : undefined
  }

  /** How many warnings the record's rules carry, so a closed record can still show that it has some. */
  warningCountOf(record: AccessRulesRecord): number {
    const { add, remove } = this.changesOf(record)
    return add.filter(rule => this.limitOf(record, rule)).length
      + remove.filter(rule => this.rolesLosingAccess(record, rule).length).length
      + (record.name === null && this.clearsTenantRules ? 1 : 0)
  }

  /** The roles that lose access when this tenant-level rule goes, although their own rules stay. */
  rolesLosingAccess(record: AccessRulesRecord, rule: string): string[] {
    if (record.name !== null || !this.changesOf(record).remove.includes(rule)) return []
    const remaining = [...this.rulesAfter(record), ...(record.own_assistant_rules ?? [])]
    const isCutOff = (role: AccessRulesRecord): boolean =>
      [...this.keptRules(role), ...(role.own_assistant_rules ?? [])].some(roleRule => losesAccess(roleRule, rule, remaining))
    return this.records.flatMap(role => role.name !== null && isCutOff(role) ? [role.name] : [])
  }

  private get tenantRecord(): AccessRulesRecord | undefined {
    return this.records.find(record => record.name === null)
  }

  private keptRules(record: AccessRulesRecord): string[] {
    const { remove } = this.changesOf(record)
    return [...(record.unchanged_rules ?? []), ...(record.rules_to_remove ?? []).filter(rule => !remove.includes(rule))]
  }

  private rulesAfter(record: AccessRulesRecord): string[] {
    return [...this.keptRules(record), ...this.changesOf(record).add]
  }
}
