<template>
  <DataTable
    :value="schedules"
    data-key="id"
    size="small"
  >
    <Column
      field="name"
      :header="t('schedules.list.name')"
      body-class="[overflow-wrap:anywhere]"
    />
    <Column :header="t('schedules.list.owner')">
      <template #body="{ data }">
        <span v-if="data.owner">{{ data.owner.display_name }}</span>
        <Tag
          v-else
          :value="t('schedules.kind.system')"
          severity="secondary"
        />
      </template>
    </Column>
    <Column :header="t('schedules.list.agent')">
      <template #body="{ data }">
        <!-- A personal schedule's owner may use the agent without being allowed to manage it, so no admin link. -->
        <span v-if="data.kind === ScheduleKind.PERSONAL">{{ agentLabel(data) }}</span>
        <NuxtLink
          v-else
          :to="tenantPath(`/service/agents/${data.agent_class}-${data.agent_id}/overview`)"
          class="text-primary hover:underline"
        >
          {{ agentLabel(data) }}
        </NuxtLink>
        <small
          v-if="data.message"
          class="block max-w-xs truncate text-surface-500"
          :title="data.message"
        >{{ data.message }}</small>
      </template>
    </Column>
    <Column :header="t('schedules.list.when')">
      <template #body="{ data }">
        <div class="flex flex-col">
          <span>{{ describe(data) ?? t('schedules.editor.not_valid') }}</span>
          <small class="text-surface-500">{{ timezoneOf(data) }}</small>
        </div>
      </template>
    </Column>
    <Column :header="t('schedules.list.next_run')">
      <template #body="{ data }">
        <span v-if="data.next_runs.length">{{ formatRunTime(data.next_runs[0], locale, timezoneOf(data)) }}</span>
        <span
          v-else
          class="text-surface-500"
        >—</span>
      </template>
    </Column>
    <Column :header="t('schedules.list.last_run')">
      <template #body="{ data }">
        <div
          v-if="data.last_run_at"
          class="flex flex-wrap items-center gap-2"
        >
          <span>{{ formatRunTime(data.last_run_at, locale, timezoneOf(data)) }}</span>
          <Tag
            :value="t(`schedules.outcome.${data.last_run_outcome}`)"
            :severity="OUTCOME_SEVERITY[data.last_run_outcome as ScheduleRunOutcome]"
          />
        </div>
        <span
          v-else
          class="text-surface-500"
        >{{ t('schedules.list.never_run') }}</span>
      </template>
    </Column>
    <Column :header="t('schedules.list.status')">
      <template #body="{ data }">
        <div class="flex flex-col items-start gap-1">
          <Tag
            v-tooltip.top="t(`schedules.status_help.${data.status}`)"
            :value="t(`schedules.status.${data.status}`)"
            :severity="STATUS_SEVERITY[data.status as ScheduleStatus]"
          />
          <small
            v-if="data.blocked_reason"
            class="max-w-xs text-red-600 dark:text-red-400"
          >{{ t(`schedules.blocked_reason.${data.blocked_reason}`) }}</small>
        </div>
      </template>
    </Column>
    <Column :header="t('schedules.list.active')">
      <template #body="{ data }">
        <ToggleSwitch
          :model-value="data.active"
          :disabled="busy.has(data.id) || (!data.active && (!data.editable || data.status === ScheduleStatus.INVALID_SCHEDULE))"
          :aria-label="data.active ? t('schedules.list.pause') : t('schedules.list.resume')"
          @update:model-value="(active: boolean) => void toggle(data, active)"
        />
      </template>
    </Column>
    <Column body-class="text-right whitespace-nowrap">
      <template #body="{ data }">
        <Button
          v-if="data.editable"
          v-tooltip.top="t('schedules.list.edit')"
          icon="pi pi-pencil"
          text
          rounded
          :aria-label="t('schedules.list.edit')"
          @click="emit('edit', data)"
        />
        <Button
          v-tooltip.top="t('schedules.list.delete')"
          icon="pi pi-trash"
          severity="danger"
          text
          rounded
          :aria-label="t('schedules.list.delete')"
          @click="emit('delete', data)"
        />
      </template>
    </Column>
  </DataTable>
</template>

<script setup lang="ts">
import { type CronSchedule, type ScheduleDto, ScheduleKind, ScheduleRunOutcome, ScheduleStatus } from '@core/sdk/client'

const OUTCOME_SEVERITY: Record<ScheduleRunOutcome, string> = {
  [ScheduleRunOutcome.STARTED]: 'success',
  [ScheduleRunOutcome.FAILED_TO_START]: 'danger',
  [ScheduleRunOutcome.BLOCKED]: 'warn',
}

const STATUS_SEVERITY: Record<ScheduleStatus, string> = {
  [ScheduleStatus.OK]: 'success',
  [ScheduleStatus.PAUSED]: 'secondary',
  [ScheduleStatus.AGENT_OFFLINE]: 'warn',
  [ScheduleStatus.AGENT_NOT_SCHEDULABLE]: 'danger',
  [ScheduleStatus.PROFILE_MISSING]: 'danger',
  [ScheduleStatus.OVER_LIMIT]: 'danger',
  [ScheduleStatus.INVALID_SCHEDULE]: 'danger',
  [ScheduleStatus.BLOCKED]: 'danger',
}

defineProps<{ schedules: ScheduleDto[] }>()

const emit = defineEmits<{
  edit: [schedule: ScheduleDto]
  delete: [schedule: ScheduleDto]
}>()

const { t, locale } = useI18n()
const toast = useToast()
const tenantPath = useTenantPath()
const { setScheduleActive } = useSetScheduleActive()

const busy = ref(new Set<string>())

const cronOf = (schedule: ScheduleDto) => schedule.cron as unknown as CronSchedule
const timezoneOf = (schedule: ScheduleDto) => cronOf(schedule).timezone || 'UTC'
const agentLabel = (schedule: ScheduleDto) => schedule.agent_name ?? `${schedule.agent_class}/${schedule.agent_id}`
const describe = (schedule: ScheduleDto) =>
  schedule.status === ScheduleStatus.INVALID_SCHEDULE ? null : describeCron(cronOf(schedule), locale.value)

async function toggle(schedule: ScheduleDto, active: boolean) {
  busy.value.add(schedule.id)
  try {
    await setScheduleActive({ scheduleId: schedule.id, active })
    toast.add({
      severity: 'success',
      summary: active ? t('schedules.list.resumed') : t('schedules.list.paused'),
      detail: schedule.name,
      life: 3000,
    })
  }
  catch (toggleError) {
    // Resuming is refused when it would pass the deployment's total run ceiling; the API says so in words.
    const detail = (toggleError as { data?: { detail?: unknown } })?.data?.detail
    toast.add({ severity: 'error', summary: t('schedules.list.toggle_failed'), detail: typeof detail === 'string' ? detail : undefined, life: 6000 })
  }
  finally {
    busy.value.delete(schedule.id)
  }
}
</script>
