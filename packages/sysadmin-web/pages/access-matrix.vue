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
          <div class="flex flex-wrap items-center gap-3">
            <IconField>
              <InputIcon class="pi pi-search" />
              <InputText
                v-model="nameFilter"
                :placeholder="t('tenant_admin.access_matrix.filters.name_placeholder')"
                :aria-label="t('tenant_admin.access_matrix.filters.name_placeholder')"
                class="min-w-64"
              />
            </IconField>
            <MultiSelect
              v-model="selectedSections"
              :options="sectionOptions"
              option-label="label"
              option-value="value"
              display="chip"
              filter
              :placeholder="t('tenant_admin.access_matrix.filters.sections')"
              class="min-w-64"
            >
              <template #option="{ option }">
                <div class="flex items-center gap-2">
                  <Icon
                    v-if="option.icon"
                    :name="option.icon"
                    class="text-surface-500 dark:text-surface-400"
                  />
                  {{ option.label }}
                </div>
              </template>
            </MultiSelect>
            <MultiSelect
              v-model="selectedTenantIds"
              :options="accessMatrix.tenants"
              option-label="name"
              option-value="id"
              display="chip"
              filter
              :max-selected-labels="3"
              :selected-items-label="t('tenant_admin.access_matrix.filters.tenants_selected', { count: selectedTenantIds.length })"
              :placeholder="t('tenant_admin.access_matrix.filters.tenants')"
              class="min-w-64"
            />
            <div class="ml-auto flex items-center gap-1">
              <Button
                text
                size="small"
                severity="secondary"
                icon="pi pi-angle-double-down"
                :label="t('tenant_admin.access_matrix.filters.expand_all')"
                @click="expandAll"
              />
              <Button
                text
                size="small"
                severity="secondary"
                icon="pi pi-angle-double-up"
                :label="t('tenant_admin.access_matrix.filters.collapse_all')"
                @click="collapseAll"
              />
            </div>
          </div>
          <AccessMatrixLegend />
          <Message
            v-if="!visibleCount"
            severity="secondary"
            :closable="false"
          >
            {{ t('tenant_admin.access_matrix.no_matching_rows') }}
          </Message>
          <AccessMatrixTable
            v-else
            v-model:expanded-keys="expandedKeys"
            :nodes="nodes"
            :tenants="visibleTenants"
            :gate-labels="gateLabels"
            :aggregates="aggregates"
          />
        </template>
      </div>
    </StructuralColumn>
  </StructuralScreen>
</template>

<script setup lang="ts">
import type { AccessMatrixRow } from '~/sdk/client'

definePageMeta({ layout: 'sysadmin' })

const { t } = useI18n()

const { accessMatrix, accessMatrixIsLoading, accessMatrixError } = useTenantAccessMatrix()

const rows = computed<AccessMatrixRow[]>(() => accessMatrix.value?.rows ?? [])

const nameFilter = ref('')
const selectedSections = ref<string[]>([])
// Deselected rather than selected tenants are stored, so a tenant created later is shown by default.
const deselectedTenantIds = ref<string[]>([])

const { nodes, sectionOptions, expandedKeys, expandAll, collapseAll, aggregates, visibleCount }
  = useAccessMatrixTree(rows, nameFilter, selectedSections)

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

const gateLabels = computed<Record<string, string>>(() => Object.fromEntries(rows.value
  .filter(row => row.type === 'service' && row.parent_key == null)
  .map(row => [row.technical_name, row.label])))
</script>
