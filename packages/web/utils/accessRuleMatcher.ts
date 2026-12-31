const USER_PREFIX = 'aihub.user.'
const ADMIN_PREFIX = 'aihub.admin.'

const matchesConcretePermission = (rule: string, permission: string): boolean => {
  const ruleParts = rule.split('.')
  const permissionParts = permission.split('.')
  for (const [index, part] of ruleParts.entries()) {
    if (part === '>') return index < permissionParts.length
    if (index >= permissionParts.length) return false
    if (part !== '*' && part !== permissionParts[index]) return false
  }
  return ruleParts.length === permissionParts.length
}

const unconsumedPartsMatch = (ruleRemainder: string[], templateRemainder: string[]): boolean => {
  if (ruleRemainder[0] === '>') return true
  if (ruleRemainder.length) return false
  return templateRemainder.length === 0 || (templateRemainder.length === 1 && templateRemainder[0] === '?>')
}

const fulfillsImplicitTemplate = (rule: string, template: string): boolean => {
  const ruleParts = rule.split('.')
  const templateParts = template.split('.')
  let index = 0
  while (index < templateParts.length && index < ruleParts.length) {
    const rulePart = ruleParts[index]
    const templatePart = templateParts[index]
    if (rulePart === '>' || templatePart === '?>') return true
    if (rulePart !== '*' && templatePart !== '?*' && rulePart !== templatePart) return false
    index++
  }
  return unconsumedPartsMatch(ruleParts.slice(index), templateParts.slice(index))
}

const matches = (rule: string, permission: string): boolean =>
  permission.includes('?') ? fulfillsImplicitTemplate(rule, permission) : matchesConcretePermission(rule, permission)

/**
 * The rule grammar of the API's `AccessChecker`, so the capability editor can show what a draft grants while it is
 * edited. Only a preview: the API evaluates the saved rules again, and its verdict replaces this one.
 */
export const AccessRuleMatcher = {
  /** Whether `rule` grants `permission`, a concrete permission or a `?*` / `?>` template. Admin grants user. */
  grants(rule: string, permission: string): boolean {
    if (matches(rule, permission)) return true
    return permission.startsWith(USER_PREFIX) && matches(rule, ADMIN_PREFIX + permission.slice(USER_PREFIX.length))
  },

  grantedByAny(rules: Iterable<string>, permission: string): boolean {
    for (const rule of rules) {
      if (AccessRuleMatcher.grants(rule, permission)) return true
    }
    return false
  },
}
