<template>
  <StructuralScreen>
    <StructuralColumn
      :title="t('tenant_admin.access_matrix.title')"
      :loading="accessMatrixIsLoading"
      size="large"
    >
      <div class="flex flex-col gap-4">
        <p class="text-sm text-surface-600 dark:text-surface-400">
          {{ t('tenant_admin.access_matrix.description') }}
        </p>
        <div class="flex flex-wrap items-center gap-3 text-sm">
          <span
            v-for="level in LEVELS"
            :key="level"
            class="flex items-center gap-1.5 text-surface-600 dark:text-surface-400"
          >
            <AccessMatrixLevelTag
              :cell="{ level, rule_level: level }"
              :gate-labels="{}"
            />
            {{ t(`tenant_admin.access_matrix.legend.${level}`) }}
          </span>
          <span class="flex items-center gap-1.5 text-surface-600 dark:text-surface-400">
            <i class="pi pi-lock text-xs" />
            {{ t('tenant_admin.access_matrix.legend.limited') }}
          </span>
        </div>

        <Message
          v-if="accessMatrixError"
          severity="error"
          :closable="false"
        >
          {{ t('tenant_admin.access_matrix.load_error') }}
        </Message>
        <Message
          v-for="unavailableType in accessMatrix?.unavailable_types ?? []"
          :key="unavailableType"
          severity="warn"
          :closable="false"
        >
          {{ t(`tenant_admin.access_matrix.unavailable.${unavailableType}`) }}
        </Message>

        <template v-if="accessMatrix">
          <Message
            v-if="!accessMatrix.tenants.length"
            severity="info"
            :closable="false"
          >
            {{ t('tenant_admin.access_matrix.no_tenants') }}
          </Message>
          <div class="flex flex-wrap gap-3">
            <MultiSelect
              v-model="selectedTypes"
              :options="typeOptions"
              option-label="label"
              option-value="value"
              display="chip"
              :placeholder="t('tenant_admin.access_matrix.filters.types')"
              class="min-w-64"
            />
            <InputText
              v-model="nameFilter"
              :placeholder="t('tenant_admin.access_matrix.filters.name_placeholder')"
              class="min-w-64"
            />
            <MultiSelect
              v-model="selectedTenantIds"
              :options="accessMatrix.tenants"
              option-label="name"
              option-value="id"
              display="chip"
              filter
              :placeholder="t('tenant_admin.access_matrix.filters.tenants')"
              class="min-w-64"
            />
          </div>
          <AccessMatrixTable
            :rows="visibleRows"
            :tenants="visibleTenants"
            :gate-labels="gateLabels"
          />
        </template>
      </div>
    </StructuralColumn>
  </StructuralScreen>
</template>

<script setup lang="ts">
import type { AccessMatrixLevel, AccessMatrixResourceType, AccessMatrixRow } from '~/sdk/client'

definePageMeta({ layout: 'sysadmin' })

const LEVELS: AccessMatrixLevel[] = ['none', 'user', 'admin']

const { t } = useI18n()

const { accessMatrix, accessMatrixIsLoading, accessMatrixError } = useTenantAccessMatrix()

const rows = computed<AccessMatrixRow[]>(() => accessMatrix.value?.rows ?? [])

const selectedTypes = ref<AccessMatrixResourceType[]>([])
const nameFilter = ref('')
// Deselected rather than selected tenants are stored, so a tenant created later is shown by default.
const deselectedTenantIds = ref<string[]>([])

const typeOptions = computed(() => [...new Set(rows.value.map(row => row.type))].map(type => ({
  value: type,
  label: t(`tenant_admin.access_matrix.types.${type}`),
})))

const selectedTenantIds = computed<string[]>({
  get: () => (accessMatrix.value?.tenants ?? [])
    .map(tenant => tenant.id)
    .filter(id => !deselectedTenantIds.value.includes(id)),
  set: (ids: string[]) => {
    deselectedTenantIds.value = (accessMatrix.value?.tenants ?? [])
      .map(tenant => tenant.id)
      .filter(id => !ids.includes(id))
  },
})

const visibleTenants = computed(() => (accessMatrix.value?.tenants ?? [])
  .filter(tenant => !deselectedTenantIds.value.includes(tenant.id)))

const rowsByKey = computed(() => new Map(rows.value.map(row => [row.key, row])))

const childrenByParent = computed(() => {
  const children = new Map<string, AccessMatrixRow[]>()
  for (const row of rows.value) {
    if (row.parent_key) children.set(row.parent_key, [...(children.get(row.parent_key) ?? []), row])
  }
  return children
})

const matchesName = (row: AccessMatrixRow, needle: string) =>
  row.label.toLowerCase().includes(needle) || row.technical_name.toLowerCase().includes(needle)

// A row stays when it, its parent or one of its children matches, so a namespace hit keeps its database in view.
const nameMatchedKeys = computed<Set<string> | null>(() => {
  const needle = nameFilter.value.trim().toLowerCase()
  if (!needle) return null
  const keys = new Set<string>()
  for (const row of rows.value) {
    if (!matchesName(row, needle)) continue
    keys.add(row.key)
    const parent = row.parent_key ? rowsByKey.value.get(row.parent_key) : undefined
    if (parent) keys.add(parent.key)
    for (const child of childrenByParent.value.get(row.key) ?? []) keys.add(child.key)
  }
  return keys
})

const visibleRows = computed(() => rows.value.filter(row =>
  (!selectedTypes.value.length || selectedTypes.value.includes(row.type))
  && (nameMatchedKeys.value === null || nameMatchedKeys.value.has(row.key))))

const gateLabels = computed<Record<string, string>>(() => Object.fromEntries(rows.value
  .filter(row => row.type === 'service' && row.parent_key == null)
  .map(row => [row.technical_name, row.label])))
</script>
