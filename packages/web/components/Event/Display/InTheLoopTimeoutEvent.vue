<template>
  <EventDisplayBase
    :event="event"
    :thread="thread"
    icon="mage:clock"
  >
    <p class="pl-6">
      {{ t('event.inTheLoopTimeout.summary', { seconds: waitedSeconds }) }}
    </p>
  </EventDisplayBase>
</template>

<script setup lang="ts">
import type {
  AgentInTheLoopTimeoutEvent,
  BotInTheLoopTimeoutEvent,
  ContextualizedAgentEvent,
  HumanInTheLoopTimeoutEvent,
  ThreadDto,
} from '@core/sdk/client'

const props = defineProps<{
  event: ContextualizedAgentEvent & {
    event: AgentInTheLoopTimeoutEvent | BotInTheLoopTimeoutEvent | HumanInTheLoopTimeoutEvent
  }
  thread: ThreadDto
}>()

const { t } = useI18n()

const waitedSeconds = computed(() => {
  const timeout = props.event.event
  return ('max_timeout_seconds' in timeout && timeout.max_timeout_seconds) || timeout.timeout_seconds
})
</script>
