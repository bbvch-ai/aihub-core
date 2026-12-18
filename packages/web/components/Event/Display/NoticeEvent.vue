<template>
  <EventDisplayBase
    :is-warning="isWarning"
    is-expanded
    :event="event"
    :thread="thread"
    :icon="isWarning ? 'mdi:alert-outline' : 'mdi:information-outline'"
  >
    <div
      class="flex flex-col gap-2 rounded-lg border p-3 text-sm"
      :class="isWarning
        ? 'border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-700 dark:bg-amber-950/40 dark:text-amber-100'
        : 'border-sky-300 bg-sky-50 text-sky-900 dark:border-sky-700 dark:bg-sky-950/40 dark:text-sky-100'"
    >
      <p class="font-medium">
        {{ event.event.message }}
      </p>
      <ul
        v-if="event.event.items?.length"
        class="list-disc pl-5"
      >
        <li
          v-for="item in event.event.items"
          :key="item"
        >
          {{ item }}
        </li>
      </ul>
      <p
        v-if="event.event.hint"
        class="flex items-start gap-2 border-t pt-2"
        :class="isWarning ? 'border-amber-200 dark:border-amber-800' : 'border-sky-200 dark:border-sky-800'"
      >
        <i class="pi pi-info-circle mt-0.5 shrink-0" />
        <span>{{ event.event.hint }}</span>
      </p>
    </div>
  </EventDisplayBase>
</template>

<script setup lang="ts">
import type { NoticeEvent, ThreadDto, ContextualizedAgentEvent } from '@core/sdk/client'

const props = defineProps<{
  event: ContextualizedAgentEvent & { event: NoticeEvent }
  thread: ThreadDto
}>()

const isWarning = computed(() => props.event.event.severity === 'warning')
</script>
