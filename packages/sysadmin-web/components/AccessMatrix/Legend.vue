<template>
  <div class="flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-surface-500 dark:text-surface-400">
    <span
      v-for="level in LEVELS"
      :key="level"
      class="flex items-center gap-1.5"
    >
      <AccessMatrixLevelMark :level="level" />
      {{ t(`tenant_admin.access_matrix.legend.${level}`) }}
    </span>
    <span class="flex items-center gap-1.5">
      <AccessMatrixLevelMark
        level="none"
        rule-level="admin"
        blocked
      />
      <AccessMatrixLevelMark
        level="user"
        rule-level="admin"
        blocked
      />
      {{ t('tenant_admin.access_matrix.legend.blocked') }}
    </span>
  </div>
</template>

<script setup lang="ts">
import type { AccessMatrixLevel } from '~/sdk/client'

const LEVELS: AccessMatrixLevel[] = ['none', 'user', 'admin']

const { t } = useI18n()
</script>
