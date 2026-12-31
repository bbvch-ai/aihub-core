<template>
  <!-- One component per row, not per cell, and native titles instead of v-tooltip: at 40 tenants x 500 rows a
       component and a tooltip directive per cell took over ten seconds to expand. Nothing visible in here may be
       positioned or create a stacking context, or it paints over the sticky label column. -->
  <div class="flex">
    <div
      v-for="tenant in tenants"
      :key="tenant.id"
      class="flex w-28 shrink-0 justify-center"
    >
      <span
        v-if="descriptions[tenant.id]"
        role="img"
        class="inline-flex"
        :title="descriptions[tenant.id]"
      >
        <!-- The legend's AccessMatrixLevelMark, inlined: see accessMatrixMark. -->
        <span class="inline-flex min-h-6 min-w-6 items-center justify-center">
          <span
            class="inline-flex items-center justify-center"
            :class="marks[tenant.id]!.frame"
          ><i :class="marks[tenant.id]!.icon" /></span>
          <i
            v-if="row.cells[tenant.id]!.closed_gates?.length"
            :class="BLOCKED_MARK_ICON"
          />
        </span>
      </span>
      <span
        v-else-if="aggregates?.get(tenant.id)"
        role="img"
        class="text-xs tabular-nums"
        :class="aggregates.get(tenant.id)!.granted
          ? 'text-surface-500 dark:text-surface-400'
          : 'text-surface-300 dark:text-surface-600'"
        :title="aggregateDescription(tenant)"
      >{{ aggregates.get(tenant.id)!.granted }}/{{ aggregates.get(tenant.id)!.total }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { AccessMatrixCell, AccessMatrixLevel, AccessMatrixRow, AccessMatrixTenant } from '~/sdk/client'

import {
  type AccessMatrixAggregate,
  type AccessMatrixMark,
  type AccessMatrixRowKind,
  accessMatrixMark,
  BLOCKED_MARK_ICON,
} from '~/composables/access-matrix/useAccessMatrixTree'

const props = defineProps<{
  row: AccessMatrixRow
  kind: AccessMatrixRowKind
  hasChildren: boolean
  tenants: AccessMatrixTenant[]
  aggregates?: Map<string, AccessMatrixAggregate>
  gateLabels: Record<string, string>
}>()

const { t } = useI18n()

const LEVELS: AccessMatrixLevel[] = ['none', 'user', 'admin']

const joined = (...capabilities: (string | null | undefined)[]) => capabilities.filter(Boolean).join(', ')

// A resource-wide capability row is itself one capability of the grant view, so its own label says what it grants.
const grantsFor = (level: AccessMatrixLevel) => {
  const { row, kind } = props
  if (level === 'none') return ''
  if (kind === 'capability') return row.label
  return level === 'admin' ? joined(row.user_capability, row.admin_capability) : (row.user_capability ?? '')
}

// Everything but the tenant name and the blocked line is the same for every cell of the row, so it is translated
// once per row rather than once per cell.
const linesByLevel = computed(() => {
  const { row, kind, hasChildren } = props
  const isServiceGate = kind === 'section' && row.type === 'service'
  return Object.fromEntries(LEVELS.map((level) => {
    const lines = [t(`tenant_admin.access_matrix.levels.${level}`)]
    if (isServiceGate) {
      lines.push(t('tenant_admin.access_matrix.cell.service_gate', {
        capabilities: joined(row.user_capability, row.admin_capability),
      }))
      if (level === 'none' && hasChildren) lines.push(t('tenant_admin.access_matrix.cell.section_closed'))
    }
    else if (grantsFor(level)) {
      lines.push(t('tenant_admin.access_matrix.cell.grants', { capabilities: grantsFor(level) }))
    }
    return [level, lines]
  })) as Record<AccessMatrixLevel, string[]>
})

// A folder's gates are only the ones users open it through; agents whose profile lists the folder read it without
// any service gate, so its blocked line says so instead of implying nothing reaches it.
const blockedKey = computed(() => props.row.type === 'knowledge' && props.kind === 'item'
  ? 'tenant_admin.access_matrix.cell.blocked_folder'
  : 'tenant_admin.access_matrix.cell.blocked')

const blockedLine = (cell: AccessMatrixCell) => t(blockedKey.value, {
  granted: t(`tenant_admin.access_matrix.levels.${cell.rule_level}`),
  services: (cell.closed_gates ?? []).map(gate => props.gateLabels[gate] ?? gate).join(', '),
})

const describe = (tenant: AccessMatrixTenant, cell: AccessMatrixCell) => {
  const [levelLabel, ...rest] = linesByLevel.value[cell.level]
  const lines = [`${tenant.name} · ${levelLabel}`, ...rest]
  if (cell.closed_gates?.length) lines.push(blockedLine(cell))
  return lines.join('\n')
}

const descriptions = computed<Record<string, string>>(() => {
  const result: Record<string, string> = {}
  for (const tenant of props.tenants) {
    const cell = props.row.cells[tenant.id]
    if (cell) result[tenant.id] = describe(tenant, cell)
  }
  return result
})

const marks = computed<Record<string, AccessMatrixMark>>(() => {
  const result: Record<string, AccessMatrixMark> = {}
  for (const tenant of props.tenants) {
    const cell = props.row.cells[tenant.id]
    if (cell) result[tenant.id] = accessMatrixMark(cell.level, cell.rule_level, !!cell.closed_gates?.length)
  }
  return result
})

const aggregateDescription = (tenant: AccessMatrixTenant) =>
  `${tenant.name} · ${t('tenant_admin.access_matrix.cell.aggregate', { ...props.aggregates!.get(tenant.id)! })}`
</script>
