<template>
  <div class="flex flex-col gap-2">
    <p class="text-xs text-surface-500 dark:text-surface-400">
      {{ t('tenant_admin.access_rules_transfer.title') }}
    </p>
    <div class="flex flex-wrap gap-2">
      <Button
        :label="t('tenant_admin.access_rules_transfer.export')"
        icon="pi pi-download"
        severity="secondary"
        :loading="isExporting"
        data-testid="access-rules-export"
        @click="exportFile"
      />
      <Button
        :label="t('tenant_admin.access_rules_transfer.import')"
        icon="pi pi-upload"
        severity="secondary"
        data-testid="access-rules-import"
        @click="fileInput?.click()"
      />
      <input
        ref="fileInput"
        type="file"
        accept=".yaml,.yml,.txt,text/plain,application/yaml"
        class="hidden"
        :aria-label="t('tenant_admin.access_rules_transfer.import')"
        @change="readFile"
      >
    </div>

    <Dialog
      v-model:visible="dialogOpen"
      modal
      :header="t('tenant_admin.access_rules_transfer.preview_title', { file: fileName })"
      class="w-full max-w-5xl"
      @hide="reset"
    >
      <Message
        v-if="errorMessage"
        severity="error"
        :closable="false"
        data-testid="access-rules-error"
      >
        {{ errorMessage }}
      </Message>

      <template v-if="records.length">
        <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
          <p class="text-sm text-surface-500 dark:text-surface-400">
            {{ t('tenant_admin.access_rules_transfer.summary', summary) }}
          </p>
          <label class="flex items-center gap-2 text-sm">
            <Checkbox
              v-model="changesOnly"
              binary
            />
            {{ t('tenant_admin.access_rules_transfer.changes_only') }}
          </label>
        </div>

        <div class="grid min-h-80 grid-cols-[16rem_minmax(0,1fr)] overflow-hidden rounded-lg border border-surface-200 dark:border-surface-700">
          <div class="flex flex-col border-r border-surface-200 dark:border-surface-700">
            <div class="p-2">
              <InputText
                v-model="search"
                class="w-full"
                size="small"
                :placeholder="t('tenant_admin.access_rules_transfer.search')"
                :aria-label="t('tenant_admin.access_rules_transfer.search')"
              />
            </div>
            <div class="max-h-96 overflow-y-auto">
              <button
                v-for="record in visibleRecords"
                :key="keyOf(record)"
                type="button"
                class="flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-surface-100 dark:hover:bg-surface-800"
                :class="keyOf(record) === selectedKey ? 'bg-surface-100 dark:bg-surface-800' : ''"
                @click="selectedKey = keyOf(record)"
              >
                <span class="min-w-0 flex-1 truncate">{{ labelOf(record) }}</span>
                <Tag
                  v-if="record.status !== 'exists'"
                  :value="t(`tenant_admin.access_rules_transfer.status.${record.status}`)"
                  :severity="record.status === 'new' ? 'success' : 'secondary'"
                />
                <span
                  v-if="countsOf(record).added"
                  class="text-xs text-green-600 dark:text-green-400"
                >+{{ countsOf(record).added }}</span>
                <span
                  v-if="countsOf(record).removed"
                  class="text-xs text-red-600 dark:text-red-400"
                >−{{ countsOf(record).removed }}</span>
              </button>
            </div>
          </div>

          <div
            v-if="selected"
            class="flex min-w-0 flex-col gap-3 p-3"
          >
            <div class="flex flex-wrap items-center justify-between gap-2">
              <p class="text-sm font-medium">
                {{ labelOf(selected) }}
              </p>
              <Select
                v-if="selected.allowed_actions?.length"
                v-model="actions[keyOf(selected)]"
                :options="actionOptions(selected)"
                option-label="label"
                option-value="value"
                class="w-48"
                :aria-label="t('tenant_admin.access_rules_transfer.action')"
              />
              <span
                v-else
                class="text-sm text-surface-500"
              >{{ t('tenant_admin.access_rules_transfer.matches_file') }}</span>
            </div>
            <p
              v-if="outcomeOf(selected)?.description"
              class="text-xs text-surface-500 dark:text-surface-400"
            >
              {{ t('tenant_admin.access_rules_transfer.description', { description: outcomeOf(selected)?.description }) }}
            </p>
            <TenantAdminAccessRulesDiff
              :current-rules="selected.current_rules ?? []"
              :after-rules="outcomeOf(selected)?.rules ?? selected.current_rules ?? []"
            />
          </div>
          <p
            v-else
            class="p-3 text-sm text-surface-500"
          >
            {{ t('tenant_admin.access_rules_transfer.no_changes') }}
          </p>
        </div>
      </template>

      <template #footer>
        <Button
          :label="t('tenant_admin.access_rules_transfer.cancel')"
          severity="secondary"
          text
          data-testid="access-rules-cancel"
          @click="dialogOpen = false"
        />
        <Button
          :label="changeCount ? t('tenant_admin.access_rules_transfer.apply_count', { count: changeCount }) : t('tenant_admin.access_rules_transfer.apply')"
          icon="pi pi-check"
          :loading="isImporting"
          :disabled="!changeCount || isPreviewing"
          data-testid="access-rules-apply"
          @click="applyImport"
        />
      </template>
    </Dialog>
  </div>
