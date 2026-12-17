<template>
  <div class="flex flex-col gap-1 rounded-lg border border-surface-200 p-3 dark:border-surface-700">
    <p class="text-sm font-medium">
      {{ label }}
    </p>
    <p
      v-if="description"
      class="text-xs text-surface-500 dark:text-surface-400"
    >
      {{ t('tenant_admin.access_rules_transfer.description', { description }) }}
    </p>
    <div class="flex flex-wrap gap-1">
      <Tag
        v-for="rule in added"
        :key="`+${rule}`"
        severity="success"
        :value="`+ ${rule}`"
      />
      <Tag
        v-for="rule in removed"
        :key="`-${rule}`"
        severity="danger"
        :value="`− ${rule}`"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
defineProps<{ label: string, added: string[], removed: string[], description?: string }>()

const { t } = useI18n()
</script>
