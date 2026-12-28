<template>
  <div
    class="grid grid-cols-[6.5rem_1fr] gap-1"
    role="radiogroup"
    :aria-label="t('tenant_admin.access_rules_transfer.action_for', { name: subject })"
  >
    <label
      v-for="option in options"
      :key="option.label"
      :for="`${name}-${option.label}`"
      class="flex min-h-10 cursor-pointer items-center gap-2 text-sm font-medium"
    >
      <RadioButton
        v-model="picked"
        :input-id="`${name}-${option.label}`"
        :name="name"
        :value="option.value"
      />
      {{ t(`tenant_admin.access_rules_transfer.actions.${option.label}`) }}
    </label>
  </div>
</template>

<script setup lang="ts">
const props = defineProps<{ action: 'add' | 'remove', subject: string }>()
const picked = defineModel<boolean>({ required: true })

const { t } = useI18n()
const name = useId()
const options = computed(() => [{ value: true, label: props.action }, { value: false, label: 'skip' }])
</script>