</template>

<script setup lang="ts">
import type { AccessRulesImportAction, AccessRulesRecord, AccessRulesRecordOutcome } from '~/sdk/client'

const TENANT_RULES_KEY = ''

const props = defineProps<{ tenantId: string }>()

const { t } = useI18n()
const toast = useToast()
const describeError = useOpenwebuiModError()
const { exportAccessRules, isExporting } = useExportAccessRules()
const { previewAccessRulesImport, isPreviewing } = usePreviewAccessRulesImport()
const { importAccessRules, isImporting } = useImportAccessRules()

const fileInput = ref<HTMLInputElement | null>(null)
const dialogOpen = ref(false)
const fileName = ref('')
const content = ref('')
const records = ref<AccessRulesRecord[]>([])
const previewFingerprint = ref<string | null>(null)
const actions = ref<Record<string, AccessRulesImportAction>>({})
const selectedKey = ref<string | null>(null)
const search = ref('')
const changesOnly = ref(true)
const errorMessage = ref<string | null>(null)

const keyOf = (record: AccessRulesRecord): string => record.name ?? TENANT_RULES_KEY
const labelOf = (record: AccessRulesRecord): string => record.name ?? t('tenant_admin.access_rules_transfer.tenant_rules')
const outcomeOf = (record: AccessRulesRecord): AccessRulesRecordOutcome | undefined => {
  const action = actions.value[keyOf(record)]
  return action ? record.outcomes?.[action] : undefined
}
const countsOf = (record: AccessRulesRecord) => {
  const outcome = outcomeOf(record)
  return { added: outcome?.rules_added?.length ?? 0, removed: outcome?.rules_removed?.length ?? 0 }
}
const changesAnything = (record: AccessRulesRecord): boolean => {
  const outcome = outcomeOf(record)
  return Boolean(outcome && (outcome.rules_added?.length || outcome.rules_removed?.length || outcome.description))
}
const actionOptions = (record: AccessRulesRecord) =>
  (record.allowed_actions ?? []).map(value => ({ value, label: t(`tenant_admin.access_rules_transfer.actions.${value}`) }))

const visibleRecords = computed(() => {
  const term = search.value.trim().toLowerCase()
  return records.value.filter(record =>
    (!changesOnly.value || record.status !== 'same') && (!term || labelOf(record).toLowerCase().includes(term)))
})
const selected = computed(() =>
  visibleRecords.value.find(record => keyOf(record) === selectedKey.value) ?? visibleRecords.value[0])
const summary = computed(() => ({
  total: records.value.length,
  new: records.value.filter(record => record.status === 'new').length,
  exists: records.value.filter(record => record.status === 'exists').length,
  same: records.value.filter(record => record.status === 'same').length,
}))
const changeCount = computed(() => records.value.filter(changesAnything).length)

const exportFile = async () => {
  try {
    await exportAccessRules(props.tenantId)
  }
  catch (error) {
    toast.add({ severity: 'error', summary: describeError(error, t('tenant_admin.access_rules_transfer.export_error')), life: 5000 })
  }
}

const readFile = async (event: Event) => {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  fileName.value = file.name
  content.value = await file.text()
  dialogOpen.value = true
  await loadPreview()
}

// Closing the dialog can leave a preview in flight; only the latest request may fill it.
let previewRequest = 0

const loadPreview = async () => {
  const request = ++previewRequest
  errorMessage.value = null
  try {
    const preview = await previewAccessRulesImport({ tenantId: props.tenantId, content: content.value })
    if (request !== previewRequest) return
    records.value = preview.records ?? []
    previewFingerprint.value = preview.fingerprint ?? null
    actions.value = Object.fromEntries(records.value
      .filter(record => record.default_action)
      .map(record => [keyOf(record), record.default_action as AccessRulesImportAction]))
    selectedKey.value = null
  }
  catch (error) {
    if (request !== previewRequest) return
    records.value = []
    errorMessage.value = describeError(error, t('tenant_admin.access_rules_transfer.preview_error'))
  }
}

const applyImport = async () => {
  const roleActions = Object.fromEntries(Object.entries(actions.value).filter(([key]) => key !== TENANT_RULES_KEY))
  try {
    await importAccessRules({
      tenantId: props.tenantId,
      data: {
        content: content.value,
        tenant_rules_action: actions.value[TENANT_RULES_KEY] ?? null,
        role_actions: roleActions,
        preview_fingerprint: previewFingerprint.value,
      },
    })
    dialogOpen.value = false
    toast.add({ severity: 'success', summary: t('tenant_admin.access_rules_transfer.imported'), life: 3000 })
  }
  catch (error) {
    const message = describeError(error, t('tenant_admin.access_rules_transfer.import_error'))
    await loadPreview()
    errorMessage.value = message
  }
}

const reset = () => {
  previewRequest++
  records.value = []
  previewFingerprint.value = null
  actions.value = {}
  selectedKey.value = null
  search.value = ''
  changesOnly.value = true
  errorMessage.value = null
  content.value = ''
}
</script>
