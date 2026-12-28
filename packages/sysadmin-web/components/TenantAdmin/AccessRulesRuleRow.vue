<template>
  <div class="access-rules-grid border-b border-surface-200 px-4 py-2 dark:border-surface-700">
    <div class="col-span-2 min-w-0 pl-12 lg:col-span-1">
      <p
        v-if="label"
        class="text-sm font-medium"
      >
        {{ label }}
      </p>
      <code
        class="block w-fit max-w-full break-all rounded-md bg-surface-100 px-2 py-0.5 text-xs dark:bg-surface-800"
        :class="label ? 'mt-1' : ''"
      >{{ rule }}</code>
      <p
        v-if="note"
        class="mt-1 text-xs text-orange-700 dark:text-orange-300"
      >
        {{ note }}
      </p>
    </div>
    <div class="pl-12 lg:pl-0">
      <template v-if="source">
        <span class="text-xs text-surface-500 lg:hidden">{{ t('tenant_admin.access_rules_transfer.source') }}</span>
        <TenantAdminAccessRulesPresence :state="source" />
      </template>
    </div>
    <div>
      <span class="text-xs text-surface-500 lg:hidden">{{ t('tenant_admin.access_rules_transfer.destination') }}</span>
      <TenantAdminAccessRulesPresence :state="destination" />
    </div>
    <div class="col-span-2 pl-12 text-sm text-surface-500 lg:col-span-1 lg:pl-0 dark:text-surface-400">
      <TenantAdminAccessRulesChoice
        v-if="action"
        v-model="picked"
        :action="action"
        :subject="[recordTitle, label ?? rule].filter(Boolean).join(', ')"
        class="text-surface-900 dark:text-surface-0"
      />
      <template v-else-if="source">
        {{ t('tenant_admin.access_rules_transfer.no_change') }}
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { AccessRulesPresenceState } from './AccessRulesPresence.vue'

defineProps<{
  rule: string
  label?: string
  note?: string
  source?: AccessRulesPresenceState
  destination: AccessRulesPresenceState
  action?: 'add' | 'remove'
  recordTitle?: string
}>()
const picked = defineModel<boolean>({ default: false })

const { t } = useI18n()
</script>
