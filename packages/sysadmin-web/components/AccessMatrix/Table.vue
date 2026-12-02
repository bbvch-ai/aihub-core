<template>
  <DataTable
    :value="displayRows"
    data-key="key"
    scrollable
    scroll-height="70vh"
    size="small"
    :row-class="rowClass"
  >
    <Column
      frozen
      class="min-w-80"
    >
      <template #body="{ data }">
        <div
          v-if="isTypeHeader(data)"
          class="flex items-center gap-2 font-bold"
        >
          {{ t(`tenant_admin.access_matrix.types.${data.typeHeader}`) }}
          <span class="text-xs font-normal text-surface-500">{{ data.count }}</span>
        </div>
        <div
          v-else
          v-tooltip.top="{ value: rowTooltip(data), showDelay: 300 }"
          class="flex min-w-0 items-center gap-2"
          :class="{ 'pl-6': (data.depth ?? 0) > 0 }"
        >
          <Icon
            v-if="data.icon"
            :name="data.icon"
            class="shrink-0"
          />
          <div class="flex min-w-0 flex-col">
            <span
              class="truncate"
              :class="{ 'font-semibold': isHeader(data) }"
            >{{ data.label }}</span>
            <span class="truncate text-xs text-surface-500">{{ data.technical_name }}</span>
          </div>
          <Tag
            v-if="data.unaddressable"
            v-tooltip.top="{ value: t('tenant_admin.access_matrix.row.unaddressable_tooltip'), showDelay: 0 }"
            :value="t('tenant_admin.access_matrix.row.unaddressable_label')"
            severity="warn"
            icon="pi pi-exclamation-triangle"
          />
        </div>
      </template>
    </Column>
    <Column
      v-for="tenant in tenants"
      :key="tenant.id"
      class="min-w-36"
    >
      <template #header>
        <NuxtLink
          v-tooltip.top="{ value: t('tenant_admin.access_matrix.open_tenant'), showDelay: 300 }"
          :to="localePath(`/tenants/${tenant.id}/overview`)"
          class="flex flex-col hover:underline"
        >
          <span class="font-semibold">{{ tenant.name }}</span>
          <span class="text-xs font-normal text-surface-500">{{ tenant.id }}</span>
        </NuxtLink>
      </template>
      <template #body="{ data }">
        <AccessMatrixLevelTag
          v-if="!isTypeHeader(data) && data.cells?.[tenant.id]"
          :cell="data.cells[tenant.id]"
          :gate-labels="gateLabels"
        />
      </template>
    </Column>
  </DataTable>
</template>

<script setup lang="ts">
import type { AccessMatrixResourceType, AccessMatrixRow, AccessMatrixTenant } from '~/sdk/client'

type TypeHeaderRow = { key: string, typeHeader: AccessMatrixResourceType, count: number }
type DisplayRow = AccessMatrixRow | TypeHeaderRow

const props = defineProps<{
  rows: AccessMatrixRow[]
  tenants: AccessMatrixTenant[]
  gateLabels: Record<string, string>
}>()

const { t } = useI18n()
const localePath = useLocalePath()

// One header row per type instead of PrimeVue's rowGroupMode: its group header cell is not frozen, so the type
// label would scroll away sideways with the tenant columns.
const displayRows = computed<DisplayRow[]>(() => {
  const counts = new Map<AccessMatrixResourceType, number>()
  for (const row of props.rows) counts.set(row.type, (counts.get(row.type) ?? 0) + 1)
  const result: DisplayRow[] = []
  let currentType: AccessMatrixResourceType | null = null
  for (const row of props.rows) {
    if (row.type !== currentType) {
      currentType = row.type
      result.push({ key: `type:${row.type}`, typeHeader: row.type, count: counts.get(row.type) ?? 0 })
    }
    result.push(row)
  }
  return result
})

const isTypeHeader = (row: DisplayRow): row is TypeHeaderRow => 'typeHeader' in row

const isHeader = (row: AccessMatrixRow) => row.rule == null && !row.unaddressable

const rowClass = (row: DisplayRow) => (isTypeHeader(row) ? 'bg-surface-100 dark:bg-surface-800' : undefined)

const rowTooltip = (row: AccessMatrixRow) => {
  const lines: string[] = []
  if (row.rule) lines.push(t('tenant_admin.access_matrix.row.rule', { rule: row.rule }))
  if (row.type === 'process' && row.parent_key == null && !row.unaddressable) {
    lines.push(t('tenant_admin.access_matrix.row.no_class_rule'))
  }
  if (row.type === 'knowledge' && row.parent_key == null && row.rule) {
    lines.push(t('tenant_admin.access_matrix.row.database_rule'))
  }
  return lines.join('\n') || undefined
}
</script>
