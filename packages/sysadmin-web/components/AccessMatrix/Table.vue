<template>
  <div class="overflow-hidden rounded-lg border border-surface-200 dark:border-surface-700">
    <TreeTable
      v-model:expanded-keys="expandedKeys"
      :value="nodes"
      :loading="loading"
      scrollable
      scroll-height="calc(100vh - 20rem)"
      size="small"
      row-hover
      :indentation="1.25"
      :table-style="{ minWidth: 'max-content' }"
    >
      <!-- The frozen cell is sticky on top of the scrolling tenant columns, so it takes its row's opaque
           background (section tint or hover) instead of PrimeVue's header colour. -->
      <Column
        expander
        frozen
        :header="t('tenant_admin.access_matrix.columns.resource')"
        :style="{ width: '28rem', minWidth: '28rem', maxWidth: '28rem' }"
        :pt="labelColumnPt"
      >
        <template #body="{ node }">
          <AccessMatrixResourceLabel
            :row="node.data"
            :kind="node.kind"
            :child-count="node.childCount"
          />
        </template>
      </Column>
      <!-- One column holds every tenant: a TreeTable column per tenant costs a cell component each, which at
           40 tenants made expanding hundreds of rows take seconds. Each mark names its tenant for screen readers. -->
      <Column :pt="TENANT_COLUMN_PT">
        <template #header>
          <div class="flex">
            <NuxtLink
              v-for="tenant in tenants"
              :key="tenant.id"
              v-tooltip.top="{ value: `${t('tenant_admin.access_matrix.open_tenant')}: ${tenant.name}`, showDelay: 300 }"
              :to="localePath(`/tenants/${tenant.id}/overview`)"
              class="flex w-28 shrink-0 flex-col items-center text-center hover:underline"
            >
              <span class="max-w-24 truncate text-sm font-semibold">{{ tenant.name }}</span>
              <span class="max-w-24 truncate text-xs font-normal text-surface-500 dark:text-surface-400">
                {{ tenant.id }}
              </span>
            </NuxtLink>
          </div>
        </template>
        <template #body="{ node }">
          <AccessMatrixRowCells
            :row="node.data"
            :kind="node.kind"
            :has-children="node.childCount > 0"
            :tenants="tenants"
            :aggregates="aggregates.get(node.key)"
            :gate-labels="gateLabels"
          />
        </template>
      </Column>
    </TreeTable>
  </div>
</template>

<script setup lang="ts">
import type { AccessMatrixAggregate, AccessMatrixTreeNode } from '~/composables/access-matrix/useAccessMatrixTree'
import type { AccessMatrixTenant } from '~/sdk/client'

defineProps<{
  nodes: AccessMatrixTreeNode[]
  tenants: AccessMatrixTenant[]
  gateLabels: Record<string, string>
  aggregates: Map<string, Map<string, AccessMatrixAggregate>>
  loading: boolean
}>()

const expandedKeys = defineModel<Record<string, boolean>>('expandedKeys', { required: true })

const { t } = useI18n()
const localePath = useLocalePath()

const TENANT_COLUMN_PT = {
  headerCell: { class: '!px-0' },
  bodyCell: { class: '!px-0' },
}

const labelColumnPt = {
  headerCell: { class: '!border-r' },
  bodyCell: { class: '!bg-inherit !border-r' },
  nodeToggleButton: ({ context }: { context: { node: AccessMatrixTreeNode } }) => ({
    'aria-label': t('tenant_admin.access_matrix.row.toggle', { name: context.node.data.label }),
  }),
}
</script>
