<template>
  <section class="flex flex-col gap-3 lg:min-h-0">
    <div>
      <h2 class="text-lg font-semibold">
        {{ t('tenant_admin.access_rules_transfer.review_title') }}
      </h2>
      <p class="text-sm text-surface-500 dark:text-surface-400">
        {{ t('tenant_admin.access_rules_transfer.review_subtitle', { tenant: destinationName }) }}
      </p>
    </div>
    <div class="flex shrink-0 flex-wrap items-center gap-2">
      <InputText
        v-if="hasManyRecords"
        v-model="search"
        class="w-full md:w-64"
        :placeholder="t('tenant_admin.access_rules_transfer.search')"
        :aria-label="t('tenant_admin.access_rules_transfer.search')"
      />
      <SelectButton
        v-model="changesOnly"
        :options="views"
        option-label="label"
        option-value="changesOnly"
        :allow-empty="false"
        class="ml-auto"
        :aria-label="t('tenant_admin.access_rules_transfer.views.label')"
        data-testid="access-rules-view"
      />
    </div>
    <div class="access-rules-table overflow-hidden rounded-lg border border-surface-200 lg:min-h-64 lg:overflow-y-auto dark:border-surface-700">
      <div class="access-rules-grid sticky top-0 z-10 !hidden border-b border-surface-200 bg-surface-0 px-4 py-2 lg:!grid dark:border-surface-700 dark:bg-surface-900">
        <span class="text-xs text-surface-500 dark:text-surface-400">{{ t('tenant_admin.access_rules_transfer.columns.name') }}</span>
        <div
          v-for="column in columns"
          :key="column.caption"
          class="min-w-0 last:col-span-2"
        >
          <p class="text-xs text-surface-500 dark:text-surface-400">
            {{ column.caption }}
          </p>
          <DashboardTruncatedText
            tag="p"
            :text="column.title"
            class="text-sm font-semibold"
          />
        </div>
      </div>
      <TenantAdminAccessRulesRecordGroup
        v-for="record in visibleRecords"
        :key="AccessRulesImportDraft.keyOf(record)"
        :record="record"
        :draft="draft"
        :labels="labels"
        :destination-name="destinationName"
        :initially-open="toggled[AccessRulesImportDraft.keyOf(record)] ?? AccessRulesImportDraft.differs(record)"
        :changes-only="changesOnly"
        @toggle="isOpen => toggled[AccessRulesImportDraft.keyOf(record)] = isOpen"
        @pick="(rule, picked) => emit('pick', AccessRulesImportDraft.pickKey(record, rule), picked)"
      />
      <p
        v-if="!visibleRecords.length"
        class="col-span-full p-4 text-sm text-surface-500 dark:text-surface-400"
      >
        {{ emptyText }}
      </p>
    </div>
  </section>
</template>

<script setup lang="ts">
import type { AccessRulesRecord } from '~/sdk/client'

import { AccessRulesImportDraft } from '~/utils/accessRulesImportDraft'

// Up to this many records, the list is short enough to find a role without a search.
const MANY_RECORDS = 10

const props = defineProps<{
  records: AccessRulesRecord[]
  draft: AccessRulesImportDraft
  sourceName: string
  destinationName: string
}>()
const emit = defineEmits<{ pick: [key: string, picked: boolean] }>()

const { t } = useI18n()
const { presets } = useAccessPresets()
const search = ref('')
// Searching unmounts the records it hides, so what the admin opened or closed is remembered here.
const toggled = ref<Record<string, boolean>>({})

const labels = computed(() => Object.fromEntries((presets.value ?? []).map(preset => [preset.rule, preset.name])))
const columns = computed(() => [
  { caption: t('tenant_admin.access_rules_transfer.columns.source'), title: props.sourceName },
  { caption: t('tenant_admin.access_rules_transfer.columns.destination'), title: props.destinationName },
  { caption: t('tenant_admin.access_rules_transfer.columns.applied_to'), title: t('tenant_admin.access_rules_transfer.columns.action') },
])

const hasManyRecords = computed(() => props.records.length > MANY_RECORDS)
const changesOnly = ref(props.records.some(AccessRulesImportDraft.differs))
const views = computed(() => [
  { label: t('tenant_admin.access_rules_transfer.views.changes'), changesOnly: true },
  { label: t('tenant_admin.access_rules_transfer.views.all'), changesOnly: false },
])

const visibleRecords = computed(() => {
  const term = search.value.trim().toLowerCase()
  const shown = changesOnly.value ? props.records.filter(AccessRulesImportDraft.differs) : props.records
  return shown.filter(record =>
    !term || (record.name ?? t('tenant_admin.access_rules_transfer.tenant_rules')).toLowerCase().includes(term))
})

const emptyText = computed(() => {
  if (!search.value.trim()) return t('tenant_admin.access_rules_transfer.no_changes')
  return changesOnly.value
    ? t('tenant_admin.access_rules_transfer.no_changed_role_found')
    : t('tenant_admin.access_rules_transfer.no_role_found')
})
</script>

<style>
/* Not scoped: the record and rule rows share the table's columns, which keeps them under the header's. */
.access-rules-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  align-items: center;
  gap: 0.5rem 0.75rem;
  min-height: calc(3.5rem + 1px);
}

.access-rules-action {
  display: grid;
  grid-template-columns: subgrid;
}

.access-rules-table > section:last-child > :last-child {
  border-bottom-width: 0;
}

@media (min-width: 1024px) {
  /* The columns after the first fit their content, and the 40% kept for the first caps them at 60% together. */
  .access-rules-table {
    display: grid;
    grid-template-columns: minmax(40%, 1fr) repeat(4, auto);
    column-gap: 1.5rem;
    align-content: start;
  }

  .access-rules-grid {
    grid-column: 1 / -1;
    grid-template-columns: subgrid;
    gap: 0.5rem 1.5rem;
  }

  .access-rules-table > section > :not(.access-rules-grid) {
    grid-column: 1 / -1;
  }
}
</style>
