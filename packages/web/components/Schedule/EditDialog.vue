<template>
  <Dialog
    v-model:visible="visible"
    modal
    :header="schedule ? t('schedules.edit.title_edit') : t('schedules.edit.title_create')"
    :style="{ width: '46rem' }"
    :closable="!scheduleIsSaving"
  >
    <div class="flex flex-col gap-5">
      <div
        v-if="kindIsChoosable"
        class="flex flex-col gap-2"
      >
        <span class="text-sm font-medium">{{ t('schedules.edit.kind.label') }}</span>
        <SelectButton
          v-model="kind"
          :options="kindOptions"
          option-label="label"
          option-value="value"
          :allow-empty="false"
          :disabled="scheduleIsSaving"
        />
        <small class="text-surface-500">{{ t(`schedules.edit.kind.help_${kind}`) }}</small>
      </div>

      <div class="flex flex-col gap-2">
        <label
          for="schedule-name"
          class="text-sm font-medium"
        >
          {{ t('schedules.edit.name.label') }}
          <span class="ml-1 text-xs text-red-500">*</span>
        </label>
        <InputText
          id="schedule-name"
          v-model="name"
          :maxlength="NAME_MAX_LENGTH"
          :placeholder="t('schedules.edit.name.placeholder')"
          :disabled="scheduleIsSaving"
        />
      </div>

      <div class="flex flex-col gap-2">
        <label
          id="schedule-agent-label"
          for="schedule-agent"
          class="text-sm font-medium"
        >
          {{ t('schedules.edit.agent.label') }}
          <span class="ml-1 text-xs text-red-500">*</span>
        </label>
        <Select
          id="schedule-agent"
          v-model="target"
          aria-labelledby="schedule-agent-label"
          :options="agentOptions"
          option-label="label"
          option-value="value"
          :loading="scheduleTargetsAreLoading"
          :placeholder="t('schedules.edit.agent.placeholder')"
          :empty-message="t('schedules.edit.agent.empty')"
          :disabled="Boolean(schedule) || scheduleIsSaving"
          filter
          class="w-full"
        />
        <small class="text-surface-500">
          {{ schedule ? t('schedules.edit.agent.fixed') : t(`schedules.edit.agent.help_${kind}`) }}
        </small>
      </div>

      <template v-if="isPersonal">
        <div class="flex flex-col gap-2">
          <label
            for="schedule-message"
            class="text-sm font-medium"
          >
            {{ t('schedules.edit.message.label') }}
            <span class="ml-1 text-xs text-red-500">*</span>
          </label>
          <Textarea
            id="schedule-message"
            v-model="message"
            :maxlength="MESSAGE_MAX_LENGTH"
            :placeholder="t('schedules.edit.message.placeholder')"
            :disabled="scheduleIsSaving"
            rows="3"
            auto-resize
          />
          <small class="text-surface-500">{{ t('schedules.edit.message.help') }}</small>
        </div>

        <div class="flex flex-col gap-2">
          <span class="text-sm font-medium">{{ t('schedules.edit.scope.label') }}</span>
          <MultiSelect
            v-model="scopeAgents"
            :options="scopeAgentOptions"
            option-label="label"
            option-value="value"
            :placeholder="t('schedules.edit.scope.agents')"
            :disabled="scheduleIsSaving"
            display="chip"
            filter
            class="w-full"
          />
          <MultiSelect
            v-model="scopeDatabases"
            :options="databaseOptions"
            option-label="label"
            option-value="value"
            :loading="databasesAreLoading"
            :placeholder="t('schedules.edit.scope.knowledge')"
            :disabled="scheduleIsSaving"
            display="chip"
            filter
            class="w-full"
          />
          <small class="text-surface-500">{{ t('schedules.edit.scope.help') }}</small>
        </div>
      </template>

      <ScheduleCronEditor
        v-model="cron"
        :disabled="scheduleIsSaving"
      />

      <div class="flex flex-col gap-2">
        <span class="text-sm font-medium">{{ t('schedules.edit.preview.title') }}</span>
        <ProgressBar
          v-if="previewIsLoading && !preview"
          mode="indeterminate"
          class="h-1"
        />
        <ol
          v-else-if="preview?.next_runs.length"
          class="list-inside list-decimal text-sm text-surface-600 dark:text-surface-300"
        >
          <li
            v-for="run in preview.next_runs"
            :key="run.toISOString()"
          >
            {{ formatRunTime(run, locale, cron.timezone) }}
          </li>
        </ol>
        <small
          v-if="!schedule"
          class="text-surface-500"
        >{{ t('schedules.edit.preview.no_backfill') }}</small>
        <Message
          v-if="previewProblem"
          severity="error"
          :closable="false"
        >
          {{ t('schedules.edit.preview.invalid', { reason: previewProblem }) }}
        </Message>
        <Message
          v-if="preview?.rejection_reason"
          severity="warn"
          :closable="false"
        >
          {{ t('schedules.edit.preview.rejected', { reason: preview.rejection_reason }) }}
        </Message>
      </div>

      <Message
        v-if="error"
        severity="error"
        :closable="false"
      >
        {{ error }}
      </Message>
    </div>

    <template #footer>
      <div class="flex justify-end gap-2">
        <Button
          :label="t('schedules.edit.cancel')"
          severity="secondary"
          outlined
          :disabled="scheduleIsSaving"
          @click="visible = false"
        />
        <Button
          :label="t('schedules.edit.save')"
          :disabled="!canSave"
          :loading="scheduleIsSaving"
          @click="() => void save()"
        />
      </div>
    </template>
  </Dialog>
