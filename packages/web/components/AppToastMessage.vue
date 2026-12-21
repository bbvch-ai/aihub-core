<template>
  <!-- PrimeVue's own toast classes, so the slot keeps the theme's icon, summary and detail styling. -->
  <!-- eslint-disable tailwindcss/no-custom-classname -->
  <i
    class="p-toast-message-icon pi"
    :class="iconClass"
  />
  <div class="p-toast-message-text">
    <span class="p-toast-summary">{{ message.summary }}</span>
    <div
      v-if="structured"
      class="p-toast-detail"
    >
      <p v-if="showsReason">
        {{ structured.reason }}
      </p>
      <ul
        v-if="structured.items?.length"
        class="mt-1 list-disc pl-5"
      >
        <li
          v-for="item in structured.items"
          :key="item"
        >
          {{ item }}
        </li>
      </ul>
      <template v-if="structured.hint">
        <hr class="my-2 border-current opacity-30">
        <p class="flex items-start gap-2">
          <i class="pi pi-info-circle mt-0.5 shrink-0" />
          <span>{{ structured.hint }}</span>
        </p>
      </template>
    </div>
    <div
      v-else-if="message.detail"
      class="p-toast-detail whitespace-pre-line"
    >
      {{ message.detail }}
    </div>
  </div>
  <!-- eslint-enable tailwindcss/no-custom-classname -->
</template>

<script setup lang="ts">
import type { ToastMessageOptions } from 'primevue/toast'

// Every toast renders here (PrimeVue's `#message` slot has no fallback): an error carries an ErrorToastDetail and is
// laid out as reason, items and hint, while any other toast keeps its plain string detail.
const props = defineProps<{
  message: ToastMessageOptions
}>()

const SEVERITY_ICONS: Record<string, string> = {
  success: 'pi-check',
  warn: 'pi-exclamation-triangle',
  error: 'pi-times-circle',
}

const iconClass = computed(() => SEVERITY_ICONS[props.message.severity ?? ''] ?? 'pi-info-circle')

const structured = computed(() => (isErrorToastDetail(props.message.detail) ? props.message.detail : undefined))

// The global handler's summary is already the status text, which is also the fallback reason.
const showsReason = computed(() => !!structured.value?.reason && structured.value.reason !== props.message.summary)
</script>
