<template>
  <StructuralScreen>
    <StructuralColumn
      :title="t('tenant_admin.access_matrix.title')"
      :loading="accessMatrixIsPending && !lastAccessMatrix"
      size="large"
    >
      <div class="flex flex-col gap-4">
        <p class="text-sm text-surface-600 dark:text-surface-400">
          {{ t('tenant_admin.access_matrix.description') }}
        </p>

        <Message
          v-for="unavailableType in accessMatrix?.unavailable_types ?? []"
          :key="unavailableType"
          severity="warn"
          :closable="false"
        >
          {{ t(`tenant_admin.access_matrix.unavailable.${unavailableType}`) }}
        </Message>

        <!-- Built from the last matrix that loaded and the tenant list, not from the current request, so a failed
             request still leaves a way to pick other tenants. -->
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
          <!-- Applied when the list closes, not per click: each choice is one evaluation on the server. A chip
               removed while the list is closed applies at once. Its select-all is hidden, since all tenants are
               more than one request may name. -->
          <MultiSelect
            v-model="selectedTenantIds"
            :options="tenantOptions"
            option-label="name"
            option-value="id"
            display="chip"
            filter
            :show-toggle-all="false"
            :selection-limit="maxTenants"
            :loading="tenantsAreLoading"
            :max-selected-labels="3"
            :selected-items-label="t('tenant_admin.access_matrix.filters.tenants_selected', { count: selectedTenantIds.length })"
            :placeholder="t('tenant_admin.access_matrix.filters.tenants')"
            class="min-w-64"
            @show="tenantPickerIsOpen = true"
            @hide="onTenantPickerHide"
          >
            <template #footer>
              <div
                v-if="maxTenants"
                class="px-3 py-2 text-xs text-surface-500 dark:text-surface-400"
              >
                {{ t('tenant_admin.access_matrix.filters.tenants_limit', { max: maxTenants }) }}
              </div>
            </template>
          </MultiSelect>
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

        <Message
          v-if="appliedTenantIds?.length === 0"
          severity="info"
          :closable="false"
        >
          {{ t('tenant_admin.access_matrix.filters.no_tenant_selected') }}
        </Message>
        <Message
          v-else-if="accessMatrixError"
          severity="error"
          :closable="false"
        >
          {{ t('tenant_admin.access_matrix.load_error') }}
        </Message>
        <template v-else-if="accessMatrix">
          <Message
            v-if="!accessMatrix.tenants.length"
            severity="info"
            :closable="false"
          >
            {{ t('tenant_admin.access_matrix.no_tenants') }}
          </Message>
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
            :tenants="accessMatrix.tenants"
            :gate-labels="gateLabels"
            :aggregates="aggregates"
            :loading="accessMatrixIsLoading"
          />
        </template>
      </div>
    </StructuralColumn>
  </StructuralScreen>
</template>

<script setup lang="ts">
import type { AccessMatrixResponse, AccessMatrixRow, AccessMatrixTenant } from '~/sdk/client'

definePageMeta({ layout: 'sysadmin' })

const { t } = useI18n()

// Null until the user picks tenants: the server then evaluates its default ones (the first by name).
const appliedTenantIds = ref<string[] | null>(null)
const draftTenantIds = ref<string[] | null>(null)
const tenantPickerIsOpen = ref(false)

const { accessMatrix, accessMatrixIsPending, accessMatrixIsLoading, accessMatrixError }
  = useTenantAccessMatrix(appliedTenantIds)
const { tenants, tenantsAreLoading } = useTenantAdminList()

const lastAccessMatrix = shallowRef<AccessMatrixResponse>()
watch(accessMatrix, (matrix) => {
  if (matrix) lastAccessMatrix.value = matrix
}, { immediate: true })

const rows = computed<AccessMatrixRow[]>(() => lastAccessMatrix.value?.rows ?? [])
const maxTenants = computed(() => lastAccessMatrix.value?.max_tenants)

const nameFilter = ref('')
const selectedSections = ref<string[]>([])

const { nodes, sectionOptions, expandedKeys, expandAll, collapseAll, aggregates, visibleCount }
  = useAccessMatrixTree(rows, nameFilter, selectedSections)

// The server's order: names compared lower-cased, character by character.
const byName = (left: AccessMatrixTenant, right: AccessMatrixTenant) => {
  const leftName = left.name.toLowerCase()
  const rightName = right.name.toLowerCase()
  if (leftName === rightName) return 0
  return leftName < rightName ? -1 : 1
}

// Without the tenant list (still loading or failed), the matrix's own columns are what can be picked.
const tenantOptions = computed<AccessMatrixTenant[]>(() => tenants.value
  ? tenants.value.filter(tenant => tenant.state === 'active').sort(byName)
  : [...lastAccessMatrix.value?.tenants ?? []])

const applyTenantSelection = () => {
  if (draftTenantIds.value) appliedTenantIds.value = [...draftTenantIds.value]
}

// The selection limit stops clicks only; select-all shortcuts (Ctrl+A, shift-click ranges) still pass every
// option, so the setter keeps the tenants already picked and fills up with the new ones. A chip removed while the
// list is closed never reaches the list's hide event, so it applies at once.
const selectedTenantIds = computed<string[]>({
  get: () => draftTenantIds.value ?? (lastAccessMatrix.value?.tenants ?? []).map(tenant => tenant.id),
  set: (ids: string[]) => {
    const current = selectedTenantIds.value
    const limit = maxTenants.value
    draftTenantIds.value = limit
      ? [...ids.filter(id => current.includes(id)), ...ids.filter(id => !current.includes(id))].slice(0, limit)
      : ids
    if (!tenantPickerIsOpen.value) applyTenantSelection()
  },
})

const onTenantPickerHide = () => {
  tenantPickerIsOpen.value = false
  applyTenantSelection()
}

const gateLabels = computed<Record<string, string>>(() => Object.fromEntries(rows.value
  .filter(row => row.type === 'service' && row.parent_key == null)
  .map(row => [row.technical_name, row.label])))
</script>
