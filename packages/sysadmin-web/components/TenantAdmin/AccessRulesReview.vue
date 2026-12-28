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
    <InputText
      v-if="hasManyRecords"
      v-model="search"
      class="w-full shrink-0 md:w-64"
      :placeholder="t('tenant_admin.access_rules_transfer.search')"
      :aria-label="t('tenant_admin.access_rules_transfer.search')"
    />
    <div class="access-rules-table overflow-hidden rounded-lg border border-surface-200 lg:min-h-64 lg:overflow-y-auto dark:border-surface-700">
      <div class="access-rules-grid sticky top-0 z-10 !hidden border-b border-surface-200 bg-surface-0 px-4 py-2 lg:!grid dark:border-surface-700 dark:bg-surface-900">
        <span class="text-xs text-surface-500 dark:text-surface-400">{{ t('tenant_admin.access_rules_transfer.columns.name') }}</span>
        <div
          v-for="column in columns"
          :key="column.caption"
          class="min-w-0"
        >
          <p class="text-xs text-surface-500 dark:text-surface-400">
            {{ column.caption }}
          </p>
          <p
            class="truncate text-sm font-semibold"
            :title="column.title"
          >
            {{ column.title }}
          </p>
        </div>
      </div>
      <TenantAdminAccessRulesRecordGroup
        v-for="record in visibleRecords"
        :key="AccessRulesImportDraft.keyOf(record)"
        :record="record"
        :draft="draft"
        :labels="labels"
        :destination-name="destinationName"
        :initially-open="toggled[AccessRulesImportDraft.keyOf(record)] ?? opensAtStart(record)"
        @toggle="isOpen => toggled[AccessRulesImportDraft.keyOf(record)] = isOpen"
        @pick="(rule, picked) => emit('pick', AccessRulesImportDraft.pickKey(record, rule), picked)"
      />
      <p
        v-if="!visibleRecords.length"
        class="p-4 text-sm text-surface-500 dark:text-surface-400"
      >
        {{ t('tenant_admin.access_rules_transfer.no_role_found') }}
      </p>
    </div>
  </section>
</template>

<script setup lang="ts">
import type { AccessRulesRecord } from '~/sdk/client'

import { AccessRulesImportDraft } from '~/utils/accessRulesImportDraft'

// Beyond this many records, opening every difference would bury the list, so only the first one starts open.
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
const differs = (record: AccessRulesRecord): boolean => record.status === 'new' || record.status === 'differs'
const opensAtStart = (record: AccessRulesRecord): boolean =>
  hasManyRecords.value ? record === props.records.find(differs) : differs(record)

const visibleRecords = computed(() => {
  const term = search.value.trim().toLowerCase()
  return props.records.filter(record =>
    !term || (record.name ?? t('tenant_admin.access_rules_transfer.tenant_rules')).toLowerCase().includes(term))
})
</script>

<style>
/* Not scoped: the record and rule rows share this grid, which keeps their columns under the header's. */
.access-rules-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  align-items: center;
  gap: 0.5rem 0.75rem;
  min-height: calc(3.5rem + 1px);
}

.access-rules-table > section:last-child > :last-child {
  border-bottom-width: 0;
}

@media (min-width: 1024px) {
  .access-rules-grid {
    grid-template-columns: minmax(0, 1fr) 9rem 10rem 13rem;
  }
}
</style>