</template>

<script setup lang="ts">
import { type CronSchedule, type ScheduleDto, ScheduleKind } from '@core/sdk/client'

const NAME_MAX_LENGTH = 200
// The API's own limit on a personal schedule's message.
const MESSAGE_MAX_LENGTH = 4000

const visible = defineModel<boolean>('visible', { required: true })
const props = defineProps<{ schedule?: ScheduleDto | null }>()

const { t, locale } = useI18n()
const toast = useToast()

const isScheduleAdmin = useIsScheduleAdmin()
// A personal schedule unless an admin picks otherwise: it is the one kind every user of the page may create.
const kind = ref<ScheduleKind>(ScheduleKind.PERSONAL)
const isPersonal = computed(() => kind.value === ScheduleKind.PERSONAL)
const kindIsChoosable = computed(() => !props.schedule && isScheduleAdmin.value)
const kindOptions = computed(() => [
  { value: ScheduleKind.PERSONAL, label: t('schedules.kind.personal') },
  { value: ScheduleKind.SYSTEM, label: t('schedules.kind.system') },
])

const { scheduleTargets, scheduleTargetsAreLoading } = useScheduleTargets(kind, visible)
// The scope's agents are picked from the same list as the target: chat agents the user may use.
const { scheduleTargets: chatAgents } = useScheduleTargets(ScheduleKind.PERSONAL, () => visible.value && isPersonal.value)
const { databases, databasesAreLoading } = useDatabases()
const { saveSchedule, scheduleIsSaving } = useSaveSchedule()

const browserTimezone = (): string => Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'

// Daily at 08:00 is the least surprising starting point: every minute would commit an admin to a run a minute.
const newCron = (): Required<CronSchedule> => ({
  minute: '0',
  hour: '8',
  day_of_month: '*',
  month: '*',
  day_of_week: '*',
  timezone: browserTimezone(),
})

// A migrated schedule may hold a cron that does not validate; every position is shown as stored so it can be fixed.
// A stored cron without a timezone is read in UTC, as the API reads it; the browser's zone is only a default for new
// schedules, and applying it here would move every run when the schedule is merely renamed.
// Only text and numbers are positions; anything else is shown blank rather than as "[object Object]".
const positionText = (value: unknown): string =>
  typeof value === 'string' || typeof value === 'number' ? String(value) : ''

const storedCron = (stored: Record<string, unknown>): Required<CronSchedule> => ({
  ...newCron(),
  timezone: 'UTC',
  ...Object.fromEntries(Object.entries(stored).map(([key, value]) => [key, positionText(value)])),
})

const name = ref('')
const message = ref('')
const scopeAgents = ref<string[]>([])
const scopeDatabases = ref<string[]>([])
const target = ref<string | null>(null)
const cron = ref<Required<CronSchedule>>(newCron())
const error = ref<string | null>(null)

const targetKey = (agentClass: string, agentId: string) => `${agentClass}/${agentId}`

