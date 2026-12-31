<template>
  <section class="contents">
    <div
      class="access-rules-grid border-b border-surface-200 px-4 py-2 dark:border-surface-700"
      :class="hasChanges ? 'bg-surface-50 dark:bg-surface-800/50' : ''"
    >
      <div class="col-span-2 flex min-w-0 items-center gap-1 lg:col-span-1">
        <button
          type="button"
          class="flex min-h-10 min-w-0 items-center gap-2 text-left"
          :aria-expanded="isOpen"
          :disabled="!canOpen"
          @click="toggle"
        >
          <i
            class="pi pi-chevron-right shrink-0 text-xs transition-transform"
            :class="[isOpen ? 'rotate-90' : '', canOpen ? '' : 'invisible']"
            aria-hidden="true"
          />
          <i
            v-if="record.name === null"
            class="pi pi-building w-5 shrink-0 text-center text-surface-500 dark:text-surface-400"
            aria-hidden="true"
          />
          <template v-else>
            <Icon
              name="mage:book"
              class="size-5 shrink-0 text-surface-500 dark:text-surface-400"
              aria-hidden="true"
            />
            <span class="sr-only">{{ t('tenant_admin.access_rules_transfer.role') }}</span>
          </template>
          <span
            class="min-w-0 truncate"
            :class="hasChanges ? 'font-semibold' : 'font-medium text-surface-500 dark:text-surface-400'"
            :title="title"
          >{{ title }}</span>
          <Tag
            v-if="record.status === 'new'"
            :value="t('tenant_admin.access_rules_transfer.new')"
            severity="success"
            class="shrink-0"
          />
          <span
            v-if="hiddenWarnings"
            class="flex shrink-0 items-center gap-1 text-sm text-orange-700 dark:text-orange-300"
            :title="t('tenant_admin.access_rules_transfer.warnings', hiddenWarnings)"
          >
            <i
              class="pi pi-exclamation-triangle"
              aria-hidden="true"
            />
            <span aria-hidden="true">{{ hiddenWarnings }}</span>
            <span class="sr-only">{{ t('tenant_admin.access_rules_transfer.warnings', hiddenWarnings) }}</span>
          </span>
        </button>
        <!-- PrimeVue shows a tooltip on hover or on focus, never both, so the wrapper takes the hover. -->
        <span
          v-if="hint"
          v-tooltip.top="hint"
          class="flex shrink-0"
        >
          <button
            v-tooltip.focus.top="hint"
            type="button"
            class="flex size-10 items-center justify-center text-surface-500 hover:text-surface-900 dark:text-surface-400 dark:hover:text-surface-0"
            :aria-label="hint"
          >
            <i
              class="pi pi-info-circle"
              aria-hidden="true"
            />
          </button>
        </span>
      </div>
      <template v-if="presence">
        <div class="pl-12 lg:pl-0">
          <span class="text-xs text-surface-500 lg:hidden">{{ t('tenant_admin.access_rules_transfer.source') }}</span>
          <TenantAdminAccessRulesPresence
            :state="presence.source"
            :muted="!hasChanges"
          />
        </div>
        <div>
          <span class="text-xs text-surface-500 lg:hidden">{{ t('tenant_admin.access_rules_transfer.destination') }}</span>
          <TenantAdminAccessRulesPresence
            :state="presence.destination"
            :muted="!hasChanges"
          />
        </div>
      </template>
      <template v-else>
        <div class="hidden lg:block" />
        <div class="hidden lg:block" />
      </template>
      <div class="access-rules-action col-span-2 pl-12 text-sm text-surface-500 lg:pl-0 dark:text-surface-400">
        <TenantAdminAccessRulesChoice
          v-if="record.status === 'new'"
          :model-value="draft.roleChoice(record)"
          :action="record.rules_to_add?.length ? 'add_all' : 'add'"
          :subject="title"
          class="text-surface-900 dark:text-surface-0"
          @update:model-value="pickRole"
        />
        <span
          v-else
          class="col-span-2"
        >{{ summary }}</span>
      </div>
    </div>

    <template v-if="isOpen">
      <p
        v-if="record.name === null && draft.clearsTenantRules"
        class="border-b border-surface-200 py-2 pl-16 pr-4 text-sm text-orange-700 dark:border-surface-700 dark:text-orange-300"
      >
        {{ t('tenant_admin.access_rules_transfer.clears_tenant_rules') }}
      </p>
      <p
        v-if="!hasRules"
        class="border-b border-surface-200 py-3 pl-16 pr-4 text-sm text-surface-500 dark:border-surface-700 dark:text-surface-400"
      >
        {{ t('tenant_admin.access_rules_transfer.no_rules') }}
      </p>
      <TenantAdminAccessRulesRuleRow
        v-for="rule in record.rules_to_add"
        :key="rule"
        :model-value="draft.isPicked(record, rule)"
        :rule="rule"
        :label="labels[rule]"
        :note="limitNote(rule)"
        source="present"
        destination="missing"
        action="add"
        :record-title="title"
        @update:model-value="picked => emit('pick', rule, picked)"
      />
      <TenantAdminAccessRulesRuleRow
        v-for="rule in record.rules_to_remove"
        :key="rule"
        :model-value="draft.isPicked(record, rule)"
        :rule="rule"
        :label="labels[rule]"
        :note="lossNote(rule)"
        source="missing"
        destination="present"
        action="remove"
        :record-title="title"
        @update:model-value="picked => emit('pick', rule, picked)"
      />
      <template v-if="!changesOnly && record.status === 'differs' && record.unchanged_rules?.length">
        <button
          type="button"
          class="flex min-h-11 w-full items-center gap-3 border-b border-surface-200 pl-16 pr-4 text-left text-sm text-surface-500 hover:bg-surface-50 dark:border-surface-700 dark:text-surface-400 dark:hover:bg-surface-800"
          :aria-expanded="showsUnchanged"
          @click="showsUnchanged = !showsUnchanged"
        >
          <i
            class="pi pi-chevron-right text-xs transition-transform"
            :class="showsUnchanged ? 'rotate-90' : ''"
            aria-hidden="true"
          />
          {{ t('tenant_admin.access_rules_transfer.same_rules', record.unchanged_rules.length) }}
        </button>
        <template v-if="showsUnchanged">
          <TenantAdminAccessRulesRuleRow
            v-for="rule in record.unchanged_rules"
            :key="rule"
            :rule="rule"
            :label="labels[rule]"
            source="present"
            destination="present"
          />
        </template>
      </template>
      <TenantAdminAccessRulesRuleRow
        v-for="rule in storedRules"
        :key="rule"
        :rule="rule"
        :label="labels[rule]"
        destination="present"
      />
    </template>
  </section>
