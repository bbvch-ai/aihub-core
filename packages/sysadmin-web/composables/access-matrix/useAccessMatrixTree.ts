import type { TreeNode } from 'primevue/treenode'
import type { AccessMatrixLevel, AccessMatrixRow } from '~/sdk/client'

export type AccessMatrixRowKind = 'section' | 'capability' | 'group' | 'item'

export type AccessMatrixTreeNode = TreeNode & {
  key: string
  data: AccessMatrixRow
  kind: AccessMatrixRowKind
  // Counted over the unfiltered tree, so a search does not change what a header says it holds.
  childCount: number
  children: AccessMatrixTreeNode[]
}

export type AccessMatrixAggregate = { granted: number, total: number }

const MIN_NEEDLE_LENGTH = 3
// Opening the parents of hundreds of hits would render the whole matrix at once; the list is still filtered.
const AUTO_EXPAND_LIMIT = 200
const RULE_PREFIX = /^aihub\.(user|admin)\./

export type AccessMatrixMark = { frame: string, icon: string }

const MARKS: Record<'none' | 'user' | 'admin' | 'ghostUser' | 'ghostAdmin', AccessMatrixMark> = {
  none: { frame: '', icon: 'pi pi-minus !text-[10px] text-surface-300 dark:text-surface-600' },
  user: {
    frame: 'size-6 rounded-full border border-surface-300 dark:border-surface-600',
    icon: 'pi pi-user !text-[11px] text-surface-700 dark:text-surface-200',
  },
  admin: {
    frame: 'size-6 rounded-full bg-surface-900 dark:bg-surface-50',
    icon: 'pi pi-crown !text-[11px] text-white dark:text-surface-900',
  },
  ghostUser: {
    frame: 'size-6 rounded-full border border-dashed border-orange-500 dark:border-orange-400',
    icon: 'pi pi-user !text-[11px] text-orange-500 dark:text-orange-400',
  },
  ghostAdmin: {
    frame: 'size-6 rounded-full border border-dashed border-orange-500 dark:border-orange-400',
    icon: 'pi pi-crown !text-[11px] text-orange-500 dark:text-orange-400',
  },
}

export const BLOCKED_MARK_ICON = 'pi pi-ban -ml-1 -mt-3.5 !text-[9px] text-orange-500 dark:text-orange-400'

// Plain classes rather than a component, because the matrix draws one per cell and thousands of component
// instances made expanding it slow. A blocked cell with no effective access shows what the rules grant, dashed, so
// the misconfiguration the page exists to reveal is not drawn like a plain "no access".
export const accessMatrixMark = (level: AccessMatrixLevel, ruleLevel: AccessMatrixLevel, blocked: boolean) => {
  if (blocked && level === 'none') return ruleLevel === 'admin' ? MARKS.ghostAdmin : MARKS.ghostUser
  return MARKS[level]
}

const SECTION_STYLE = 'group/row !bg-surface-50 dark:!bg-surface-850'
const ROW_STYLE = 'group/row'

export const ruleWithoutPrefix = (rule: string) => rule.replace(RULE_PREFIX, '')

// Every rule starts with `aihub.`, and most with `aihub.user.`; dropping those keeps the part that tells rows apart
// while an admin rule still reads `admin.…`.
export const shortRule = (rule: string) => rule.replace(/^aihub\.user\./, '').replace(/^aihub\./, '')

const kindOf = (row: AccessMatrixRow, parent: AccessMatrixRow | undefined): AccessMatrixRowKind => {
  if (!parent) return 'section'
  if (row.type === 'service') return 'capability'
  return parent.parent_key == null ? 'group' : 'item'
}

const buildTree = (rows: AccessMatrixRow[]): AccessMatrixTreeNode[] => {
  const rowsByKey = new Map(rows.map(row => [row.key, row]))
  const nodesByKey = new Map<string, AccessMatrixTreeNode>()
  const roots: AccessMatrixTreeNode[] = []
  for (const row of rows) {
    const parent = row.parent_key ? rowsByKey.get(row.parent_key) : undefined
    const kind = kindOf(row, parent)
    const node: AccessMatrixTreeNode = {
      key: row.key,
      data: row,
      kind,
      childCount: 0,
      children: [],
      styleClass: kind === 'section' ? SECTION_STYLE : ROW_STYLE,
    }
    nodesByKey.set(row.key, node)
    const parentNode = row.parent_key ? nodesByKey.get(row.parent_key) : undefined
    if (parentNode) {
      parentNode.children.push(node)
      parentNode.childCount += 1
    }
    else {
      roots.push(node)
    }
  }
  return roots
}

// A capability's technical name is its rule, so it is only matched as a rule: without the `aihub.user.` /
// `aihub.admin.` prefix, which every rule shares and which would otherwise match half the matrix, or as the row
// displays it, so typing the visible `admin.…` finds it too.
const matchesRule = (rule: string, ruleNeedle: string) =>
  [ruleWithoutPrefix(rule), shortRule(rule)].some(text => text.toLowerCase().includes(ruleNeedle))

