<template>
  <StructuralScreen>
    <StructuralColumn
      :title="t('schedules.title')"
      :loading="schedulesAreLoading"
      size="large"
    >
      <div class="flex flex-col gap-4">
        <div class="flex flex-wrap items-start justify-between gap-4">
          <p class="max-w-prose text-sm text-surface-600 dark:text-surface-300">
            {{ t('schedules.intro') }}
          </p>
          <Button
            icon="pi pi-plus"
            :label="t('schedules.create')"
            @click="openEditor(null)"
          />
        </div>

        <ScheduleList
          v-if="schedules?.length"
          :schedules="schedules"
          @edit="openEditor"
          @delete="confirmDelete"
        />
        <div
          v-else
          class="flex flex-col items-center gap-2 rounded-xl border-2 border-dashed border-surface-300 p-8 text-center text-surface-500 dark:border-surface-600"
        >
          <i class="pi pi-calendar-clock text-2xl" />
          <span>{{ t('schedules.empty') }}</span>
        </div>
      </div>
    </StructuralColumn>

    <ScheduleEditDialog
      v-model:visible="editorVisible"
      :schedule="editing"
    />
  </StructuralScreen>
</template>

<script setup lang="ts">
import type { ScheduleDto } from '@core/sdk/client'

definePageMeta({ middleware: 'suite-app', suiteAppPath: '/service/schedules' })

const { t } = useI18n()
const confirm = useConfirm()
const toast = useToast()

const { schedules, schedulesAreLoading } = useSchedules()
const { deleteSchedule } = useDeleteSchedule()

const editorVisible = ref(false)
const editing = ref<ScheduleDto | null>(null)

function openEditor(schedule: ScheduleDto | null) {
  editing.value = schedule
  editorVisible.value = true
}

function confirmDelete(schedule: ScheduleDto) {
  confirm.require({
    message: t('schedules.delete.explanation', { name: schedule.name }),
    header: t('schedules.delete.confirm'),
    icon: 'pi pi-exclamation-triangle',
    position: 'bottom',
    rejectProps: { label: t('schedules.delete.cancel'), severity: 'secondary', outlined: true },
    acceptProps: { label: t('schedules.delete.proceed'), severity: 'danger' },
    accept: () => {
      void removeSchedule(schedule)
    },
  })
}

async function removeSchedule(schedule: ScheduleDto) {
  try {
    await deleteSchedule({ scheduleId: schedule.id })
    toast.add({ severity: 'success', summary: t('schedules.delete.success'), detail: schedule.name, life: 3000 })
  }
  catch (deleteError) {
    // The API words its refusals (no admin access to the agent, the schedule already gone); show them as is.
    const detail = (deleteError as { data?: { detail?: unknown } })?.data?.detail
    toast.add({ severity: 'error', summary: t('schedules.delete.failed'), detail: typeof detail === 'string' ? detail : schedule.name, life: 6000 })
  }
}
</script>