</template>

<script setup lang="ts">
import type { AccessRulesPresenceState } from './AccessRulesPresence.vue'
import type { AccessRulesRecord } from '~/sdk/client'

import { AccessRulesImportDraft } from '~/utils/accessRulesImportDraft'

const props = defineProps<{
  record: AccessRulesRecord
  draft: AccessRulesImportDraft
  labels: Record<string, string>
  destinationName: string
  initiallyOpen: boolean
  changesOnly: boolean
}>()
const emit = defineEmits<{ pick: [rule: string, picked: boolean], toggle: [isOpen: boolean] }>()

const PRESENCE: Partial<Record<AccessRulesRecord['status'], { source: AccessRulesPresenceState, destination: AccessRulesPresenceState }>> = {
  new: { source: 'present', destination: 'missing' },
  same: { source: 'present', destination: 'present' },
  not_in_file: { source: 'not_in_file', destination: 'present' },
}

const { t } = useI18n()
const open = ref(props.initiallyOpen)
const showsUnchanged = ref(false)

const title = computed(() => props.record.name ?? t('tenant_admin.access_rules_transfer.tenant_rules'))
const hasChanges = computed(() => AccessRulesImportDraft.differs(props.record))
const presence = computed(() => PRESENCE[props.record.status])

const storedRules = computed(() => ['same', 'not_in_file'].includes(props.record.status) ? props.record.unchanged_rules ?? [] : [])
const hasRules = computed(() => props.record.status === 'differs' || storedRules.value.length > 0 || !!props.record.rules_to_add?.length)

// The tenant's own default-assistant rules are never listed, so a role with nothing else has nothing to show.
const canOpen = computed(() => hasRules.value || !props.record.own_assistant_rules?.length)
const isOpen = computed(() => open.value && canOpen.value)

const toggle = () => {
  open.value = !open.value
  emit('toggle', open.value)
}

const pickRole = (picked: boolean | null) => {
  if (picked === null) return
  const rules = props.record.rules_to_add ?? []
  for (const rule of rules.length ? rules : ['']) emit('pick', rule, picked)
}

const hint = computed(() => {
  const isTenant = props.record.name === null
  if (props.record.status === 'not_in_file') {
    return isTenant
      ? t('tenant_admin.access_rules_transfer.hints.tenant_not_in_file')
      : t('tenant_admin.access_rules_transfer.hints.role_not_in_file', { tenant: props.destinationName })
  }
  return isTenant ? t('tenant_admin.access_rules_transfer.hints.tenant_rules') : undefined
})

const summary = computed(() => {
  if (props.record.status === 'not_in_file') return t('tenant_admin.access_rules_transfer.kept')
  if (props.record.status === 'same') return t('tenant_admin.access_rules_transfer.no_change')
  if (isOpen.value) return ''
  const count = props.draft.changeCountOf(props.record)
  return count
    ? t('tenant_admin.access_rules_transfer.changes', count)
    : t('tenant_admin.access_rules_transfer.no_change')
})

// An open record shows each warning on its rule, so the header only counts them while they are out of sight.
const hiddenWarnings = computed(() => isOpen.value ? 0 : props.draft.warningCountOf(props.record))

const limitNote = (rule: string): string | undefined => {
  const limit = props.draft.limitOf(props.record, rule)
  return limit && t(`tenant_admin.access_rules_transfer.${limit}`)
}

const lossNote = (rule: string): string | undefined => {
  const roles = props.draft.rolesLosingAccess(props.record, rule)
  return roles.length ? t('tenant_admin.access_rules_transfer.ends_access', { roles: roles.join(', ') }) : undefined
}
</script>