function reset() {
  error.value = null
  name.value = props.schedule?.name ?? ''
  kind.value = props.schedule?.kind ?? ScheduleKind.PERSONAL
  message.value = props.schedule?.message ?? ''
  // The target is always in the scope, so it is not listed as a choice of its own.
  scopeAgents.value = (props.schedule?.scope?.agents ?? [])
    .map(agent => targetKey(agent.agent_class, agent.agent_id))
    .filter(key => key !== targetKey(props.schedule!.agent_class, props.schedule!.agent_id))
  scopeDatabases.value = [...(props.schedule?.scope?.knowledge_databases ?? [])]
  target.value = props.schedule ? targetKey(props.schedule.agent_class, props.schedule.agent_id) : null
  cron.value = props.schedule ? storedCron(props.schedule.cron) : newCron()
}

// Before the dialog renders its content, not on its `show` event: the editor reads the cron once when it mounts, and
// `show` fires after that, so it would pick its preset from the previously opened schedule.
watch(visible, (open) => {
  if (open) reset()
})

const agentOptions = computed(() => {
  const options = (scheduleTargets.value ?? []).map(scheduleTarget => ({
    value: targetKey(scheduleTarget.agent_class, scheduleTarget.agent_id),
    label: `${scheduleTarget.agent_name} (${scheduleTarget.agent_class})`,
  }))
  // The target of an existing schedule stays visible even if its profile is no longer listed as schedulable.
  if (props.schedule && !options.some(option => option.value === target.value)) {
    options.unshift({ value: target.value!, label: props.schedule.agent_name ?? target.value! })
  }
  return options
})

// A new kind lists other agents; a target picked for the old one would be refused on save.
watch(kind, () => {
  if (!props.schedule) target.value = null
})

const scopeAgentOptions = computed(() =>
  (chatAgents.value ?? [])
    .map(chatAgent => ({
      value: targetKey(chatAgent.agent_class, chatAgent.agent_id),
      label: `${chatAgent.agent_name} (${chatAgent.agent_class})`,
    }))
    .filter(option => option.value !== target.value),
)

const databaseOptions = computed(() =>
  (databases.value ?? []).map(database => ({ value: database.name, label: database.display_name ?? database.name })),
)

const scheduleId = computed(() => props.schedule?.id)
const { preview, previewIsLoading, previewError, debouncedCron } = useSchedulePreview(cron, scheduleId, kind)

// The API refuses a cron croniter cannot read, or an unknown timezone, with a 422 listing each problem; the first one
// is shown, since without it Save stays disabled with no reason given.
const previewProblem = computed<string | null>(() => {
  if (!previewError.value) return null
  const detail = (previewError.value as { data?: { detail?: unknown } }).data?.detail
  if (typeof detail === 'string') return detail
  const first = Array.isArray(detail) ? (detail[0] as { msg?: unknown } | undefined) : undefined
  return typeof first?.msg === 'string' ? first.msg : t('schedules.editor.not_valid')
})

// The preview answers for the cron as it was 400 ms ago; until it catches up, its verdict is not this cron's.
const previewIsCurrent = computed(() => JSON.stringify(cron.value) === JSON.stringify(debouncedCron.value))

const canSave = computed(() =>
  Boolean(name.value.trim() && target.value && (!isPersonal.value || message.value.trim()) && previewIsCurrent.value && preview.value && !preview.value.rejection_reason)
  && !scheduleIsSaving.value,
)

async function save() {
  error.value = null
  const [agentClass, agentId] = target.value!.split('/') as [string, string]
  try {
    const saved = await saveSchedule({
      scheduleId: props.schedule?.id,
      draft: {
        kind: kind.value,
        name: name.value.trim(),
        agentClass,
        agentId,
        cron: cron.value,
        message: message.value.trim(),
        scope: {
          agents: scopeAgents.value
            .filter(key => key !== target.value)
            .map((key) => {
              const [agent_class, agent_id] = key.split('/') as [string, string]
              return { agent_class, agent_id }
            }),
          knowledge_databases: scopeDatabases.value,
        },
      },
    })
    toast.add({ severity: 'success', summary: t('schedules.edit.saved'), detail: saved.name, life: 3000 })
    visible.value = false
  }
  catch (saveError) {
    // The API words its refusals (no access to the agent, a scope wider than the user's, over a run ceiling); show
    // them as is.
    const detail = (saveError as { data?: { detail?: unknown } })?.data?.detail
    error.value = typeof detail === 'string' ? detail : t('schedules.edit.error')
  }
}
</script>
