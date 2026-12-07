<template>
  <div class="flex flex-col gap-3">
    <dl class="flex flex-wrap gap-x-8 gap-y-2 text-sm">
      <div>
        <dt class="text-surface-500">
          {{ t('openwebui_mods.global.saved_version') }}
        </dt>
        <dd>{{ state.configuration.version ?? 0 }}</dd>
      </div>
      <div>
        <dt class="text-surface-500">
          {{ t('openwebui_mods.global.committed_version') }}
        </dt>
        <dd>{{ state.committed_version }}</dd>
      </div>
      <div>
        <dt class="text-surface-500">
          {{ t('openwebui_mods.global.startup_epoch') }}
        </dt>
        <dd>{{ state.startup_epoch }}</dd>
      </div>
    </dl>
    <Message
      v-if="state.restart_required"
      severity="warn"
      :closable="false"
    >
      {{ t('openwebui_mods.global.pending') }}
    </Message>
    <Message
      v-if="accepted"
      severity="info"
      :closable="false"
    >
      {{ t('openwebui_mods.global.restart_accepted', accepted) }}
    </Message>
    <Message
      :severity="refreshFailed ? 'warn' : 'info'"
      :closable="false"
    >
      {{ reportSummary }}
    </Message>
    <p class="text-sm text-surface-500">
      {{ t('openwebui_mods.global.reporting_help') }}
    </p>
    <DataTable
      v-if="state.workers.length"
      :value="state.workers"
      data-key="worker_id"
      size="small"
      class="text-sm"
      scrollable
      scroll-height="20rem"
    >
      <Column :header="t('openwebui_mods.global.worker')">
        <template #body="{ data: worker }">
          <span>{{ worker.instance_id }}</span>
          <span class="block text-surface-500">{{ t('openwebui_mods.global.worker_process', { pid: worker.pid }) }}</span>
        </template>
      </Column>
      <Column
        field="version"
        :header="t('openwebui_mods.global.worker_version')"
      />
      <Column
        field="startup_epoch"
        :header="t('openwebui_mods.global.startup_epoch')"
      />
      <Column :header="t('openwebui_mods.global.worker_status')">
        <template #body="{ data: worker }">
          <Tag
            :value="t(`openwebui_mods.global.worker_${workerStatus(worker)}`)"
            :severity="statusSeverities[workerStatus(worker)]"
          />
          <p
            v-if="worker.error"
            class="mt-1 whitespace-pre-wrap break-words text-red-600 dark:text-red-400"
          >
            {{ worker.error }}
          </p>
        </template>
      </Column>
      <Column :header="t('openwebui_mods.global.last_report')">
        <template #body="{ data: worker }">
          {{ new Date(worker.updated_at * 1000).toLocaleString(locale) }}
        </template>
      </Column>
    </DataTable>
    <Message
      v-if="failure"
      severity="error"
      :closable="false"
    >
      {{ failure }}
    </Message>
    <div class="flex flex-wrap gap-2">
      <Button
        v-if="state.restart_required || submitting"
        :label="t(submitting ? 'openwebui_mods.global.restarting' : 'openwebui_mods.global.restart')"
        icon="pi pi-refresh"
        severity="warn"
        :loading="submitting"
        :disabled="submitting"
        @click="confirmRestart"
      />
      <Button
        :label="t('openwebui_mods.global.refresh_status')"
        icon="pi pi-sync"
        severity="secondary"
        outlined
        @click="emit('refresh')"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { restartOpenwebuiForMods, type OpenWebuiModGlobalState, type OpenWebuiModWorkerState } from '~/sdk/client'

const props = defineProps<{ state: OpenWebuiModGlobalState, refreshFailed?: boolean }>()
const emit = defineEmits<{ refresh: [] }>()
const { t, locale } = useI18n()
const confirm = useConfirm()
const errorMessage = useOpenwebuiModError()
const submitting = ref(false)
const failure = ref('')
const accepted = ref<{ version: number, epoch: number } | null>(null)
const statusSeverities = { ready: 'success', error: 'danger', previous: 'warn', starting: 'warn' } as const
const readyWorkers = computed(() => props.state.workers.filter(worker => workerStatus(worker) === 'ready').length)
const reportSummary = computed(() => {
  if (props.refreshFailed) return t('openwebui_mods.global.status_unavailable')
  if (!props.state.workers.length) return t('openwebui_mods.global.no_reports')
  return t('openwebui_mods.global.reporting', { ready: readyWorkers.value, total: props.state.workers.length })
})

function workerStatus(worker: OpenWebuiModWorkerState) {
  if (worker.error) return 'error'
  if (worker.version !== props.state.committed_version || worker.startup_epoch !== props.state.startup_epoch) return 'previous'
  return worker.ready ? 'ready' : 'starting'
}

function confirmRestart() {
  const version = props.state.configuration.version ?? 0
  confirm.require({
    header: t('openwebui_mods.global.restart'),
    message: t('openwebui_mods.global.restart_confirm'),
    icon: 'pi pi-exclamation-triangle',
    rejectProps: { label: t('tenant_admin.cancel'), severity: 'secondary', outlined: true },
    acceptProps: { label: t('openwebui_mods.global.restart'), severity: 'warn' },
    accept: () => commit(version),
  })
}

async function commit(version: number) {
  failure.value = ''
  accepted.value = null
  submitting.value = true
  try {
    const result = await restartOpenwebuiForMods({ composable: '$fetch', query: { version }, timeout: 30000 })
    accepted.value = { version: result.version, epoch: result.startup_epoch }
    emit('refresh')
  }
  catch (error) {
    failure.value = errorMessage(error, t('openwebui_mods.global.restart_error'))
    emit('refresh')
  }
  finally {
    submitting.value = false
  }
}
</script>