const matchesNeedle = (row: AccessMatrixRow, needle: string, ruleNeedle: string) =>
  row.label.toLowerCase().includes(needle)
  || (row.technical_name !== row.rule && row.technical_name.toLowerCase().includes(needle))
  || (!!ruleNeedle && !!row.rule && matchesRule(row.rule, ruleNeedle))

// A match keeps its whole subtree; a node without a match stays only as the ancestor of one.
const filterByNeedle = (
  nodes: AccessMatrixTreeNode[],
  matches: (row: AccessMatrixRow) => boolean,
): AccessMatrixTreeNode[] => nodes.flatMap((node) => {
  if (matches(node.data)) return [node]
  const children = filterByNeedle(node.children, matches)
  return children.length ? [{ ...node, children }] : []
})

const aggregatesOf = (node: AccessMatrixTreeNode) => {
  const perTenant = new Map<string, AccessMatrixAggregate>()
  for (const child of node.children) {
    for (const tenantId of Object.keys(child.data.cells)) {
      const aggregate = perTenant.get(tenantId) ?? { granted: 0, total: 0 }
      aggregate.total += 1
      if (child.data.cells[tenantId]?.level !== 'none') aggregate.granted += 1
      perTenant.set(tenantId, aggregate)
    }
  }
  return perTenant
}

const walk = (nodes: AccessMatrixTreeNode[], visit: (node: AccessMatrixTreeNode) => void) => {
  for (const node of nodes) {
    visit(node)
    walk(node.children, visit)
  }
}

export const useAccessMatrixTree = (
  rows: Ref<AccessMatrixRow[]>,
  needle: Ref<string>,
  selectedSections: Ref<string[]>,
) => {
  const tree = computed(() => buildTree(rows.value))

  const debouncedNeedle = refDebounced(needle, 200)

  const activeNeedle = computed(() => {
    const trimmed = debouncedNeedle.value.trim().toLowerCase()
    return trimmed.length >= MIN_NEEDLE_LENGTH ? trimmed : ''
  })

  const matcher = computed(() => {
    const value = activeNeedle.value
    if (!value) return null
    // `aihub.user.a` is a one-letter rule search once the shared prefix is gone, so it matches no rule.
    const strippedNeedle = ruleWithoutPrefix(value)
    const ruleNeedle = strippedNeedle.length >= MIN_NEEDLE_LENGTH ? strippedNeedle : ''
    return (row: AccessMatrixRow) => matchesNeedle(row, value, ruleNeedle)
  })

  const nodes = computed<AccessMatrixTreeNode[]>(() => {
    const sections = selectedSections.value.length
      ? tree.value.filter(node => selectedSections.value.includes(node.key))
      : tree.value
    return matcher.value ? filterByNeedle(sections, matcher.value) : sections
  })

  const sectionOptions = computed(() => tree.value.map(node => ({
    value: node.key,
    label: node.data.label,
    icon: node.data.icon,
  })))

  const aggregates = computed(() => {
    const result = new Map<string, Map<string, AccessMatrixAggregate>>()
    walk(tree.value, (node) => {
      if (node.data.unaddressable || node.data.rule || !node.children.length) return
      const perTenant = aggregatesOf(node)
      if (perTenant.size) result.set(node.key, perTenant)
    })
    return result
  })

  const expandedKeys = ref<Record<string, boolean>>({})

  // Immediate, because a cached query hands over its rows before the first watcher run. Only the first rows
  // set it, so a refetch keeps what the user opened and closed.
  let expansionInitialised = false
  watch(tree, (roots) => {
    if (expansionInitialised || !roots.length) return
    expansionInitialised = true
    expandedKeys.value = Object.fromEntries(roots.filter(node => node.children.length).map(node => [node.key, true]))
  }, { immediate: true })

  watch(matcher, (matches) => {
    if (!matches) return
    const ancestorKeys = new Set<string>()
    let matchCount = 0
    const collect = (nodesToVisit: AccessMatrixTreeNode[], ancestors: string[]) => {
      for (const node of nodesToVisit) {
        if (matches(node.data)) {
          matchCount += 1
          for (const key of ancestors) ancestorKeys.add(key)
        }
        collect(node.children, [...ancestors, node.key])
      }
    }
    collect(nodes.value, [])
    if (matchCount > AUTO_EXPAND_LIMIT) return
    expandedKeys.value = { ...expandedKeys.value, ...Object.fromEntries([...ancestorKeys].map(key => [key, true])) }
  })

  const expandAll = () => {
    const keys: Record<string, boolean> = {}
    walk(nodes.value, (node) => {
      if (node.children.length) keys[node.key] = true
    })
    expandedKeys.value = keys
  }

  const collapseAll = () => {
    expandedKeys.value = {}
  }

  const visibleCount = computed(() => nodes.value.length)

  return { nodes, sectionOptions, expandedKeys, expandAll, collapseAll, aggregates, visibleCount }
}
